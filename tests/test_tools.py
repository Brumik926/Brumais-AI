import unittest
from unittest.mock import patch

from core import tools


class ToolsTests(unittest.TestCase):
    def test_list_tools_names(self):
        names = {tool["name"] for tool in tools.list_tools()}
        self.assertEqual(
            names,
            {
                "github_status", "github_files", "github_log", "github_analyze",
                "calendar_today", "calendar_list", "calendar_create",
                "tasks_list", "tasks_create",
                "fs_list", "fs_read", "fs_search", "git",
                "fs_write", "fs_edit", "shell_run",
                "github_read", "github_write",
                "vscreen_status", "vscreen_apps", "vscreen_open_settings",
            },
        )
        # Zápisové nástroje vyžadujú potvrdenie používateľa.
        confirmed = {
            tool["name"] for tool in tools.list_tools()
            if tool.get("requires_confirmation")
        }
        self.assertEqual(confirmed, {
            "calendar_create", "tasks_create",
            "fs_write", "fs_edit", "shell_run", "github_write",
        })
        for tool in tools.list_tools():
            self.assertIn("description", tool)
            self.assertIn("parameters", tool)

    def test_run_tool_unknown_name_raises(self):
        with self.assertRaises(ValueError):
            tools.run_tool("github_delete", {})

    def test_run_tool_arguments_must_be_dict(self):
        with self.assertRaises(ValueError):
            tools.run_tool("github_status", "nie dict")

    def test_run_tool_files_path_must_be_text(self):
        with self.assertRaises(ValueError):
            tools.run_tool("github_files", {"path": 123})

    def test_run_tool_log_limit_must_be_int(self):
        with self.assertRaises(ValueError):
            tools.run_tool("github_log", {"limit": "sedem"})

    def test_run_tool_status_formats_result(self):
        with patch.object(
            tools,
            "get_repository_status",
            return_value={
                "full_name": "Brumik926/Brumais-AI",
                "visibility": "private",
                "branch": "main",
                "commit_sha": "abcdef1234567890",
                "commit_message": "Test commit",
                "html_url": "https://github.com/Brumik926/Brumais-AI",
            },
        ):
            result = tools.run_tool("github_status", {})
        self.assertIn("Brumik926/Brumais-AI", result)
        self.assertIn("abcdef1", result)
        self.assertIn("Test commit", result)

    def test_run_tool_files_formats_entries(self):
        with patch.object(
            tools,
            "list_repository_files",
            return_value=[
                {"name": "bot.py", "path": "bot.py", "type": "file", "size": 10},
                {"name": "core", "path": "core", "type": "dir", "size": 0},
            ],
        ):
            result = tools.run_tool("github_files", {"path": ""})
        self.assertIn("bot.py", result)
        self.assertIn("core", result)

    def test_run_tool_log_limits_and_formats(self):
        with patch.object(
            tools,
            "get_recent_commits",
            return_value=[
                {"sha": "abc1234", "message": "Prvý", "date": "2026-12-10"},
            ],
        ) as commits:
            result = tools.run_tool("github_log", {"limit": 500})
        # Limit sa oreže na 20 už vo vnútri github_api, tu stačí formát.
        self.assertIn("Prvý", result)
        commits.assert_called_once()

    def test_run_tool_github_error_returns_text_not_exception(self):
        from core.github_api import GitHubAPIError

        with patch.object(
            tools, "get_repository_status", side_effect=GitHubAPIError("zlyhalo")
        ):
            result = tools.run_tool("github_status", {})
        self.assertIn("Chyba nástroja", result)

    def test_run_tool_truncates_long_output(self):
        with patch.object(
            tools, "get_analysis_context", return_value="x" * 10000
        ):
            result = tools.run_tool("github_analyze", {})
        self.assertLessEqual(len(result), tools.MAX_OUTPUT_CHARS + 30)
        self.assertIn("orezaný", result)


if __name__ == "__main__":
    unittest.main()


class CalendarToolsTests(unittest.TestCase):
    def test_calendar_today_formats_events(self):
        with patch.object(
            tools.calendar_client, "today_events",
            return_value=[
                {
                    "id": "1", "title": "Porada",
                    "start": "2026-12-15T10:00:00+01:00",
                    "end": "2026-12-15T11:00:00+01:00",
                    "all_day": False, "description": "", "html_link": "",
                }
            ],
        ), patch.object(
            tools.calendar_client, "format_events_text",
            return_value="• 10:00–11:00 Porada",
        ):
            result = tools.run_tool("calendar_today", {})
        self.assertIn("Porada", result)

    def test_calendar_create_validates_end_after_start(self):
        with self.assertRaises(ValueError):
            tools.run_tool("calendar_create", {
                "title": "X", "start": "2026-12-15 11:00",
                "end": "2026-12-15 10:00",
            })

    def test_calendar_error_returns_text_not_exception(self):
        from core.calendar import CalendarError

        with patch.object(
            tools.calendar_client, "today_events",
            side_effect=CalendarError("Kalendár nie je pripojený."),
        ):
            result = tools.run_tool("calendar_today", {})
        self.assertIn("Chyba nástroja", result)
        self.assertIn("Kalendár nie je pripojený", result)
