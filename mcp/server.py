#!/usr/bin/env python3
"""Brumik MCP server — vývojárske nástroje pre Brumaisa a AndCode.

Čistý Python (len štandardná knižnica), aby bežal v Termuxe bez
inštalácie závislostí. Dva režimy:

  python3 server.py            # stdio (Brumais, lokálni klienti)
  python3 server.py --http     # HTTP na 127.0.0.1:8766 (AndCode)

HTTP režim vyžaduje premennú MCP_TOKEN a klient posiela
hlavičku "Authorization: Bearer <token>". Token nikdy nepatrí
do repozitára, len do lokálneho config/.env v Termuxe.

Bezpečnosť:
- všetky cesty sú obmedzené na pracovný priečinok MCP_WORKSPACE
  (predvolene domovský priečinok používateľa),
- súbory s tajomstvami (.env, *.key, *.pem, id_rsa...) sa nedajú
  čítať ani zapisovať cez nástroje,
- nebezpečné shell príkazy vyžadujú confirm=true,
- shell má časový limit a strop na veľkosť výstupu.
"""

import argparse
import base64
import mimetypes
import urllib.error
import urllib.request
import fnmatch
import json
import os
import platform
import re
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SERVER_NAME = "brumik-mcp"
SERVER_VERSION = "0.2.0"
PROTOCOL_VERSION = "2025-03-26"

WORKSPACE = Path(os.environ.get("MCP_WORKSPACE", str(Path.home()))).expanduser().resolve()
MAX_OUTPUT = 60_000
MAX_READ = 200_000

SECRET_PATTERNS = [
    ".env", ".env.*", "*.key", "*.pem", "*.p12", "*.pfx",
    "id_rsa*", "id_ed25519*", ".netrc", "credentials*",
    "*secret*", "*token*",
]
# .env.example je šablóna bez tajomstiev, tá je povolená.
SECRET_ALLOW = {".env.example", ".env.sample", ".env.template"}

RISKY_SHELL = [
    r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)\b",
    r"\brm\s+-[a-z]*r\b",
    r"\bmkfs\b", r"\bdd\b.*\bof=/dev/", r">\s*/dev/(sd|mmcblk|block)",
    r"\bshutdown\b", r"\breboot\b", r"\bhalt\b", r"\bpoweroff\b",
    r"\bchmod\s+-R\s+777\b", r"\bchown\s+-R\b",
    r"git\s+push\b.*--force", r"git\s+reset\s+--hard",
    r"git\s+clean\s+-[a-z]*f",
    r":\(\)\s*\{",  # fork bomba
]


class ToolError(Exception):
    pass


def resolve_path(raw: str) -> Path:
    """Prevedie cestu od klienta na absolútnu cestu vnútri workspace."""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = WORKSPACE / p
    p = p.resolve()
    if p != WORKSPACE and WORKSPACE not in p.parents:
        raise ToolError(f"Cesta je mimo povoleného priečinka {WORKSPACE}: {raw}")
    return p


def check_not_secret(p: Path) -> None:
    name = p.name.lower()
    if name in SECRET_ALLOW:
        return
    for pattern in SECRET_PATTERNS:
        if fnmatch.fnmatch(name, pattern):
            raise ToolError(
                f"Súbor {p.name} vyzerá ako súbor s tajomstvami, "
                "cez MCP sa nečíta ani nezapisuje."
            )


def truncate(text: str, limit: int = MAX_OUTPUT) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [skrátené, celkovo {len(text)} znakov]"


# ---------------------------------------------------------------- nástroje

def tool_fs_list(args):
    p = resolve_path(args.get("path", "."))
    if not p.is_dir():
        raise ToolError(f"Nie je priečinok: {p}")
    lines = []
    for child in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
        if child.is_dir():
            lines.append(f"[dir]  {child.name}/")
        else:
            lines.append(f"[file] {child.name}  ({child.stat().st_size} B)")
    return "\n".join(lines) or "(prázdny priečinok)"


