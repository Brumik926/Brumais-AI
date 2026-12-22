"""Register nástrojov pre agenta.

GitHub nástroje sú LEN NA ČÍTANIE. Kalendárové nástroje čítajú
udalosti z Google Kalendára; ``calendar_create`` udalosť aj
vytvorí — ale agent ho z voľného chatu nikdy nespustí hneď,
najprv si vytvorenie uloží na potvrdenie (pozri
:mod:`core.agent`). Priama cesta (Telegram ``/kalendar vytvor``) potvrdenie
nepotrebuje, lebo ju používateľ zadal výslovne.
"""

import logging
from datetime import datetime

from core import calendar as calendar_client
from core.calendar import CalendarError
from core.github_api import (
    GitHubAPIError,
    get_analysis_context,
    get_recent_commits,
    get_repository_status,
    list_repository_files,
)
from core.config import GITHUB_REPOSITORY, GITHUB_BRANCH
from core.mcp_client import MCPError, call_mcp_tool
from core import tasks as tasks_client
from core.tasks import TasksError
from core import vscreen
from core.vscreen import VScreenError

logger = logging.getLogger(__name__)

MAX_OUTPUT_CHARS = 6000

TOOLS = [
    {
        "name": "github_status",
        "description": (
            "Stav repozitára a vetvy: názov, viditeľnosť, posledný commit "
            "a jeho správa."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "github_files",
        "description": (
            "Zoznam súborov a priečinkov v repozitári na zadanej ceste. "
            "Bez cesty vypíše koreň repozitára."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Cesta v repozitári, napr. 'core' alebo ''.",
                },
            },
        },
    },
    {
        "name": "github_log",
        "description": "Posledné commity na vetve, s dátumom a správou.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Počet commitov (1 až 20, predvolene 7).",
                },
            },
        },
    },
    {
        "name": "github_analyze",
        "description": (
            "Kontext repozitára na analýzu: zoznam vybraných zdrojových "
            "súborov s ich (redigovaným) obsahom. Použi, keď sa máš "
            "vyjadriť ku kódu projektu."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "calendar_today",
        "description": "Dnešné udalosti z Google Kalendára.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "calendar_list",
        "description": (
            "Udalosti z Google Kalendára na jeden deň. Bez dátumu "
            "vráti dnešné udalosti."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "date": {
                    "type": "string",
                    "description": "Dátum vo formáte YYYY-MM-DD.",
                },
            },
        },
    },
    {
        "name": "calendar_create",
        "description": (
            "Vytvorí udalosť v Google Kalendári. VŽDY vyžaduje "
            "potvrdenie používateľa — agent ho nikdy nespustí hneď, "
            "najprv sa používateľa spýta, či udalosť naozaj vytvoriť."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Názov udalosti."},
                "start": {
                    "type": "string",
                    "description": "Začiatok, formát YYYY-MM-DD HH:MM.",
                },
                "end": {
                    "type": "string",
                    "description": "Koniec, formát YYYY-MM-DD HH:MM.",
                },
                "description": {
                    "type": "string",
                    "description": "Popis udalosti (nepovinný).",
                },
            },
            "required": ["title", "start", "end"],
        },
        "requires_confirmation": True,
    },
    {
        "name": "tasks_list",
        "description": "Nedokončené úlohy z Google Tasks (všetky zoznamy).",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "tasks_create",
        "description": (
            "Vytvorí úlohu v Google Tasks. VŽDY vyžaduje potvrdenie "
            "používateľa — agent ju nikdy neuloží hneď, najprv ukáže "
            "presné znenie a čaká na „áno“."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Názov úlohy."},
                "notes": {"type": "string", "description": "Poznámka (nepovinná)."},
                "due": {"type": "string", "description": "Termín YYYY-MM-DD (nepovinný)."},
            },
            "required": ["title"],
        },
        "requires_confirmation": True,
    },
    {
        "name": "fs_list",
        "description": "Vypíše obsah priečinka v telefóne (cez Brumik MCP).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Cesta, napr. 'Brumais-AI'."}}},
    },
    {
        "name": "fs_read",
        "description": "Prečíta textový súbor v telefóne (cez Brumik MCP).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]},
    },
    {
        "name": "fs_search",
        "description": "Hľadá text v súboroch v telefóne (cez Brumik MCP).",
        "parameters": {"type": "object", "properties": {
            "pattern": {"type": "string"},
            "path": {"type": "string"},
            "glob": {"type": "string"}}, "required": ["pattern"]},
    },
    {
        "name": "git",
        "description": "Git len na čítanie v lokálnom repozitári: status, diff, log, branch.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string"},
            "path": {"type": "string"}}, "required": ["action"]},
    },

    {
        "name": "fs_write",
        "description": "Zapíše textový súbor v telefóne. VŽDY vyžaduje potvrdenie používateľa.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}},
            "required": ["path", "content"]},
        "requires_confirmation": True,
    },
    {
        "name": "fs_edit",
        "description": "Nahradí text v súbore v telefóne. VŽDY vyžaduje potvrdenie používateľa.",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}, "old_text": {"type": "string"},
            "new_text": {"type": "string"}},
            "required": ["path", "old_text", "new_text"]},
        "requires_confirmation": True,
    },
    {
        "name": "shell_run",
        "description": "Spustí príkaz v termináli telefónu (testy, buildy, skripty). VŽDY vyžaduje potvrdenie používateľa.",
        "parameters": {"type": "object", "properties": {
            "command": {"type": "string"}, "cwd": {"type": "string"}},
            "required": ["command"]},
        "requires_confirmation": True,
    },
    {
        "name": "github_read",
        "description": "GitHub len na čítanie cez MCP: repos, files, read, commits, issues, prs, actions. repo vo formáte vlastník/názov.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string"}, "repo": {"type": "string"},
            "path": {"type": "string"}}, "required": ["action"]},
    },
    {
        "name": "github_write",
        "description": "Zápis na GitHub cez MCP: create_issue, comment_issue, create_pr. VŽDY vyžaduje potvrdenie používateľa.",
        "parameters": {"type": "object", "properties": {
            "action": {"type": "string"}, "repo": {"type": "string"},
            "title": {"type": "string"}, "body": {"type": "string"},
            "number": {"type": "integer"}, "head": {"type": "string"},
            "base": {"type": "string"}}, "required": ["action", "repo"]},
        "requires_confirmation": True,
    },
    {
        "name": "vscreen_status",
        "description": "Stav Agent-VScreen na tomto telefóne. Len čítanie, nič neovláda.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "vscreen_apps",
        "description": "Zoznam nainštalovaných aplikácií cez Agent-VScreen. Len čítanie; keyword je nepovinný filter.",
        "parameters": {"type": "object", "properties": {
            "keyword": {"type": "string"}}},
    },
    {
        "name": "vscreen_open_settings",
        "description": "Otvorí Android Nastavenia na virtuálnej obrazovke Agent-VScreen a overí výsledok. Nič v Nastaveniach nemení.",
        "parameters": {"type": "object", "properties": {}},
    },
]# Nástroje, ktoré agent nesmie spustiť bez potvrdenia používateľa.
REQUIRES_CONFIRMATION = {
    tool["name"] for tool in TOOLS if tool.get("requires_confirmation")
}


