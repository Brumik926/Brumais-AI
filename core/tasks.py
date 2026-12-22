"""Klient Google Tasks API v1 pre Brumais AI.

Čisté ``requests``, rovnaký vzor ako :mod:`core.calendar`.
Používa ten istý OAuth token (``config/calendar_token.json``),
ktorý ukladá ``tools/calendar_auth.py`` — ten teraz žiada
oprávnenie na kalendár aj úlohy naraz.

POZOR na účet: úlohy patria účtu, ktorým sa pri autorizácii
prihlásiš (brumik926@gmail.com, vlastník Personal mode
projektu). Google Tasks sa nedajú zdieľať medzi účtami ako
kalendár, takže Brumais vidí úlohy účtu brumik926, nie
úlohy iného účtu. Úlohy používa len Telegram bot a len
majiteľ (``OWNER_ID``).
"""

import logging
import os
from datetime import date
from urllib.parse import quote

import requests

from core import calendar as _calendar
from core.calendar import CalendarNotConnectedError

logger = logging.getLogger(__name__)

API_ROOT = "https://tasks.googleapis.com/tasks/v1"
TASKS_SCOPE = "https://www.googleapis.com/auth/tasks"
TIMEOUT = 20
MAX_TASKLISTS = 20
MAX_TASKS_PER_LIST = 50
DEFAULT_TASKLIST = "@default"


class TasksError(RuntimeError):
    """Chyba úloh so slovenskou správou, bez tajných údajov."""


class TasksNotConnectedError(TasksError):
    """Úlohy nie sú pripojené — chýba token alebo oprávnenie."""


_NOT_CONNECTED = (
    "Úlohy nie sú pripojené. Povoľ Google Tasks API v projekte "
    "a spusti tools/calendar_auth.py, prihlás sa účtom "
    "brumik926@gmail.com a povoľ prístup ku kalendáru aj úlohám."
)


def validate_task(title, notes="", due=""):
    """Overí názov, poznámku a termín úlohy. Vráti trojicu.

    :param due: ``YYYY-MM-DD`` alebo prázdny reťazec
    :raises ValueError: pri neplatnom názve alebo termíne
    """
    if not isinstance(title, str) or not title.strip():
        raise ValueError("Názov úlohy je povinný.")
    title = title.strip()
    if len(title) > 200:
        raise ValueError("Názov úlohy môže mať najviac 200 znakov.")
    if not isinstance(notes, str):
        raise ValueError("Poznámka úlohy musí byť text.")
    notes = notes.strip()
    if len(notes) > 2000:
        raise ValueError("Poznámka úlohy môže mať najviac 2000 znakov.")
    if due is None:
        due = ""
    if not isinstance(due, str):
        raise ValueError("Termín úlohy musí byť dátum YYYY-MM-DD.")
    due = due.strip()
    if due:
        try:
            date.fromisoformat(due)
        except ValueError:
            raise ValueError(
                f"Neplatný termín '{due}'. Použi formát YYYY-MM-DD."
            ) from None
    return title, notes, due


def _token_store():
    """``(access_token, refresh_data|None)`` — zdieľaný s kalendárom."""
    env_token = os.getenv("GOOGLE_TASKS_ACCESS_TOKEN", "").strip()
    if env_token:
        return env_token, None
    return _calendar._token_store()


def _request(method, path, params=None, json_body=None, _retried=False):
    """Jedno volanie Tasks API s obnovou tokenu pri 401."""
    access, data = _token_store()
    if not access:
        raise TasksNotConnectedError(_NOT_CONNECTED)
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
        raise TasksError(
            "Nepodarilo sa spojiť s Google Tasks."
        ) from error
    if response.status_code == 401 and data and not _retried:
        logger.info("Google token expiroval, obnovujem ho.")
        try:
            new_access = _calendar._refresh_access_token(data)
        except CalendarNotConnectedError as error:
            raise TasksNotConnectedError(_NOT_CONNECTED) from error
        return _request_with_token(
            method, path, new_access, params, json_body
        )
    return _handle_response(response)


