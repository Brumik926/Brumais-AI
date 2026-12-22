"""Čakajúce akcie agenta na potvrdenie používateľom.

Zápisové MCP nástroje (fs_write, fs_edit, shell_run) agent
z voľného chatu nikdy nespustí hneď. Najprv si akciu uloží
sem a používateľovi ukáže presne, čo sa chystá urobiť.
Až keď používateľ odpovie „áno", akcia sa vykoná; pri „nie"
sa zruší. Potvrdenie platí 10 minút.
"""

import json
import sqlite3
from datetime import datetime, timezone

from core.memory import DB as MEMORY_DB

PENDING_TTL_SECONDS = 600


def _table(db):
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_tool_actions (
            user_id TEXT PRIMARY KEY,
            tool_name TEXT NOT NULL,
            arguments_json TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def save_pending_action(user_id, tool_name, arguments):
    with sqlite3.connect(MEMORY_DB) as db:
        _table(db)
        db.execute(
            """
            INSERT INTO pending_tool_actions
                (user_id, tool_name, arguments_json)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                tool_name = excluded.tool_name,
                arguments_json = excluded.arguments_json,
                created_at = CURRENT_TIMESTAMP
            """,
            (str(user_id), tool_name,
             json.dumps(arguments or {}, ensure_ascii=False)),
        )


def get_pending_action(user_id):
    """Čakajúca akcia {'name', 'arguments'}, alebo None."""
    with sqlite3.connect(MEMORY_DB) as db:
        _table(db)
        row = db.execute(
            "SELECT tool_name, arguments_json, created_at"
            " FROM pending_tool_actions WHERE user_id = ?",
            (str(user_id),),
        ).fetchone()
    if row is None:
        return None
    tool_name, arguments_json, created_at = row
    try:
        created = datetime.fromisoformat(created_at)
        arguments = json.loads(arguments_json)
    except (TypeError, ValueError):
        clear_pending_action(user_id)
        return None
    if (datetime.now(timezone.utc).replace(tzinfo=None) - created).total_seconds() > PENDING_TTL_SECONDS:
        clear_pending_action(user_id)
        return None
    return {"name": tool_name, "arguments": arguments}


def clear_pending_action(user_id):
    with sqlite3.connect(MEMORY_DB) as db:
        _table(db)
        db.execute(
            "DELETE FROM pending_tool_actions WHERE user_id = ?",
            (str(user_id),),
        )


def _short(text, limit=300):
    text = str(text or "")
    return text if len(text) <= limit else text[:limit] + "…"


def describe_action(name, arguments):
    """Slovenský popis akcie na potvrdenie — presne, čo sa vykoná."""
    arguments = arguments or {}
    if name == "shell_run":
        return (
            "Spustiť v termináli príkaz:\n"
            f"{_short(arguments.get('command'), 500)}"
            + (f"\n(v priečinku {arguments['cwd']})"
               if arguments.get("cwd") else "")
        )
    if name == "fs_write":
        return (
            f"Zapísať súbor {arguments.get('path')} "
            f"({len(str(arguments.get('content') or ''))} znakov):\n"
            f"{_short(arguments.get('content'))}"
        )
    if name == "fs_edit":
        return (
            f"Upraviť súbor {arguments.get('path')}:\n"
            f"nahradiť: {_short(arguments.get('old_text'), 200)}\n"
            f"za: {_short(arguments.get('new_text'), 200)}"
        )
    if name == "tasks_create":
        text = f"Vytvoriť úlohu „{arguments.get('title')}“"
        if arguments.get("due"):
            text += f" s termínom {arguments['due']}"
        if arguments.get("notes"):
            text += f"\nPoznámka: {_short(arguments['notes'], 300)}"
        return text
    if name == "github_write":
        return (
            f"GitHub zápis {arguments.get('action')} v {arguments.get('repo')}:\n"
            f"{_short(arguments.get('title') or arguments.get('body'), 300)}"
        )
    return f"Vykonať nástroj {name} s argumentmi {_short(arguments)}"