def list_tools():
    """Vráti popis všetkých nástrojov (názov, popis, schéma parametrov)."""
    return [dict(tool) for tool in TOOLS]


def _tool_names():
    return {tool["name"] for tool in TOOLS}


def _format_status(data):
    return (
        f"Repozitár: {data['full_name']} ({data['visibility']})\n"
        f"Vetva: {data['branch']}\n"
        f"Posledný commit: {data['commit_sha'][:7]}\n"
        f"Správa: {data['commit_message']}\n"
        f"URL: {data['html_url']}"
    )


def _format_files(entries, path):
    if not entries:
        return "V tomto priečinku nie sú žiadne položky."
    lines = [f"Súbory: {path or '/'}"]
    lines.extend(
        f"{'📁' if item['type'] == 'dir' else '📄'} {item['name']}"
        for item in entries[:60]
    )
    if len(entries) > 60:
        lines.append(f"… a ďalších {len(entries) - 60} položiek.")
    return "\n".join(lines)


def _format_commits(commits):
    if not commits:
        return "Žiadne commity."
    return "\n\n".join(
        f"• {item['sha'][:7]} – {item['message']}\n{item['date']}"
        for item in commits
    )


def _format_calendar(events, day_label):
    return calendar_client.format_events_text(events, day_label)