def tool_fs_read(args):
    p = resolve_path(args["path"])
    check_not_secret(p)
    if not p.is_file():
        raise ToolError(f"Súbor neexistuje: {p}")
    data = p.read_bytes()
    if b"\x00" in data[:4096]:
        raise ToolError("Binárny súbor, textové čítanie nedáva zmysel.")
    text = data.decode("utf-8", errors="replace")
    start = int(args.get("start_line", 1))
    count = args.get("line_count")
    if start > 1 or count:
        all_lines = text.splitlines()
        end = start - 1 + int(count) if count else len(all_lines)
        text = "\n".join(all_lines[start - 1:end])
    return truncate(text, MAX_READ)


def tool_fs_write(args):
    p = resolve_path(args["path"])
    check_not_secret(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    content = args["content"]
    p.write_text(content, encoding="utf-8")
    return f"Zapísané: {p} ({len(content.encode('utf-8'))} B)"


def tool_fs_edit(args):
    p = resolve_path(args["path"])
    check_not_secret(p)
    if not p.is_file():
        raise ToolError(f"Súbor neexistuje: {p}")
    text = p.read_text(encoding="utf-8")
    old, new = args["old_text"], args["new_text"]
    occurrences = text.count(old)
    if occurrences == 0:
        raise ToolError("old_text sa v súbore nenašiel, nič sa nezmenilo.")
    if occurrences > 1 and not args.get("replace_all"):
        raise ToolError(
            f"old_text sa vyskytuje {occurrences}×. Spresni ho, "
            "alebo nastav replace_all=true."
        )
    p.write_text(text.replace(old, new), encoding="utf-8")
    return f"Upravené: {p} (nahradené {occurrences}×)"


def tool_fs_search(args):
    root = resolve_path(args.get("path", "."))
    pattern = args["pattern"]
    glob = args.get("glob", "*")
    try:
        regex = re.compile(pattern)
    except re.error as e:
        raise ToolError(f"Neplatný regulárny výraz: {e}")
    hits, scanned = [], 0
    for p in root.rglob(glob):
        if not p.is_file() or ".git" in p.parts or "node_modules" in p.parts:
            continue
        try:
            check_not_secret(p)
        except ToolError:
            continue
        scanned += 1
        if scanned > 5000:
            break
        try:
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if regex.search(line):
                    hits.append(f"{p.relative_to(WORKSPACE)}:{i}: {line.strip()[:200]}")
                    if len(hits) >= 200:
                        return truncate("\n".join(hits) + "\n... [viac výsledkov skrátených]")
        except OSError:
            continue
    return "\n".join(hits) if hits else "(nič sa nenašlo)"


def tool_shell_run(args):
    command = args["command"]
    if not args.get("confirm"):
        for pattern in RISKY_SHELL:
            if re.search(pattern, command):
                raise ToolError(
                    "Príkaz vyzerá nebezpečne (mazanie/reset/vypnutie). "
                    "Ak ho naozaj chceš spustiť, zopakuj s confirm=true. "
                    f"Príkaz: {command}"
                )
    cwd = resolve_path(args.get("cwd", "."))
    timeout = min(int(args.get("timeout_seconds", 120)), 600)
    try:
        proc = subprocess.run(
            command, shell=True, cwd=str(cwd), timeout=timeout,
            capture_output=True, text=True,
        )
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        raise ToolError(f"Príkaz prekročil limit {timeout} s a bol zastavený.\n{truncate(out)}")
    parts = [f"exit code: {proc.returncode}"]
    if proc.stdout:
        parts.append("--- stdout ---\n" + proc.stdout)
    if proc.stderr:
        parts.append("--- stderr ---\n" + proc.stderr)
    return truncate("\n".join(parts))


def tool_git(args):
    action = args["action"]
    repo = resolve_path(args.get("path", "."))
    allowed = {
        "status": ["git", "status", "--short", "--branch"],
        "diff": ["git", "diff"],
        "diff_staged": ["git", "diff", "--staged"],
        "log": ["git", "log", "--oneline", "-20"],
        "branch": ["git", "branch", "-a"],
    }
    if action not in allowed:
        raise ToolError(f"Nepovolená git akcia: {action}. Povolené: {', '.join(allowed)}")
    proc = subprocess.run(allowed[action], cwd=str(repo), capture_output=True, text=True, timeout=60)
    out = (proc.stdout or "") + (proc.stderr or "")
    return truncate(out.strip() or "(žiadny výstup)")


def tool_system_info(args):
    return json.dumps({
        "server": f"{SERVER_NAME} {SERVER_VERSION}",
        "workspace": str(WORKSPACE),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "cwd": os.getcwd(),
    }, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- GitHub

def _github_request(method, path, body=None):
    token = os.environ.get("MCP_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise ToolError(
            "Chýba GitHub token. Nastav GITHUB_TOKEN len lokálne "
            "v config/.env, nikdy do repozitára ani do chatu."
        )
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "brumik-mcp",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        raise ToolError(f"GitHub API {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise ToolError(f"GitHub nedostupný: {e.reason}")


def _repo(args):
    repo = args.get("repo", "")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
        raise ToolError("repo musí byť vo formáte vlastník/názov.")
    return repo


def tool_github_read(args):
    action = args["action"]
    if action == "repos":
        data = _github_request("GET", "/user/repos?per_page=50&sort=updated")
        return "\n".join(
            f"{r['full_name']} ({'private' if r['private'] else 'public'})"
            for r in data) or "(žiadne repozitáre)"
    repo = _repo(args)
    if action == "files":
        path = (args.get("path") or "").strip("/")
        data = _github_request("GET", f"/repos/{repo}/contents/{path}")
        if isinstance(data, dict):
            return f"{data['name']} ({data.get('size', 0)} B) — použi action=read"
        return "\n".join(
            f"[{'dir' if i['type'] == 'dir' else 'file'}] {i['name']}"
            for i in data)
    if action == "read":
        path = (args.get("path") or "").strip("/")
        data = _github_request("GET", f"/repos/{repo}/contents/{path}")
        if data.get("encoding") != "base64":
            raise ToolError("Súbor sa nedá prečítať ako text.")
        return truncate(base64.b64decode(data["content"]).decode("utf-8", "replace"),
                        MAX_READ)
    if action == "commits":
        data = _github_request("GET", f"/repos/{repo}/commits?per_page=15")
        return "\n".join(
            f"{c['sha'][:7]} {c['commit']['message'].splitlines()[0]}"
            for c in data)
    if action == "issues":
        data = _github_request("GET", f"/repos/{repo}/issues?state=open&per_page=20")
        return "\n".join(f"#{i['number']} {i['title']}" for i in data) or "(žiadne otvorené issues)"
    if action == "prs":
        data = _github_request("GET", f"/repos/{repo}/pulls?state=open&per_page=20")
        return "\n".join(
            f"#{i['number']} {i['title']} ({i['head']['ref']} -> {i['base']['ref']})"
            for i in data) or "(žiadne otvorené PR)"
    if action == "actions":
        data = _github_request("GET", f"/repos/{repo}/actions/runs?per_page=10")
        return "\n".join(
            f"#{r['run_number']} {r['name']}: {r['status']}"
            f"{'/' + r['conclusion'] if r.get('conclusion') else ''} {r['html_url']}"
            for r in data.get("workflow_runs", [])) or "(žiadne behy)"
    raise ToolError(f"Nepovolená github_read akcia: {action}")


def tool_github_write(args):
    if not args.get("confirm"):
        raise ToolError("Zápis na GitHub vyžaduje confirm=true po potvrdení používateľom.")
    action = args["action"]
    repo = _repo(args)
    if action == "create_issue":
        data = _github_request("POST", f"/repos/{repo}/issues",
                               {"title": args["title"], "body": args.get("body", "")})
        return f"Issue #{data['number']} vytvorené: {data['html_url']}"
    if action == "comment_issue":
        data = _github_request(
            "POST", f"/repos/{repo}/issues/{int(args['number'])}/comments",
            {"body": args["body"]})
        return f"Komentár pridaný: {data['html_url']}"
    if action == "create_pr":
        data = _github_request("POST", f"/repos/{repo}/pulls", {
            "title": args["title"], "body": args.get("body", ""),
            "head": args["head"], "base": args.get("base", "main")})
        return f"PR #{data['number']} vytvorené: {data['html_url']}"
    raise ToolError(f"Nepovolená github_write akcia: {action}")


# ---------------------------------------------------------------- obrázky

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".gif": "image/gif", ".webp": "image/webp"}


def tool_image_read(args):
    """Vráti obrázok ako MCP image content pre model, ktorý vidí."""
    p = resolve_path(args["path"])
    check_not_secret(p)
    mime = IMAGE_TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0]
    if not mime or not mime.startswith("image/"):
        raise ToolError(f"Nie je podporovaný obrázok: {p.name}")
    if not p.is_file():
        raise ToolError(f"Súbor neexistuje: {p}")
    data = p.read_bytes()
    if len(data) > 5_000_000:
        raise ToolError("Obrázok je väčší než 5 MB, najprv ho zmenši.")
    return {"content": [
        {"type": "text", "text": f"{p.name} ({len(data)} B, {mime})"},
        {"type": "image", "data": base64.b64encode(data).decode(),
         "mimeType": mime},
    ]}


TOOLS = [
    {
        "name": "fs_list",
        "description": "Vypíše obsah priečinka vnútri workspace.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Cesta relatívna k workspace, predvolene '.'"}}},
        "handler": tool_fs_list,
    },
    {
        "name": "fs_read",
        "description": "Prečíta textový súbor. Voliteľne len časť od start_line, line_count riadkov.",
        "inputSchema": {"type": "object", "required": ["path"], "properties": {
            "path": {"type": "string"},
            "start_line": {"type": "integer"},
            "line_count": {"type": "integer"}}},
        "handler": tool_fs_read,
    },
    {
        "name": "fs_write",
        "description": "Zapíše celý obsah súboru (prepíše existujúci).",
        "inputSchema": {"type": "object", "required": ["path", "content"], "properties": {
            "path": {"type": "string"}, "content": {"type": "string"}}},
        "handler": tool_fs_write,
    },
    {
        "name": "fs_edit",
        "description": "Nahradí presný text v súbore. old_text musí byť jedinečný, inak treba replace_all.",
        "inputSchema": {"type": "object", "required": ["path", "old_text", "new_text"], "properties": {
            "path": {"type": "string"}, "old_text": {"type": "string"},
            "new_text": {"type": "string"}, "replace_all": {"type": "boolean"}}},
        "handler": tool_fs_edit,
    },
    {
        "name": "fs_search",
        "description": "Hľadá regulárny výraz v súboroch (grep). glob obmedzí názvy súborov, napr. '*.py'.",
        "inputSchema": {"type": "object", "required": ["pattern"], "properties": {
            "pattern": {"type": "string"}, "path": {"type": "string"},
            "glob": {"type": "string"}}},
        "handler": tool_fs_search,
    },
    {
        "name": "shell_run",
        "description": "Spustí príkaz v termináli vnútri workspace a vráti výstup aj exit code. "
                       "Na testy a buildy. Nebezpečné príkazy vyžadujú confirm=true.",
        "inputSchema": {"type": "object", "required": ["command"], "properties": {
            "command": {"type": "string"}, "cwd": {"type": "string"},
            "timeout_seconds": {"type": "integer"}, "confirm": {"type": "boolean"}}},
        "handler": tool_shell_run,
    },
    {
        "name": "git",
        "description": "Len na čítanie: status, diff, diff_staged, log, branch. "
                       "Zápisové git operácie idú cez shell_run s potvrdením.",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": ["status", "diff", "diff_staged", "log", "branch"]},
            "path": {"type": "string"}}},
        "handler": tool_git,
    },
    {
        "name": "system_info",
        "description": "Základné info o serveri a workspace.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_system_info,
    },
    {
        "name": "github_read",
        "description": "GitHub len na čítanie: repos, files, read, commits, issues, prs, actions.",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": ["repos", "files", "read", "commits", "issues", "prs", "actions"]},
            "repo": {"type": "string", "description": "vlastník/názov"},
            "path": {"type": "string"}}},
        "handler": tool_github_read,
    },
    {
        "name": "github_write",
        "description": "Zápis na GitHub: create_issue, comment_issue, create_pr. Vyžaduje confirm=true.",
        "inputSchema": {"type": "object", "required": ["action", "repo"], "properties": {
            "action": {"type": "string", "enum": ["create_issue", "comment_issue", "create_pr"]},
            "repo": {"type": "string"}, "title": {"type": "string"},
            "body": {"type": "string"}, "number": {"type": "integer"},
            "head": {"type": "string"}, "base": {"type": "string"},
            "confirm": {"type": "boolean"}}},
        "handler": tool_github_write,
    },
    {
        "name": "image_read",
        "description": "Načíta obrázok (png/jpg/gif/webp do 5 MB) pre model, ktorý vidí obrázky.",
        "inputSchema": {"type": "object", "required": ["path"], "properties": {
            "path": {"type": "string"}}},
        "handler": tool_image_read,
    },
]
TOOL_MAP = {t["name"]: t for t in TOOLS}


