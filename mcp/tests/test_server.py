import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["MCP_WORKSPACE"] = tempfile.mkdtemp(prefix="brumik-mcp-test-")

import server  # noqa: E402


def call(name, arguments=None):
    resp = server.handle_message({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": arguments or {}},
    })
    return resp["result"]["isError"], resp["result"]["content"][0]["text"]


class ProtocolTest(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        resp = server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(resp["result"]["serverInfo"]["name"], "brumik-mcp")
        resp = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in resp["result"]["tools"]]
        for expected in ("fs_list", "fs_read", "fs_write", "fs_edit",
                         "fs_search", "shell_run", "git", "system_info"):
            self.assertIn(expected, names)

    def test_unknown_tool_and_method(self):
        resp = server.handle_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "neexistuje", "arguments": {}},
        })
        self.assertEqual(resp["error"]["code"], -32602)
        resp = server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "foo/bar"})
        self.assertEqual(resp["error"]["code"], -32601)


class FilesTest(unittest.TestCase):
    def test_write_read_edit_search(self):
        err, _ = call("fs_write", {"path": "projekt/main.py",
                                   "content": "print('ahoj')\nprint('svet')\n"})
        self.assertFalse(err)
        err, text = call("fs_read", {"path": "projekt/main.py"})
        self.assertFalse(err)
        self.assertIn("ahoj", text)
        err, _ = call("fs_edit", {"path": "projekt/main.py",
                                  "old_text": "ahoj", "new_text": "čau"})
        self.assertFalse(err)
        err, text = call("fs_search", {"pattern": "čau", "glob": "*.py"})
        self.assertFalse(err)
        self.assertIn("main.py:1", text)
        err, text = call("fs_list", {"path": "projekt"})
        self.assertIn("main.py", text)

    def test_edit_requires_unique(self):
        call("fs_write", {"path": "dup.txt", "content": "x x x"})
        err, text = call("fs_edit", {"path": "dup.txt", "old_text": "x", "new_text": "y"})
        self.assertTrue(err)
        self.assertIn("3×", text)

    def test_secret_files_blocked(self):
        Path(server.WORKSPACE, ".env").write_text("TOKEN=tajny")
        err, text = call("fs_read", {"path": ".env"})
        self.assertTrue(err)
        self.assertNotIn("tajny", text)
        err, _ = call("fs_write", {"path": "config/.env", "content": "X=1"})
        self.assertTrue(err)

    def test_path_escape_blocked(self):
        err, _ = call("fs_read", {"path": "../etc/passwd"})
        self.assertTrue(err)
        err, _ = call("fs_write", {"path": "/tmp/evil.txt", "content": "x"})
        self.assertTrue(err)


class ShellTest(unittest.TestCase):
    def test_shell_run_and_tests(self):
        err, text = call("shell_run", {"command": "python3 -c \"print(2+3)\""})
        self.assertFalse(err)
        self.assertIn("exit code: 0", text)
        self.assertIn("5", text)

    def test_risky_shell_needs_confirm(self):
        err, text = call("shell_run", {"command": "rm -rf projekt"})
        self.assertTrue(err)
        self.assertIn("confirm=true", text)
        # priečinok stále existuje
        self.assertTrue(Path(server.WORKSPACE, "projekt").exists())

    def test_shell_failure_reported(self):
        err, text = call("shell_run", {"command": "exit 3"})
        self.assertFalse(err)
        self.assertIn("exit code: 3", text)


if __name__ == "__main__":
    unittest.main()


class GitHubImageTest(unittest.TestCase):
    def test_github_write_needs_confirm(self):
        is_error, _ = call("github_write", {"action": "create_issue",
                                            "repo": "a/b", "title": "x"})
        self.assertTrue(is_error)

    def test_github_read_mocked(self):
        import server as srv
        original = srv._github_request
        srv._github_request = lambda m, p, b=None: [
            {"full_name": "Brumik926/Brumais-AI", "private": True}]
        try:
            _, text = call("github_read", {"action": "repos"})
            self.assertIn("Brumais-AI", text)
        finally:
            srv._github_request = original

    def test_image_read(self):
        import base64 as b64
        png = b64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")
        Path(server.WORKSPACE, "x.png").write_bytes(png)
        resp = server.handle_message({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "image_read", "arguments": {"path": "x.png"}}})
        kinds = [c["type"] for c in resp["result"]["content"]]
        self.assertEqual(kinds, ["text", "image"])
