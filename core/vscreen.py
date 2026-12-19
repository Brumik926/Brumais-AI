"""Bezpečný lokálny klient pre Agent-VScreen.

Prvá fáza zámerne neponúka všeobecný ``act`` nástroj. Gemini preto
nemôže poslať ľubovoľný text s ťuknutiami, písaním alebo systémovým
príkazom. Povolené sú iba tri pevné operácie:

* zistenie stavu,
* zoznam nainštalovaných aplikácií,
* otvorenie Android Nastavení a overenie, že sú na virtuálnej
  obrazovke.

Pripojenie je iba na loopback adresu toho istého telefónu. Token sa
číta z lokálneho ``config/.env`` a nikdy sa nevkladá do chýb ani
výstupov.
"""

import json
import os
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from core import config

DEFAULT_URL = "http://127.0.0.1:18765"
SETTINGS_PACKAGE = "com.android.settings"
MAX_RESPONSE_CHARS = 6000


class VScreenError(Exception):
    """Chyba Agent-VScreen vhodná na zobrazenie používateľovi."""


def _base_url():
    raw = (getattr(config, "VSCREEN_URL", "") or DEFAULT_URL).strip()
    parsed = urlparse(raw)
    if parsed.scheme != "http" or parsed.hostname not in (
        "127.0.0.1",
        "localhost",
        "::1",
    ):
        raise VScreenError(
            "VSCREEN_URL musí byť lokálna HTTP adresa 127.0.0.1, "
            "localhost alebo ::1. Vzdialené a verejné adresy sú "
            "v tejto fáze zakázané."
        )
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise VScreenError("VSCREEN_URL nesmie obsahovať prihlasovacie údaje, query ani fragment.")
    return raw.rstrip("/")


def _token():
    token = (getattr(config, "VSCREEN_TOKEN", "") or os.getenv("VSCREEN_TOKEN", "")).strip()
    if not token:
        raise VScreenError(
            "Chýba VSCREEN_TOKEN v lokálnom config/.env. "
            "Token sem neposielaj; vlož ho iba do tohto súboru v Termuxe."
        )
    return token


def _format_result(payload):
    if not isinstance(payload, dict):
        raise VScreenError("Agent-VScreen vrátil neplatnú odpoveď.")
    text = payload.get("text")
    if isinstance(text, str) and text.strip():
        stripped = text.strip()
        # Status vracia JSON ako text. Do Telegramu/Gemini patrí iba
        # krátky súhrn, nie interné diagnostické a sieťové údaje.
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if (
            isinstance(parsed, dict)
            and isinstance(parsed.get("data"), dict)
            and "ready" in parsed["data"]
            and "connection" in parsed["data"]
        ):
            data = parsed["data"]
            lines = [
                f"Agent-VScreen: {'READY' if data.get('ready') else 'NOT READY'}",
                f"Verzia: {data.get('app_version') or 'neznáma'}",
                f"Pripojenie: {data.get('connection') or 'neznáme'}",
                f"Oprávnenie: {data.get('privilege') or 'neznáme'}",
                "Prístupnosť: "
                + ("pripojená" if data.get("accessibility_connected") else "nepripojená"),
            ]
            if data.get("screen"):
                lines.append(f"Virtuálna obrazovka: {data['screen']}")
            return "\n".join(lines)
        if (
            isinstance(parsed, dict)
            and isinstance(parsed.get("data"), dict)
            and isinstance(parsed["data"].get("apps"), list)
        ):
            apps = parsed["data"]["apps"]
            if not apps:
                return "Nenašli sa žiadne aplikácie."
            lines = [f"Nájdené aplikácie ({len(apps)}):"]
            for app in apps[:50]:
                if isinstance(app, dict):
                    name = app.get("name") or "Bez názvu"
                    package = app.get("package") or "neznámy balík"
                    lines.append(f"- {name} ({package})")
            if len(apps) > 50:
                lines.append(f"… a ďalších {len(apps) - 50}")
            return "\n".join(lines)
        return stripped[:MAX_RESPONSE_CHARS]
    # Štruktúrovaná odpoveď bez textu: ukáž iba bezpečné stavové polia,
    # nie celý payload, ktorý môže obsahovať obsah obrazovky.
    safe = {
        key: payload.get(key)
        for key in ("ok", "code", "next", "outcome", "session")
        if key in payload
    }
    screen = payload.get("screen")
    if isinstance(screen, dict) and screen.get("app"):
        safe["app"] = screen["app"]
    return json.dumps(safe, ensure_ascii=False)


