"""Klient Google Calendar API v3 pre Brumais AI.

Čisté ``requests``, BEZ ``google-api-python-client`` — ten balík
by sa na Termuxe (Android aarch64) inštaloval ťažko a pre
jednoduché čítanie a vytváranie udalostí ho netreba.

Prihlásenie (OAuth2, len lokálne, nikdy nie v repozitári):

- ``config/calendar_token.json`` — access + refresh token, uloží
  ho ``tools/calendar_auth.py`` po prihlásení v prehliadači.
  Súbor je v ``.gitignore`` a nikdy nepatrí na GitHub.
- Fallback na testovanie: premenná prostredia
  ``GOOGLE_CALENDAR_ACCESS_TOKEN`` — len access token, bez obnovy.

Keď access token expiroval (API vráti 401) a je k dispozícii
refresh token, klient si token sám obnoví a nový uloží do
``config/calendar_token.json``. Token sa nikdy nevypisuje
do logu ani do chybových správ.

Časová zóna je vždy ``Europe/Bratislava``. Dátum sa zadáva
ako ``YYYY-MM-DD``, čas ako ``YYYY-MM-DD HH:MM`` (alebo ISO
s ``T``). Udalosti sa čítajú a vytvárajú v kalendári podľa
premennej prostredia ``GOOGLE_CALENDAR_ID``. Ak nie je
nastavená (alebo je prázdna), použije sa ``primary`` —
primárny kalendár prihláseného účtu. Pre zdieľaný kalendár
nastav ``GOOGLE_CALENDAR_ID`` na e-mail jeho vlastníka;
prihlásený účet musí mať k nemu oprávnenie vykonávať zmeny
v udalostiach. Kalendár používa len Telegram bot.
"""

import json
import logging
import os
import sqlite3
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests

from core.memory import DB as MEMORY_DB

logger = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Bratislava")
API_ROOT = "https://www.googleapis.com/calendar/v3"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"
TIMEOUT = 20
MAX_RESULTS = 50
PENDING_TTL_SECONDS = 600  # čakajúce potvrdenie vytvorenia platí 10 minút

ROOT = Path(__file__).resolve().parent.parent
TOKEN_PATH = ROOT / "config" / "calendar_token.json"


def _calendar_id():
    """ID kalendára z ``GOOGLE_CALENDAR_ID``, predvolene ``primary``.

    Číta sa pri každom volaní (nie pri importe), lebo ``config/.env``
    načítava ``core.config`` až po importe tohto modulu v ``bot.py``.
    """
    return os.getenv("GOOGLE_CALENDAR_ID", "").strip() or "primary"


def _events_path():
    """Cesta k udalostiam nastaveného kalendára (ID URL-zakódované)."""
    return f"/calendars/{quote(_calendar_id(), safe='')}/events"


class CalendarError(RuntimeError):
    """Chyba kalendára so slovenskou správou, bez tajných údajov."""


class CalendarNotConnectedError(CalendarError):
    """Kalendár nie je pripojený — chýba token."""


# ---------------------------------------------------------------------------
# Parsovanie dátumu a času
# ---------------------------------------------------------------------------

def parse_day(value):
    """Dátum ``YYYY-MM-DD`` -> :class:`datetime.date`.

    :raises ValueError: pri neplatnom formáte alebo dátume
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Dátum musí byť vo formáte YYYY-MM-DD.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(
            f"Neplatný dátum '{value}'. Použi formát YYYY-MM-DD."
        ) from None


def parse_datetime(value):
    """Čas ``YYYY-MM-DD HH:MM`` (alebo ISO) -> aware datetime v Bratislave.

    Naivný čas sa berie ako bratislavský. Čas s inou zónou sa
    prepočíta do Bratislavy.

    :raises ValueError: pri neplatnom formáte
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Čas musí byť vo formáte YYYY-MM-DD HH:MM.")
    text = value.strip().replace(" ", "T", 1)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"Neplatný čas '{value}'. Použi formát YYYY-MM-DD HH:MM."
        ) from None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ)


def validate_event(title, start, end):
    """Overí názov a časy udalosti. Vráti ``(title, start, end)``.

    :param start, end: text alebo datetime; text sa parsuje
    :raises ValueError: pri neplatnom názve alebo časoch
    """
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Názov udalosti je povinný.")
    title = title.strip()
    if len(title) > 200:
        raise ValueError("Názov udalosti môže mať najviac 200 znakov.")
    start_dt = start if isinstance(start, datetime) else parse_datetime(start)
    end_dt = end if isinstance(end, datetime) else parse_datetime(end)
    if end_dt <= start_dt:
        raise ValueError("Koniec udalosti musí byť po jej začiatku.")
    return title, start_dt, end_dt


