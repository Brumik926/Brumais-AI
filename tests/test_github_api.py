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
        with patch.object(github_api, "GITHUB_TOKEN", ""):
            self.assertNotIn("Authorization", github_api._headers())


if __name__ == "__main__":
    unittest.main()