def run_command(args, timeout=30):
    """Spustí jednu pevnú VScreen operáciu cez lokálne HTTP API.

    ``args`` je zoznam argumentov, nie shell príkaz. Volajúci v tejto
    fáze nesmie odovzdať ľubovoľný používateľský ani modelový text.
    """
    if not isinstance(args, (list, tuple)) or not args:
        raise VScreenError("Neplatná VScreen operácia.")
    if any(not isinstance(arg, str) or "\x00" in arg for arg in args):
        raise VScreenError("Neplatné argumenty VScreen operácie.")

    body = json.dumps(
        {
            "args": list(args),
            "session": "brumais",
            "request_id": uuid.uuid4().hex,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = Request(
        _base_url() + "/v2/run",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {_token()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-VScreen-Lang": "en",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(1024 * 1024)
    except HTTPError as error:
        if error.code in (401, 403):
            raise VScreenError(
                "Agent-VScreen odmietol lokálny token. Skontroluj "
                "VSCREEN_TOKEN v config/.env a oprávnenie agenta Brumais."
            ) from None
        raise VScreenError(
            f"Agent-VScreen vrátil HTTP {error.code}."
        ) from None
    except (URLError, TimeoutError, OSError):
        raise VScreenError(
            "Agent-VScreen nie je dostupný na lokálnej adrese. "
            "Skontroluj, či beží a či je lokálne pripojenie Ready."
        ) from None

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise VScreenError("Agent-VScreen vrátil nečitateľnú odpoveď.") from None
    return payload


def _require_ok(payload, action):
    if payload.get("ok") is not True:
        code = payload.get("code") or "UNKNOWN"
        detail = _format_result(payload)
        raise VScreenError(
            f"{action} sa nepodarilo ({code}). Úplný stav:\n{detail}"
        )
    return _format_result(payload)


def status():
    """Vráti stav Agent-VScreen bez vykonania akcie."""
    return _require_ok(run_command(["status"]), "Zistenie stavu")


def apps(keyword=""):
    """Vráti zoznam aplikácií, voliteľne filtrovaný krátkym slovom."""
    if keyword is None:
        keyword = ""
    if not isinstance(keyword, str):
        raise VScreenError("Kľúčové slovo musí byť text.")
    keyword = keyword.strip()
    if len(keyword) > 80 or any(ord(char) < 32 for char in keyword):
        raise VScreenError("Kľúčové slovo je príliš dlhé alebo neplatné.")
    args = ["apps"]
    if keyword:
        args.append(keyword)
    return _require_ok(run_command(args), "Zistenie aplikácií")


def open_settings():
    """Otvorí Nastavenia a overí očakávanú aplikáciu na obrazovke."""
    launch = run_command(["launch", SETTINGS_PACKAGE], timeout=45)
    _require_ok(launch, "Otvorenie Nastavení")

    # Samotné úspešné spustenie nestačí: overíme, že virtuálna
    # obrazovka naozaj ukazuje Nastavenia. Ak nie, nič ďalšie nerobíme
    # a vrátime úplný stav namiesto hádania.
    check = run_command(
        ["act", f"wait app:{SETTINGS_PACKAGE} 5s"], timeout=20
    )
    result = _require_ok(check, "Overenie Nastavení")
    screen = check.get("screen") if isinstance(check, dict) else None
    app = screen.get("app") if isinstance(screen, dict) else None
    if app and app != SETTINGS_PACKAGE:
        raise VScreenError(
            "Nastavenia sa nepodarilo overiť; na virtuálnej obrazovke "
            f"je {app}. Úplný stav:\n{result}"
        )
    return "✅ Nastavenia sú otvorené na virtuálnej obrazovke.\n" + result