def _request_with_token(method, path, access, params, json_body):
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
        raise TasksError(
            "Nepodarilo sa spojiť s Google Tasks."
        ) from error
    return _handle_response(response)


def _handle_response(response):
    if response.status_code == 401:
        raise TasksNotConnectedError(_NOT_CONNECTED)
    if response.status_code == 403:
        # Najčastejšie: Tasks API nie je povolené v projekte,
        # alebo starý token ešte nemá oprávnenie na úlohy.
        raise TasksNotConnectedError(
            "Google Tasks odmietol prístup. Skontroluj, či je "
            "v projekte povolené Google Tasks API, a spusti znova "
            "tools/calendar_auth.py (prihlásenie účtom "
            "brumik926@gmail.com, povoliť kalendár aj úlohy)."
        )
    if response.status_code == 404:
        raise TasksError("Zoznam úloh sa nenašiel.")
    if not response.ok:
        raise TasksError(
            f"Google Tasks vrátil chybu HTTP {response.status_code}."
        )
    try:
        return response.json()
    except ValueError as error:
        raise TasksError(
            "Google Tasks vrátil neplatnú odpoveď."
        ) from error


def format_task(item):
    """Úloha z API -> jednoduchý dict pre bota a agenta."""
    due = item.get("due", "") or ""
    return {
        "id": item.get("id", ""),
        "title": item.get("title", "(bez názvu)"),
        "notes": item.get("notes", ""),
        "due": due[:10],
        "status": item.get("status", "needsAction"),
        "completed": item.get("status") == "completed",
    }


def list_tasklists():
    """Zoznamy úloh prihláseného účtu: ``[{id, title}]``."""
    data = _request(
        "GET", "/users/@me/lists",
        params={"maxResults": str(MAX_TASKLISTS)},
    )
    return [
        {"id": item.get("id", ""), "title": item.get("title", "(bez názvu)")}
        for item in data.get("items", [])
    ]


def list_tasks(tasklist_id=DEFAULT_TASKLIST, show_completed=False):
    """Úlohy jedného zoznamu (predvolene len nedokončené)."""
    data = _request(
        "GET",
        f"/lists/{quote(tasklist_id, safe='@')}/tasks",
        params={
            "maxResults": str(MAX_TASKS_PER_LIST),
            "showCompleted": "true" if show_completed else "false",
        },
    )
    return [format_task(item) for item in data.get("items", [])]


def list_all_tasks(show_completed=False):
    """Úlohy zo všetkých zoznamov: ``[{list_id, list_title, tasks}]``."""
    groups = []
    for tasklist in list_tasklists():
        groups.append({
            "list_id": tasklist["id"],
            "list_title": tasklist["title"],
            "tasks": list_tasks(tasklist["id"], show_completed),
        })
    return groups


def format_tasks_text(groups):
    """Úlohy ako text po slovensky, napr. na Telegram."""
    total = sum(len(group["tasks"]) for group in groups)
    if total == 0:
        return "Nemáš žiadne nedokončené úlohy. ✅"
    lines = ["✅ Tvoje úlohy:"]
    for group in groups:
        if not group["tasks"]:
            continue
        lines.append(f"\n📋 {group['list_title']}")
        for task in group["tasks"]:
            mark = "✔" if task["completed"] else "•"
            line = f"{mark} {task['title']}"
            if task["due"]:
                line += f" (do {task['due']})"
            lines.append(line)
            if task["notes"]:
                lines.append(f"   {task['notes']}")
    return "\n".join(lines)


def create_task(title, notes="", due="", tasklist_id=DEFAULT_TASKLIST):
    """Vytvorí úlohu a vráti ju. Termín je len dátum (čas Google ignoruje)."""
    title, notes, due = validate_task(title, notes, due)
    body = {"title": title}
    if notes:
        body["notes"] = notes
    if due:
        body["due"] = f"{due}T00:00:00.000Z"
    data = _request(
        "POST",
        f"/lists/{quote(tasklist_id, safe='@')}/tasks",
        json_body=body,
    )
    return format_task(data)
