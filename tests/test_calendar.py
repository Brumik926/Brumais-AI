import json
import pathlib
import tempfile
import unittest
from datetime import date, datetime
from unittest.mock import Mock, patch

from core import calendar as cal


class _FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.ok = 200 <= status_code < 300

    def json(self):
        return self._payload


def _event_item(summary="Test", start="2026-12-15T10:00:00+01:00",
                end="2026-12-15T11:00:00+01:00"):
    return {
        "id": "abc123",
        "summary": summary,
        "start": {"dateTime": start},
        "end": {"dateTime": end},
        "description": "",
        "htmlLink": "https://calendar.google.com/event?x=1",
    }


class CalendarParsingTests(unittest.TestCase):
    def test_parse_day_ok_and_invalid(self):
        self.assertEqual(cal.parse_day("2026-12-15"), date(2026, 12, 15))
        with self.assertRaises(ValueError):
            cal.parse_day("15.12.2026")
        with self.assertRaises(ValueError):
            cal.parse_day("2026-13-01")

    def test_parse_datetime_naive_is_bratislava(self):
        parsed = cal.parse_datetime("2026-12-15 10:30")
        self.assertEqual(parsed.hour, 10)
        self.assertEqual(parsed.minute, 30)
        self.assertEqual(str(parsed.tzinfo), "Europe/Bratislava")

    def test_parse_datetime_invalid(self):
        with self.assertRaises(ValueError):
            cal.parse_datetime("zajtra o desiatej")

    def test_validate_event_end_must_follow_start(self):
        with self.assertRaises(ValueError):
            cal.validate_event("X", "2026-12-15 11:00", "2026-12-15 10:00")
        with self.assertRaises(ValueError):
            cal.validate_event("", "2026-12-15 10:00", "2026-12-15 11:00")
        title, start, end = cal.validate_event(
            "  Porada ", "2026-12-15 10:00", "2026-12-15 11:00"
        )
        self.assertEqual(title, "Porada")
        self.assertLess(start, end)


class CalendarApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_token_path = cal.TOKEN_PATH
        cal.TOKEN_PATH = pathlib.Path(self._tmp.name) / "calendar_token.json"
        self._orig_env = cal.os.environ.get("GOOGLE_CALENDAR_ACCESS_TOKEN")
        cal.os.environ["GOOGLE_CALENDAR_ACCESS_TOKEN"] = "test-access-token"
        self._orig_calendar_id = cal.os.environ.get("GOOGLE_CALENDAR_ID")
        cal.os.environ.pop("GOOGLE_CALENDAR_ID", None)

    def tearDown(self):
        cal.TOKEN_PATH = self._orig_token_path
        if self._orig_env is None:
            cal.os.environ.pop("GOOGLE_CALENDAR_ACCESS_TOKEN", None)
        else:
            cal.os.environ["GOOGLE_CALENDAR_ACCESS_TOKEN"] = self._orig_env
        if self._orig_calendar_id is None:
            cal.os.environ.pop("GOOGLE_CALENDAR_ID", None)
        else:
            cal.os.environ["GOOGLE_CALENDAR_ID"] = self._orig_calendar_id
        self._tmp.cleanup()

    def test_list_events_calls_api_with_time_range(self):
        with patch.object(cal.requests, "request") as request:
            request.return_value = _FakeResponse(200, {"items": [_event_item()]})
            events = cal.list_events_for_day("2026-12-15")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["title"], "Test")
        self.assertEqual(events[0]["start"], "2026-12-15T10:00:00+01:00")
        self.assertFalse(events[0]["all_day"])
        url = request.call_args[0][1]
        self.assertIn("/calendars/primary/events", url)
        params = request.call_args[1]["params"]
        self.assertTrue(params["timeMin"].startswith("2026-12-15T00:00"))
        self.assertTrue(params["timeMax"].startswith("2026-12-16T00:00"))

    def test_format_events_text_all_day_and_empty(self):
        self.assertIn(
            "žiadne udalosti", cal.format_events_text([], "2026-12-15")
        )
        text = cal.format_events_text(
            [cal.format_event({**_event_item(), "start": {"date": "2026-12-15"},
                               "end": {"date": "2026-12-16"}})],
            "2026-12-15",
        )
        self.assertIn("celý deň", text)
        self.assertIn("Test", text)

    def test_all_day_birthday_not_shown_next_day(self):
        # Narodeniny 15. 12.: Google vráti celodennú udalosť
        # 2026-12-15 až 2026-12-16 aj pre dotaz na 16. 12.
        birthday = {
            **_event_item("Numero Uno - narodeniny"),
            "start": {"date": "2026-12-15"},
            "end": {"date": "2026-12-16"},
        }
        with patch.object(cal.requests, "request") as request:
            request.return_value = _FakeResponse(200, {"items": [birthday]})
            events_16 = cal.list_events_for_day("2026-12-16")
            events_15 = cal.list_events_for_day("2026-12-15")
        self.assertEqual(events_16, [])
        self.assertEqual(len(events_15), 1)
        self.assertTrue(events_15[0]["all_day"])
        self.assertEqual(events_15[0]["start"], "2026-12-15")

    def test_utc_datetime_shown_in_bratislava_time(self):
        # 11:30 UTC v zime = 12:30 v Bratislave.
        item = _event_item(
            "Skladná + komunita",
            start="2026-12-16T11:30:00Z",
            end="2026-12-16T14:30:00+00:00",
        )
        event = cal.format_event(item)
        self.assertEqual(event["start"], "2026-12-16T12:30:00+01:00")
        self.assertEqual(event["end"], "2026-12-16T15:30:00+01:00")
        text = cal.format_events_text([event], "2026-12-16")
        self.assertIn("12:30–15:30 Skladná + komunita", text)
        # Aj surový UTC čas priamo v texte sa prepočíta.
        raw = {**event, "start": "2026-12-16T11:30:00Z",
               "end": "2026-12-16T14:30:00Z"}
        self.assertIn(
            "12:30–15:30", cal.format_events_text([raw], "2026-12-16")
        )

    def test_bratislava_offset_datetime_unchanged(self):
        item = _event_item(
            "Skladná + komunita",
            start="2026-12-16T12:30:00+01:00",
            end="2026-12-16T15:30:00+01:00",
        )
        event = cal.format_event(item)
        self.assertEqual(event["start"], "2026-12-16T12:30:00+01:00")
        self.assertEqual(event["end"], "2026-12-16T15:30:00+01:00")
        text = cal.format_events_text([event], "2026-12-16")
        self.assertIn("12:30–15:30 Skladná + komunita", text)

    def test_create_event_posts_body(self):
        with patch.object(cal.requests, "request") as request:
            request.return_value = _FakeResponse(200, _event_item("Porada"))
            event = cal.create_event(
                "Porada", "2026-12-15 10:00", "2026-12-15 11:00", "týždenná"
            )
        self.assertEqual(event["title"], "Porada")
        url = request.call_args[0][1]
        self.assertIn("/calendars/primary/events", url)
        body = request.call_args[1]["json"]
        self.assertEqual(body["summary"], "Porada")
        self.assertEqual(body["description"], "týždenná")
        self.assertEqual(body["start"]["timeZone"], "Europe/Bratislava")

    def test_shared_calendar_id_used_for_read_and_create(self):
        # Zdieľaný kalendár: prihlásený je iný účet než vlastník,
        # GOOGLE_CALENDAR_ID je e-mail vlastníka (URL-zakódovaný).
        cal.os.environ["GOOGLE_CALENDAR_ID"] = "lizaktomas926@gmail.com"
        with patch.object(cal.requests, "request") as request:
            request.return_value = _FakeResponse(200, {"items": [_event_item()]})
            events = cal.list_events_for_day("2026-12-15")
            read_url = request.call_args[0][1]
            request.return_value = _FakeResponse(200, _event_item("Porada"))
            cal.create_event(
                "Porada", "2026-12-15 10:00", "2026-12-15 11:00"
            )
            create_url = request.call_args[0][1]
        self.assertEqual(len(events), 1)
        expected = "/calendars/lizaktomas926%40gmail.com/events"
        self.assertIn(expected, read_url)
        self.assertIn(expected, create_url)

    def test_missing_token_raises_not_connected(self):
        cal.os.environ.pop("GOOGLE_CALENDAR_ACCESS_TOKEN", None)
        with self.assertRaises(cal.CalendarNotConnectedError):
            cal.today_events()

    def test_api_403_raises_calendar_error(self):
        with patch.object(cal.requests, "request") as request:
            request.return_value = _FakeResponse(403, {})
            with self.assertRaises(cal.CalendarError):
                cal.today_events()

    def test_expired_token_refreshes_and_retries(self):
        # Token zo súboru (nie env), s refresh údajmi.
        cal.os.environ.pop("GOOGLE_CALENDAR_ACCESS_TOKEN", None)
        cal.TOKEN_PATH.write_text(json.dumps({
            "access_token": "stary-token",
            "refresh_token": "refresh-123",
            "client_id": "id-123",
            "client_secret": "secret-123",
        }))
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append(url)
            if "oauth2.googleapis.com" in url:
                return _FakeResponse(200, {"access_token": "novy-token"})
            if calls.count("https://www.googleapis.com/calendar/v3/calendars/primary/events") == 1:
                return _FakeResponse(401, {})
            # Udalosť musí byť dnešná, inak ju filtrovanie dňa
            # (správne) vyhodí.
            today = datetime.now(cal.TZ).date().isoformat()
            return _FakeResponse(200, {"items": [_event_item(
                start=f"{today}T10:00:00+01:00",
                end=f"{today}T11:00:00+01:00",
            )]})

        with patch.object(cal.requests, "request", side_effect=fake_request):
            events = cal.today_events()
        self.assertEqual(len(events), 1)
        saved = json.loads(cal.TOKEN_PATH.read_text())
        self.assertEqual(saved["access_token"], "novy-token")
        self.assertEqual(saved["refresh_token"], "refresh-123")

    def test_refresh_without_refresh_token_raises_not_connected(self):
        cal.os.environ.pop("GOOGLE_CALENDAR_ACCESS_TOKEN", None)
        cal.TOKEN_PATH.write_text(json.dumps({"access_token": "stary-token"}))
        with patch.object(cal.requests, "request") as request:
            request.return_value = _FakeResponse(401, {})
            with self.assertRaises(cal.CalendarNotConnectedError):
                cal.today_events()


