"""MCP klient pre Brumik MCP server (priečinok ``mcp/``).

Spustí server ako podproces cez stdio a volá jeho nástroje.
Fáza 2 sprístupňuje agentovi len nástroje NA ČÍTANIE
(fs_list, fs_read, fs_search, git, system_info). Zápisové
nástroje (fs_write, fs_edit, shell_run) prídu až s všeobecným
potvrdzovaním akcií používateľom, aby agent nemohol nič
meniť ani spúšťať bez výslovného „áno“.
"""

import json
import logging
import os
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_PATH = REPO_ROOT / "mcp" / "server.py"

READ_ONLY_TOOLS = {"fs_list", "fs_read", "fs_search", "git", "system_info", "github_read"}
CONFIRM_TOOLS = {"fs_write", "fs_edit", "shell_run", "github_write"}


class MCPError(Exception):
    pass


class MCPClient:
    """Jeden bežiaci MCP server ako podproces, volania sú serializované."""

    def __init__(self, workspace=None):
        self.workspace = workspace or os.environ.get(
            "BRUMAIS_MCP_WORKSPACE", str(Path.home())
        )
        self._proc = None
        self._lock = threading.Lock()
        self._next_id = 0

    def _start(self):
        if self._proc is not None and self._proc.poll() is None:
            return
        if not SERVER_PATH.is_file():
            raise MCPError(f"MCP server sa nenašiel: {SERVER_PATH}")
        env = dict(os.environ, MCP_WORKSPACE=self.workspace)
        self._proc = subprocess.Popen(
            ["python3", str(SERVER_PATH)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, env=env,
        )
        self._request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "brumais", "version": "0.1.0"},
        })
        self._notify("notifications/initialized")

    def _send(self, payload):
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def _notify(self, method):
        self._send({"jsonrpc": "2.0", "method": method})

    def _request(self, method, params=None):
        self._next_id += 1
        request_id = self._next_id
        self._send({"jsonrpc": "2.0", "id": request_id,
                    "method": method, "params": params or {}})
        while True:
            line = self._proc.stdout.readline()
            if not line:
                raise MCPError("MCP server sa ukončil bez odpovede.")
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") != request_id:
                continue
            if "error" in msg:
                raise MCPError(msg["error"].get("message", "Chyba MCP servera."))
            return msg.get("result") or {}

    def call_tool(self, name, arguments=None, confirmed=False):
        if name in CONFIRM_TOOLS and not confirmed:
            raise MCPError(
                f"Nástroj {name} vyžaduje potvrdenie používateľa."
            )
        if name not in READ_ONLY_TOOLS | CONFIRM_TOOLS:
            raise MCPError(f"Nástroj {name} nie je sprístupnený.")
        if confirmed and name == "github_write":
            arguments = dict(arguments or {}, confirm=True)
        with self._lock:
            try:
                self._start()
                result = self._request("tools/call", {
                    "name": name, "arguments": arguments or {},
                })
            except (MCPError, OSError) as error:
                # Server mohol spadnúť: jeden reštart a druhý pokus.
                logger.warning("MCP volanie zlyhalo (%s), reštartujem server.", error)
                self._proc = None
                self._start()
                result = self._request("tools/call", {
                    "name": name, "arguments": arguments or {},
                })
        texts = [c.get("text", "") for c in result.get("content", [])
                 if c.get("type") == "text"]
        return "\n".join(texts)


_client = None


def call_mcp_tool(name, arguments=None, confirmed=False):
    """Zavolá nástroj na zdieľanom MCP klientovi a vráti text výsledku."""
    global _client
    if _client is None:
        _client = MCPClient()
    return _client.call_tool(name, arguments, confirmed=confirmed)
