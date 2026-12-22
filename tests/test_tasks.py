"""Testy Google Tasks (core.tasks, nástroje, /ulohy, potvrdenie)."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import bot
from core import pending, tasks, tools


def _response(status=200, payload=None):
    fake = Mock()
    fake.status_code = status
    fake.ok = 200 <= status < 300
    fake.json.return_value = payload or {}
    return fake


class ValidateTaskTests(unittest.TestCase):
    def test_title_required(self):
        with self.assertRaises(ValueError):
            tasks.validate_task("  ")

    def test_bad_due_rejected(self):
        with self.assertRaises(ValueError):
            tasks.validate_task("X", "", "32.13.2026")

    def test_ok_trims(self):
        self.assertEqual(
            tasks.validate_task("  Nakúpiť ", " mlieko ", "2026-12-24"),
            ("Nakúpiť", "mlieko", "2026-12-24"),
        )


class TasksApiTests(unittest.TestCase):
    def test_list_all_tasks_groups_by_list(self):
        responses = [
            _response(payload={"items": [
                {"id": "l1", "title": "Moje úlohy"},
                {"id": "l2", "title": "Prázdny"},
            ]}),
            _response(payload={"items": [
                {"id": "t1", "title": "Zavolať", "due": "2026-12-24T00:00:00.000Z",
                 "status": "needsAction"},
            ]}),
            _response(payload={"items": []}),
        ]
        with patch.object(tasks, "_token_store", return_value=("tok", None)), \
                patch.object(tasks.requests, "request",
                             side_effect=responses) as request:
            groups = tasks.list_all_tasks()
        self.assertEqual(groups[0]["list_title"], "Moje úlohy")
        self.assertEqual(groups[0]["tasks"][0]["title"], "Zavolať")
        self.assertEqual(groups[0]["tasks"][0]["due"], "2026-12-24")
        self.assertEqual(groups[1]["tasks"], [])
        # Token ide len v hlavičke, nikdy v URL.
        for call in request.call_args_list:
            self.assertEqual(
                call.kwargs["headers"]["Authorization"], "Bearer tok"
            )
            self.assertNotIn("tok", call.args[1])

    def test_create_task_posts_body(self):
        fake = _response(payload={
            "id": "t9", "title": "Nakúpiť", "notes": "mlieko",
            "due": "2026-12-24T00:00:00.000Z", "status": "needsAction",
        })
        with patch.object(tasks, "_token_store", return_value=("tok", None)), \
                patch.object(tasks.requests, "request",
                             return_value=fake) as request:
            task = tasks.create_task("Nakúpiť", "mlieko", "2026-12-24")
        self.assertEqual(task["title"], "Nakúpiť")
        body = request.call_args.kwargs["json"]
        self.assertEqual(body["due"], "2026-12-24T00:00:00.000Z")
        self.assertIn("/lists/@default/tasks", request.call_args.args[1])

    def test_no_token_not_connected(self):
        with patch.object(tasks, "_token_store", return_value=("", None)):
            with self.assertRaises(tasks.TasksNotConnectedError):
                tasks.list_tasklists()

    def test_403_explains_api_and_reauth(self):
        with patch.object(tasks, "_token_store", return_value=("tok", None)), \
                patch.object(tasks.requests, "request",
                             return_value=_response(status=403)):
            with self.assertRaises(tasks.TasksNotConnectedError) as ctx:
                tasks.list_tasklists()
        self.assertIn("Google Tasks API", str(ctx.exception))
        self.assertIn("calendar_auth.py", str(ctx.exception))

    def test_format_text_empty_and_grouped(self):
        self.assertIn("žiadne", tasks.format_tasks_text(
            [{"list_id": "l", "list_title": "X", "tasks": []}]
        ))
        text = tasks.format_tasks_text([{
            "list_id": "l", "list_title": "Moje úlohy",
            "tasks": [{"title": "Zavolať", "due": "2026-12-24",
                       "notes": "", "completed": False}],
        }])
        self.assertIn("Moje úlohy", text)
        self.assertIn("Zavolať", text)
        self.assertIn("2026-12-24", text)


class TasksToolTests(unittest.TestCase):
    def test_tasks_create_requires_confirmation(self):
        self.assertIn("tasks_create", tools.REQUIRES_CONFIRMATION)
        self.assertNotIn("tasks_list", tools.REQUIRES_CONFIRMATION)

    def test_describe_shows_exact_wording(self):
        text = pending.describe_action("tasks_create", {
            "title": "Nakúpiť", "notes": "mlieko", "due": "2026-12-24",
        })
        self.assertIn("Nakúpiť", text)
        self.assertIn("mlieko", text)
        self.assertIn("2026-12-24", text)

    def test_run_tool_tasks_list(self):
        with patch.object(tools.tasks_client, "list_all_tasks",
                          return_value=[]):
            result = tools.run_tool("tasks_list", {})
        self.assertIn("žiadne", result)

    def test_run_tool_tasks_create_validates(self):
        with self.assertRaises(ValueError):
            tools.run_tool("tasks_create", {"title": ""})


def _fake_update(user_id=123):
    message = SimpleNamespace(
        reply_text=AsyncMock(),
        chat=SimpleNamespace(send_action=AsyncMock()),
    )
    return SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id), message=message
    )


class TasksCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        owner_patch = patch.object(bot, "OWNER_ID", "123")
        owner_patch.start()
        self.addCleanup(owner_patch.stop)

    async def test_no_args_lists_tasks(self):
        update = _fake_update()
        with patch.object(bot.tasks_client, "list_all_tasks",
                          return_value=[]) as list_mock:
            await bot.tasks_command(update, SimpleNamespace(args=[]))
        list_mock.assert_called_once()
        reply = update.message.reply_text.await_args_list[0].args[0]
        self.assertIn("žiadne", reply)

    async def test_non_owner_ignored(self):
        update = _fake_update(user_id=999)
        with patch.object(bot.tasks_client, "list_all_tasks") as list_mock:
            await bot.tasks_command(update, SimpleNamespace(args=[]))
        list_mock.assert_not_called()
        update.message.reply_text.assert_not_awaited()

    async def test_vytvor_creates(self):
        update = _fake_update()
        with patch.object(
            bot.tasks_client, "create_task",
            return_value={"title": "Nakúpiť", "due": "2026-12-24"},
        ) as create_mock:
            await bot.tasks_command(update, SimpleNamespace(
                args=["vytvor", "Nakúpiť", "|", "mlieko", "|", "2026-12-24"]
            ))
        create_mock.assert_called_once_with(
            "Nakúpiť", "mlieko", "2026-12-24"
        )
        reply = update.message.reply_text.await_args_list[0].args[0]
        self.assertIn("Úloha vytvorená", reply)


if __name__ == "__main__":
    unittest.main()