# ---------------------------------------------------------------------------
# Token: načítanie, uloženie, obnova
# ---------------------------------------------------------------------------

def _load_token_data():
    """Token zo súboru, alebo prázdny dict, ak súbor neexistuje."""
    try:
        return json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_token_data(data):
    """Uloží token do súboru (len pre majiteľa, režim 0600)."""
    TOKEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(TOKEN_PATH, 0o600)
    except OSError:
        pass


def _token_store():
    """Vráti ``(access_token, refresh_data|None)``.

    Env premenná má prednosť (len access token, bez obnovy),
    inak sa použije token zo súboru.
    """
    env_token = os.getenv("GOOGLE_CALENDAR_ACCESS_TOKEN", "").strip()
    if env_token:
        return env_token, None
    data = _load_token_data()
    access = (data.get("access_token") or "").strip()
    if not access:
        return "", None
    return access, data


def _refresh_access_token(data):
    """Obnoví access token cez refresh token a uloží ho do súboru."""
    refresh = (data.get("refresh_token") or "").strip()
    client_id = (data.get("client_id") or "").strip()
    client_secret = (data.get("client_secret") or "").strip()
    if not refresh or not client_id or not client_secret:
        raise CalendarNotConnectedError(
            "Kalendár nie je pripojený. Spusti tools/calendar_auth.py "
            "a prihlás sa cez Google."
        )
    try:
        response = requests.request(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise CalendarError(
            "Nepodarilo sa obnoviť prihlásenie do kalendára."
        ) from error
    if response.status_code != 200:
        raise CalendarNotConnectedError(
            "Prihlásenie do kalendára vypršalo. Spusti "
            "tools/calendar_auth.py a prihlás sa znova."
        )
    payload = response.json()
    new_access = (payload.get("access_token") or "").strip()
    if not new_access:
        raise CalendarNotConnectedError(
            "Prihlásenie do kalendára vypršalo. Spusti "
            "tools/calendar_auth.py a prihlás sa znova."
        )
    data["access_token"] = new_access
    _save_token_data(data)
    return new_access


# ---------------------------------------------------------------------------
# Volanie Google Calendar API
# ---------------------------------------------------------------------------

def _request(method, path, params=None, json_body=None, _retried=False):
    """Jedno volanie Calendar API s obnovou tokenu pri 401."""
    access, data = _token_store()
    if not access:
        raise CalendarNotConnectedError(
            "Kalendár nie je pripojený. Spusti tools/calendar_auth.py "
            "a prihlás sa cez Google, alebo nastav "
            "GOOGLE_CALENDAR_ACCESS_TOKEN."
        )
    try:
        response = requests.request(
            method,
            f"{API_ROOT}{path}",
            params=params,
            json=json_body,
            headers={"Authorization": f"Bearer {access}"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as error:
        raise CalendarError(
            "Nepodarilo sa spojiť s Google Kalendárom."
        ) from error
    if response.status_code == 401 and data and not _retried:
        logger.info("Kalendárový token expiroval, obnovujem ho.")
        new_access = _refresh_access_token(data)
        try:
            response = requests.request(
                method,
                f"{API_ROOT}{path}",
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {new_access}"},
                timeout=TIMEOUT,
            )
        except requests.RequestException as error:
            raise CalendarError(
                "Nepodarilo sa spojiť s Google Kalendárom."
            ) from error
    if response.status_code == 401:
        raise CalendarNotConnectedError(
            "Prihlásenie do kalendára vypršalo. Spusti "
            "tools/calendar_auth.py a prihlás sa znova."
        )
    if response.status_code in (403, 404):
        raise CalendarError(
            "Google Kalendár odmietol prístup. Skontroluj, či je "
            "Calendar API povolené a token má oprávnenie na kalendár."
        )
    if not response.ok:
        raise CalendarError(
            f"Google Kalendár vrátil chybu HTTP {response.status_code}."
        )
    try:
        return response.json()
    except ValueError as error:
        raise CalendarError(
            "Google Kalendár vrátil neplatnú odpoveď."
        ) from error


def _parse_api_datetime(value):
    """ISO dateTime z Google API -> aware datetime v Bratislave.

    Google môže vrátiť čas v UTC (``...Z`` alebo ``+00:00``), s iným
    offsetom, alebo bez zóny. Bez zóny sa berie ako bratislavský.
    Neplatný vstup vráti None.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ)


def _to_bratislava_iso(value):
    """dateTime z API -> ISO v Europe/Bratislava (s offsetom)."""
    parsed = _parse_api_datetime(value)
    return parsed.isoformat() if parsed is not None else (value or "")


def _format_time(value):
    """HH:MM v bratislavskom čase, nech API vráti akúkoľvek zónu."""
    parsed = _parse_api_datetime(value)
    if parsed is not None:
        return parsed.strftime("%H:%M")
    return value[11:16] if isinstance(value, str) and len(value) >= 16 else (value or "")


def format_event(item):
    """Udalosť z API -> jednoduchý dict pre bota a agenta.

    Časové udalosti sa vždy prepočítajú do Europe/Bratislava, aby
    bot aj frontend (ktorý reže ``start[11:16]``) ukazovali miestny
    čas, nie UTC. Celodenné udalosti zostávajú ako dátumy.
    """
    start = item.get("start", {}) or {}
    end = item.get("end", {}) or {}
    all_day = "date" in start
    if all_day:
        start_value = start.get("date", "")
        end_value = end.get("date", "")
    else:
        start_value = _to_bratislava_iso(start.get("dateTime", ""))
        end_value = _to_bratislava_iso(end.get("dateTime", ""))
    return {
        "id": item.get("id", ""),
        "title": item.get("summary", "(bez názvu)"),
        "start": start_value,
        "end": end_value,
        "all_day": all_day,
        "description": item.get("description", ""),
        "html_link": item.get("htmlLink", ""),
    }


def format_events_text(events, day_label):
    """Udalosti ako text po slovensky, napr. na Telegram."""
    if not events:
        return f"Na {day_label} nemáš žiadne udalosti."
    lines = [f"📅 {day_label}:"]
    for event in events:
        if event["all_day"]:
            lines.append(f"• celý deň: {event['title']}")
        else:
            start = _format_time(event["start"])
            end = _format_time(event["end"])
            lines.append(f"• {start}–{end} {event['title']}")
    return "\n".join(lines)


def list_events(start, end, max_results=20):
    """Udalosti medzi ``start`` a ``end`` (datetime, aware).

    :param max_results: 1 až 50, predvolene 20
    """
    limit = max(1, min(int(max_results), MAX_RESULTS))
    data = _request(
        "GET",
        _events_path(),
        params={
            "timeMin": start.astimezone(TZ).isoformat(),
            "timeMax": end.astimezone(TZ).isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": str(limit),
        },
    )
    return [format_event(item) for item in data.get("items", [])]


def _event_on_day(event, day, window_start, window_end):
    """Patrí udalosť (už formátovaná) do bratislavského dňa ``day``?

    Celodenná udalosť má v Google ``start.date`` a exkluzívny
    ``end.date`` (narodeniny 15. 12. sú 15. 12. až 16. 12.), a
    Google ju pre dotaz na 16. 12. vráti tiež, lebo koniec
    (16. 12. 00:00 UTC = 01:00 v Bratislave) prekrýva okno.
    Preto celodenné filtrujeme na interval [start, end).

    Časová udalosť patrí do dňa, ak jej interval v bratislavskom
    čase prekrýva okno dňa — udalosť tesne po polnoci UTC tak
    skončí v správnom bratislavskom dni.
    """
    if event.get("all_day"):
        try:
            start_day = parse_day(event.get("start", ""))
        except ValueError:
            return False
        try:
            end_day = parse_day(event.get("end", ""))
        except ValueError:
            end_day = start_day + timedelta(days=1)
        if end_day <= start_day:
            end_day = start_day + timedelta(days=1)
        return start_day <= day < end_day
    start_dt = _parse_api_datetime(event.get("start", ""))
    end_dt = _parse_api_datetime(event.get("end", ""))
    if start_dt is None:
        return False
    if end_dt is None or end_dt <= start_dt:
        end_dt = start_dt
    return start_dt < window_end and end_dt > window_start


def list_events_for_day(day):
    """Udalosti na jeden deň (``date`` alebo ``YYYY-MM-DD``)."""
    day = day if isinstance(day, date) else parse_day(day)
    start = datetime.combine(day, time(0, 0), tzinfo=TZ)
    end = start + timedelta(days=1)
    events = list_events(start, end)
    return [e for e in events if _event_on_day(e, day, start, end)]


def today_events():
    """Dnešné udalosti (podľa bratislavského času)."""
    return list_events_for_day(datetime.now(TZ).date())


def create_event(title, start, end, description=""):
    """Vytvorí udalosť v nastavenom kalendári a vráti ju.

    Kalendár určuje ``GOOGLE_CALENDAR_ID`` (predvolene ``primary``).

    :param start, end: text ``YYYY-MM-DD HH:MM`` alebo datetime
    :raises ValueError: pri neplatnom názve alebo časoch
    :raises CalendarError: pri chybe API alebo chýbajúcom pripojení
    """
    title, start_dt, end_dt = validate_event(title, start, end)
    body = {
        "summary": title,
        "description": (description or "").strip(),
        "start": {"dateTime": start_dt.isoformat(), "timeZone": "Europe/Bratislava"},
        "end": {"dateTime": end_dt.isoformat(), "timeZone": "Europe/Bratislava"},
    }
    data = _request("POST", _events_path(), json_body=body)
    return format_event(data)


# ---------------------------------------------------------------------------
# Čakajúce potvrdenie vytvorenia (agent loop)
#
# Agent z voľného chatu udalosť nikdy nevytvorí hneď: najprv si ju
# uloží sem a používateľovi vráti otázku na potvrdenie. Až keď
# používateľ odpovie „áno", agent ju naozaj vytvorí. Priame cesty
# (Telegram /kalendar vytvor)
# potvrdenie nepotrebujú, lebo používateľ ich zadal výslovne.
# ---------------------------------------------------------------------------

def _pending_table(db):
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_calendar_events (
            user_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            start_iso TEXT NOT NULL,
            end_iso TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def save_pending_event(user_id, title, start_iso, end_iso, description=""):
    with sqlite3.connect(MEMORY_DB) as db:
        _pending_table(db)
        db.execute(
            """
            INSERT INTO pending_calendar_events
                (user_id, title, start_iso, end_iso, description)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                title = excluded.title,
                start_iso = excluded.start_iso,
                end_iso = excluded.end_iso,
                description = excluded.description,
                created_at = CURRENT_TIMESTAMP
            """,
            (str(user_id), title, start_iso, end_iso, description or ""),
        )


def get_pending_event(user_id):
    """Čakajúca udalosť, alebo None (aj po vypršaní 10 minút)."""
    with sqlite3.connect(MEMORY_DB) as db:
        _pending_table(db)
        row = db.execute(
            "SELECT title, start_iso, end_iso, description, created_at"
            " FROM pending_calendar_events WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()
    if row is None:
        return None
    title, start_iso, end_iso, description, created_at = row
    try:
        created = datetime.fromisoformat(created_at)
    except (TypeError, ValueError):
        clear_pending_event(user_id)
        return None
    age = (datetime.now(timezone.utc).replace(tzinfo=None) - created).total_seconds()
    if age > PENDING_TTL_SECONDS:
        clear_pending_event(user_id)
        return None
    return {
        "title": title,
        "start": start_iso,
        "end": end_iso,
        "description": description,
    }


def clear_pending_event(user_id):
    with sqlite3.connect(MEMORY_DB) as db:
        _pending_table(db)
        db.execute(
            "DELETE FROM pending_calendar_events WHERE user_id = ?",
            (str(user_id),),
        )


def _normalize_answer(text):
    """Odpoveď na potvrdenie: bez diakritiky, interpunkcie a medzier navyše."""
    stripped = "".join(
        ch for ch in unicodedata.normalize("NFD", text or "")
        if unicodedata.category(ch) != "Mn"
    )
    cleaned = "".join(ch if ch.isalnum() or ch == " " else " " for ch in stripped.lower())
    return " ".join(cleaned.split())


def _strip_accents(text):
    return "".join(
        ch for ch in unicodedata.normalize("NFD", text or "")
        if unicodedata.category(ch) != "Mn"
    )


def is_affirmative(message):
    """True, ak správa znamená „áno" (s potvrdením vytvorenia)."""
    return _normalize_answer(message) in {
        "ano", "ano vytvor", "ano vytvorit", "potvrdzujem", "potvrdit",
        "ok", "vytvor", "vytvorit", "suhlasim", "jasne", "ano prosim",
    }


def is_negative(message):
    """True, ak správa znamená „nie" (zrušenie vytvorenia)."""
    return _normalize_answer(message) in {
        "nie", "ne", "zrusit", "nechcem", "nie dakujem",
    }
