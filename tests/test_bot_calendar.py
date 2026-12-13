"""Testy Telegram príkazu /kalendar (bot.calendar_command).

Regresia 2026-12-13: /kalendar bez argumentov vracal help namiesto
dnešných udalostí, hoci help text sám hovorí „/kalendar – dnešné
udalosti". Help patrí len pre /kalendar help a /kalendar pomoc.
"""

import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import bot
from core.calendar import CalendarError


def _fake_update(user_id=123):
    message = SimpleNamespace(
        reply_text=AsyncMock(),
        chat=SimpleNamespace(send_action=AsyncMock()),
    )
    return SimpleNamespace(
        effective_user=SimpleNamespace(id=user_id),
        message=message,
    )


def _replies(update):
    return [call.args[0] for call in update.message.reply_text.await_args_list]


class CalendarCommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        owner_patch = patch.object(bot, "OWNER_ID", "123")
        owner_patch.start()
        self.addCleanup(owner_patch.stop)

    async def test_no_args_shows_todays_events_not_help(self):
        update = _fake_update()
        events = [{"title": "Test", "all_day": True,
                   "start": "2026-12-13", "end": "2026-12-14"}]
        with patch.object(
            bot.calendar_client, "list_events_for_day", return_value=events
        ) as list_mock:
            await bot.calendar_command(update, SimpleNamespace(args=[]))

        list_mock.assert_called_once()
        (day,), _kwargs = list_mock.call_args
        self.assertIsInstance(day, date)
        # Dnešný dátum podľa Europe/Bratislava (toleruj prechod polnoci).
        today = datetime.now(bot.calendar_client.TZ).date()
        self.assertIn(day, {today, date.fromordinal(today.toordinal() - 1)})
        replies = _replies(update)
        self.assertEqual(len(replies), 1)
        self.assertIn("Test", replies[0])
        self.assertNotIn("Brumais AI – Kalendár (Google)", replies[0])

    async def test_help_and_pomoc_still_show_help(self):
        for word in ("help", "pomoc"):
            with self.subTest(word=word):
                update = _fake_update()
                with patch.object(
                    bot.calendar_client, "list_events_for_day"
                ) as list_mock:
                    await bot.calendar_command(
                        update, SimpleNamespace(args=[word])
                    )
                list_mock.assert_not_called()
                replies = _replies(update)
                self.assertEqual(len(replies), 1)
                self.assertIn("/kalendar – dnešné udalosti", replies[0])

    async def test_no_args_calendar_error_is_slovak_error_not_help(self):
        update = _fake_update()
        with patch.object(
            bot.calendar_client,
            "list_events_for_day",
            side_effect=CalendarError("Kalendár nie je pripojený."),
        ):
            await bot.calendar_command(update, SimpleNamespace(args=[]))

        replies = _replies(update)
        self.assertEqual(len(replies), 1)
        self.assertIn("Kalendár sa nepodarilo načítať", replies[0])
        self.assertNotIn("Brumais AI – Kalendár (Google)", replies[0])

    async def test_date_arg_still_lists_that_day(self):
        update = _fake_update()
        with patch.object(
            bot.calendar_client, "list_events_for_day", return_value=[]
        ) as list_mock:
            await bot.calendar_command(
                update, SimpleNamespace(args=["2026-12-15"])
            )

        list_mock.assert_called_once_with(date(2026, 12, 15))
        replies = _replies(update)
        self.assertEqual(len(replies), 1)
        self.assertIn("2026-12-15", replies[0])


if __name__ == "__main__":
    unittest.main()