# ---------------------------------------------------------------- protokol

def handle_message(msg):
    """Spracuje jednu JSON-RPC správu. Vráti odpoveď alebo None (notifikácia)."""
    method = msg.get("method", "")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    def result(value):
        return {"jsonrpc": "2.0", "id": msg_id, "result": value}

    def error(code, message):
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message}}

    if method == "initialize":
        return result({
            "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method.startswith("notifications/"):
        return None
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": [
            {k: t[k] for k in ("name", "description", "inputSchema")} for t in TOOLS
        ]})
    if method == "tools/call":
        name = params.get("name", "")
        tool = TOOL_MAP.get(name)
        if tool is None:
            return error(-32602, f"Neznámy nástroj: {name}")
        try:
            output = tool["handler"](params.get("arguments") or {})
            if isinstance(output, dict) and "content" in output:
                return result({"content": output["content"], "isError": False})
            return result({"content": [{"type": "text", "text": output}], "isError": False})
        except ToolError as e:
            return result({"content": [{"type": "text", "text": str(e)}], "isError": True})
        except Exception as e:  # chyba nástroja nesmie zhodiť server
            return result({"content": [{"type": "text", "text": f"Chyba nástroja: {e}"}],
                           "isError": True})
    if msg_id is None:
        return None
    return error(-32601, f"Neznáma metóda: {method}")


def serve_stdio():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle_message(msg)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def serve_http(port: int):
    token = os.environ.get("MCP_TOKEN", "")
    if not token:
        sys.exit("HTTP režim vyžaduje premennú MCP_TOKEN (len lokálne, nie v repozitári).")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            if self.headers.get("Authorization", "") != f"Bearer {token}":
                self.send_response(401)
                self.end_headers()
                self.wfile.write(b'{"error":"unauthorized"}')
                return
            length = int(self.headers.get("Content-Length", 0))
            try:
                msg = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                self.send_response(400)
                self.end_headers()
                return
            response = handle_message(msg)
            body = json.dumps(response or {}, ensure_ascii=False).encode("utf-8")
            self.send_response(200 if response else 202)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    # Len localhost: zvonku telefónu sa na server nedostane nikto.
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"{SERVER_NAME} HTTP na http://127.0.0.1:{port}/mcp, workspace {WORKSPACE}",
          file=sys.stderr)
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Brumik MCP server")
    parser.add_argument("--http", action="store_true", help="HTTP režim namiesto stdio")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    if args.http:
        serve_http(args.port)
    else:
        serve_stdio()
