"""Register nástrojov pre agenta.

Všetky nástroje sú LEN NA ČÍTANIE. Žiadny nástroj nič nezapisuje
na GitHub, nemení súbory ani neposiela správy. Sú to tenké wrappery
nad :mod:`core.github_api`, s validáciou argumentov a orezaním
výstupu, aby sa do promptu nedostal neúmerne veľký text.

Každý nástroj má názov, slovenský popis a schému parametrov
(JSON Schema), ktorú agent dostane v prompte.
"""

import logging

from core.github_api import (
    GitHubAPIError,
    get_analysis_context,
    get_recent_commits,
    get_repository_status,
    list_repository_files,
)
from core.config import GITHUB_REPOSITORY, GITHUB_BRANCH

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
]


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


def run_tool(name, arguments=None):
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
        else:  # pragma: no cover - názov už overený vyššie
            raise ValueError(f"Neznámy nástroj: {name}")
    except (GitHubAPIError, ValueError) as error:
        logger.warning("Nástroj %s zlyhal: %s", name, error)
        return f"Chyba nástroja {name}: {error}"

    if len(result) > MAX_OUTPUT_CHARS:
        result = result[:MAX_OUTPUT_CHARS] + "\n… (výstup orezaný)"
    return result
