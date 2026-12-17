import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import pending
from core.mcp_client import MCPClient, MCPError


class PendingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        pending.MEMORY_DB = str(Path(self.tmp) / "test.db")

    def test_save_get_clear(self):
        pending.save_pending_action(1, "shell_run", {"command": "ls"})
        action = pending.get_pending_action(1)
        self.assertEqual(action["name"], "shell_run")
        self.assertEqual(action["arguments"]["command"], "ls")
        pending.clear_pending_action(1)
        self.assertIsNone(pending.get_pending_action(1))

    def test_describe(self):
        text = pending.describe_action("shell_run", {"command": "ls -la"})
        self.assertIn("ls -la", text)


class WriteConfirmTest(unittest.TestCase):
    def test_write_needs_confirmation(self):
        tmp = tempfile.mkdtemp()
        client = MCPClient(workspace=tmp)
        with self.assertRaises(MCPError):
            client.call_tool("fs_write", {"path": "a.txt", "content": "x"})
        client.call_tool("fs_write", {"path": "a.txt", "content": "x"},
                         confirmed=True)
        self.assertEqual(Path(tmp, "a.txt").read_text(), "x")


if __name__ == "__main__":
    unittest.main()
