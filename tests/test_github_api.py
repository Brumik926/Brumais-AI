import unittest
from unittest.mock import patch

from core import github_api


class GitHubApiTests(unittest.TestCase):
    def test_repository_validation(self):
        self.assertEqual(
            github_api._repository("octocat/hello-world"),
            ("octocat", "hello-world"),
        )
        with self.assertRaises(ValueError):
            github_api._repository("../private")

    def test_branch_validation(self):
        self.assertEqual(github_api._branch("main"), "main")
        with self.assertRaises(ValueError):
            github_api._branch("../main")
        with self.assertRaises(ValueError):
            github_api._branch("-main")

    def test_file_path_validation(self):
        with patch.object(
            github_api, "_request", return_value=[
                {"name": "bot.py", "path": "bot.py", "type": "file", "size": 10}
            ]
        ) as request:
            result = github_api.list_repository_files(
                "octocat/hello-world", "", "main"
            )
        self.assertEqual(result[0]["name"], "bot.py")
        request.assert_called_once()
        with self.assertRaises(ValueError):
            github_api.list_repository_files(
                "octocat/hello-world", "../secrets", "main"
            )

    def test_commit_limit_is_bounded(self):
        with patch.object(github_api, "_request", return_value=[]) as request:
            github_api.get_recent_commits("octocat/hello-world", "main", 500)
        self.assertEqual(request.call_args.kwargs["params"]["per_page"], 20)

    def test_auth_header_is_optional(self):
        with patch.object(github_api, "GITHUB_TOKEN", ""), \
             patch.dict("os.environ", {"GITHUB_TOKEN": ""}):
            self.assertNotIn("Authorization", github_api._headers())


    def test_analysis_paths_include_python_tests(self):
        available = {
            "bot.py",
            "core/config.py",
            "tests/test_github_api.py",
            "tests/test_memory.py",
            "tests/fixtures/sample.txt",
            "tests/.env",
        }
        selected = github_api._select_analysis_paths(available)

        self.assertIn("tests/test_github_api.py", selected)
        self.assertIn("tests/test_memory.py", selected)
        self.assertIn("core/config.py", selected)
        self.assertNotIn("tests/fixtures/sample.txt", selected)
        self.assertNotIn("tests/.env", selected)

    def test_sensitive_content_is_redacted(self):
        sample = (
            'GITHUB_TOKEN = "github_pat_ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"\n'
            'Authorization: Bearer ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890\n'
            'print("normal source code")'
        )

        result = github_api._redact_sensitive_content(sample)

        self.assertNotIn("github_pat_", result)
        self.assertNotIn("ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890", result)
        self.assertIn("[REDACTED]", result)
        self.assertIn("normal source code", result)


if __name__ == "__main__":
    unittest.main()