def run_tool(name, arguments=None, confirmed=False):
    """Spustí nástroj a vráti jeho výstup ako text (pozorovanie pre agenta).

    :param name: názov nástroja z :func:`list_tools`
    :param arguments: dict argumentov podľa schémy nástroja
    :raises ValueError: pri neznámom nástroji alebo neplatných argumentoch
    """
    if name not in _tool_names():
        raise ValueError(f"Neznámy nástroj: {name}")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValueError("Argumenty nástroja musia byť objekt (dict).")

    # Validácia argumentov pred volaním: chyba v argumentoch je chyba
    # volajúceho, preto vyhodí výnimku (agent sa z nej vie poučiť).
    path = ""
    limit = 7
    if name == "calendar_list":
        cal_date = arguments.get("date", "") or ""
        if cal_date and not isinstance(cal_date, str):
            raise ValueError("Argument 'date' musí byť text YYYY-MM-DD.")
    elif name == "calendar_create":
        title = arguments.get("title", "")
        start = arguments.get("start", "")
        end = arguments.get("end", "")
        description = arguments.get("description", "")
        if not isinstance(title, str) or not isinstance(start, str) \
                or not isinstance(end, str) or not isinstance(description, str):
            raise ValueError("Argumenty calendar_create musia byť text.")
        # Validácia časov tu, aby agent dostal chybu skôr, než sa
        # čokoľvek uloží na potvrdenie.
        calendar_client.validate_event(title, start, end)
    elif name == "tasks_create":
        tasks_client.validate_task(
            arguments.get("title", ""),
            arguments.get("notes", "") or "",
            arguments.get("due", "") or "",
        )
    if name == "github_files":
        path = arguments.get("path", "")
        if not isinstance(path, str):
            raise ValueError("Argument 'path' musí byť text.")
    elif name == "github_log":
        limit = arguments.get("limit", 7)
        if not isinstance(limit, int) or isinstance(limit, bool):
            raise ValueError("Argument 'limit' musí byť celé číslo.")
        limit = max(1, min(limit, 20))

    try:
        if name == "github_status":
            result = _format_status(
                get_repository_status(GITHUB_REPOSITORY, GITHUB_BRANCH)
            )
        elif name == "github_files":
            result = _format_files(
                list_repository_files(GITHUB_REPOSITORY, path, GITHUB_BRANCH),
                path,
            )
        elif name == "github_log":
            result = _format_commits(
                get_recent_commits(GITHUB_REPOSITORY, GITHUB_BRANCH, limit)
            )
        elif name == "github_analyze":
            result = get_analysis_context(GITHUB_REPOSITORY, GITHUB_BRANCH)
        elif name == "calendar_today":
            events = calendar_client.today_events()
            result = _format_calendar(
                events, datetime.now(calendar_client.TZ).date().isoformat()
            )
        elif name == "calendar_list":
            cal_date = arguments.get("date", "") or ""
            if cal_date:
                day = calendar_client.parse_day(cal_date)
                events = calendar_client.list_events_for_day(day)
                result = _format_calendar(events, day.isoformat())
            else:
                events = calendar_client.today_events()
                result = _format_calendar(
                    events, datetime.now(calendar_client.TZ).date().isoformat()
                )
        elif name == "calendar_create":
            event = calendar_client.create_event(
                arguments.get("title", ""),
                arguments.get("start", ""),
                arguments.get("end", ""),
                arguments.get("description", ""),
            )
            result = (
                "✅ Udalosť vytvorená: "
                f"{event['title']} ({event['start']} – {event['end']})"
            )
        elif name == "tasks_list":
            result = tasks_client.format_tasks_text(
                tasks_client.list_all_tasks()
            )
        elif name == "tasks_create":
            task = tasks_client.create_task(
                arguments.get("title", ""),
                arguments.get("notes", "") or "",
                arguments.get("due", "") or "",
            )
            result = f"✅ Úloha vytvorená: {task['title']}"
            if task["due"]:
                result += f" (do {task['due']})"
        elif name in ("fs_list", "fs_read", "fs_search", "git",
                      "fs_write", "fs_edit", "shell_run",
                      "github_read", "github_write"):
            result = call_mcp_tool(name, arguments, confirmed=confirmed)
        elif name == "vscreen_status":
            result = vscreen.status()
        elif name == "vscreen_apps":
            result = vscreen.apps(arguments.get("keyword", ""))
        elif name == "vscreen_open_settings":
            result = vscreen.open_settings()
    except (GitHubAPIError, CalendarError, TasksError, MCPError, VScreenError, ValueError) as error:
        logger.warning("Nástroj %s zlyhal: %s", name, error)
        return f"Chyba nástroja {name}: {error}"

    if len(result) > MAX_OUTPUT_CHARS:
        result = result[:MAX_OUTPUT_CHARS] + "\n… (výstup orezaný)"
    return result
