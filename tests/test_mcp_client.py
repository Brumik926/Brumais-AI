import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.mcp_client import MCPClient, MCPError


class MCPClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        Path(self.tmp, "poznamka.txt").write_text("ahoj Brumais", encoding="utf-8")
        self.client = MCPClient(workspace=self.tmp)

    def test_read_only_tools(self):
        self.assertIn("poznamka.txt", self.client.call_tool("fs_list", {}))
        self.assertIn("ahoj Brumais",
                      self.client.call_tool("fs_read", {"path": "poznamka.txt"}))
        self.assertIn("poznamka.txt",
                      self.client.call_tool("fs_search", {"pattern": "Brumais"}))

    def test_write_tools_blocked(self):
        with self.assertRaises(MCPError):
            self.client.call_tool("shell_run", {"command": "echo x"})
        with self.assertRaises(MCPError):
            self.client.call_tool("fs_write", {"path": "x.txt", "content": "x"})


if __name__ == "__main__":
    unittest.main()