class PendingEventTests(unittest.TestCase):
    def setUp(self):
        from core import memory

        self._tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self._tmp.name) / "test.db"
        self._orig_db = memory.DB
        memory.DB = self.db
        # core.calendar si MEMORY_DB načítal pri importe — prepni ho tiež.
        self._orig_cal_db = cal.MEMORY_DB
        cal.MEMORY_DB = self.db

    def tearDown(self):
        from core import memory

        memory.DB = self._orig_db
        cal.MEMORY_DB = self._orig_cal_db
        self._tmp.cleanup()

    def test_save_get_clear_pending(self):
        cal.save_pending_event("u1", "Porada", "2026-12-15T10:00:00+01:00",
                               "2026-12-15T11:00:00+01:00", "popis")
        pending = cal.get_pending_event("u1")
        self.assertEqual(pending["title"], "Porada")
        self.assertEqual(pending["description"], "popis")
        cal.clear_pending_event("u1")
        self.assertIsNone(cal.get_pending_event("u1"))

    def test_affirmative_and_negative_words(self):
        self.assertTrue(cal.is_affirmative("áno"))
        self.assertTrue(cal.is_affirmative("Áno, vytvor"))
        self.assertTrue(cal.is_affirmative("ok"))
        self.assertFalse(cal.is_affirmative("možno"))
        self.assertTrue(cal.is_negative("nie"))
        self.assertTrue(cal.is_negative("zrušiť"))
        self.assertFalse(cal.is_negative("áno"))


class AgentConfirmationTests(unittest.TestCase):
    """Agent z voľného chatu udalosť najprv uloží na potvrdenie."""

    def test_calendar_create_asks_for_confirmation(self):
        from core import agent

        fake_event = {
            "title": "Porada",
            "start": "2026-12-15T10:00:00+01:00",
            "end": "2026-12-15T11:00:00+01:00",
        }
        tool_call = (
            '```tool\n'
            '{"name": "calendar_create", "arguments": {"title": "Porada", '
            '"start": "2026-12-15 10:00", "end": "2026-12-15 11:00"}}\n```'
        )
        with tempfile.TemporaryDirectory() as tmp:
            from core import memory

            db = pathlib.Path(tmp) / "test.db"
            orig_db = memory.DB
            orig_cal_db = cal.MEMORY_DB
            memory.DB = db
            cal.MEMORY_DB = db
            try:
                with patch.object(
                    agent, "call_gemini", return_value=tool_call
                ), patch.object(
                    agent, "search_history", return_value=[]
                ), patch.object(
                    agent, "load_history", return_value=[]
                ), patch.object(
                    agent, "get_facts", return_value=[]
                ), patch.object(
                    agent, "save_exchange"
                ) as save:
                    answer = agent.run_agent("u1", "Vytvor poradu zajtra o 10:00")
                self.assertIn("Vytvoriť udalosť", answer)
                self.assertIn("áno", answer)
                pending = cal.get_pending_event("u1")
                self.assertIsNotNone(pending)
                self.assertEqual(pending["title"], "Porada")
                save.assert_called_once()
            finally:
                memory.DB = orig_db
                cal.MEMORY_DB = orig_cal_db

    def test_affirmative_answer_creates_pending_event(self):
        from core import agent

        with tempfile.TemporaryDirectory() as tmp:
            from core import memory

            db = pathlib.Path(tmp) / "test.db"
            orig_db = memory.DB
            orig_cal_db = cal.MEMORY_DB
            memory.DB = db
            cal.MEMORY_DB = db
            try:
                cal.save_pending_event(
                    "u1", "Porada", "2026-12-15T10:00:00+01:00",
                    "2026-12-15T11:00:00+01:00", "",
                )
                with patch.object(
                    agent.calendar_client, "create_event",
                    return_value={
                        "title": "Porada",
                        "start": "2026-12-15T10:00:00+01:00",
                        "end": "2026-12-15T11:00:00+01:00",
                    },
                ) as create, patch.object(agent, "save_exchange"):
                    answer = agent.run_agent("u1", "áno")
                create.assert_called_once()
                self.assertIn("Udalosť vytvorená", answer)
                self.assertIsNone(cal.get_pending_event("u1"))
            finally:
                memory.DB = orig_db
                cal.MEMORY_DB = orig_cal_db


if __name__ == "__main__":
    unittest.main()
