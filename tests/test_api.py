import pathlib
import tempfile
import unittest
from unittest.mock import patch

from api.main import create_app
from core import facts, memory, web_auth


class _TempDbTest(unittest.TestCase):
    """Testy API bežia nad dočasnou SQLite databázou."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self._tmp.name) / "test.db"
        self._orig_memory_db = memory.DB
        self._orig_facts_db = facts.DB
        memory.DB = self.db
        facts.DB = self.db
        memory.initialize()
        facts.initialize()
        self.auth = web_auth.InviteAuth(
            [("tomas", "token-tomas-123"), ("kamos", "token-kamos-456")],
            db_path=self.db,
        )
        self.limiter = web_auth.RateLimiter(limit_per_hour=30)
        self.client = create_app(auth=self.auth, limiter=self.limiter).test_client()

    def tearDown(self):
        memory.DB = self._orig_memory_db
        facts.DB = self._orig_facts_db
        self._tmp.cleanup()

    def test_root_and_health_without_token(self):
        self.assertEqual(self.client.get("/").get_json()["ok"], True)
        self.assertEqual(self.client.get("/api/health").get_json()["ok"], True)

    def test_api_requires_token(self):
        self.assertEqual(self.client.get("/api/status").status_code, 401)
        self.assertEqual(
            self.client.post("/api/chat", json={"message": "ahoj"}).status_code, 401
        )
        response = self.client.get(
            "/api/status", headers={"X-Brumais-Token": "zly-token"}
        )
        self.assertEqual(response.status_code, 401)

    def test_status_returns_user_and_owner(self):
        response = self.client.get(
            "/api/status", headers={"X-Brumais-Token": "token-tomas-123"}
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["user"], "tomas")
        self.assertTrue(body["is_owner"])
        self.assertEqual(body["rate_limit_per_hour"], 30)

    def test_chat_uses_agent_and_is_isolated_per_user(self):
        # Mock agenta, ktorý sa správa ako skutočný run_agent: odpovie
        # a výmenu uloží do pamäte (inak by história zostala prázdna).
        def fake_run(user_id, message):
            memory.save_exchange(user_id, message, f"Odpoveď na: {message}")
            return f"Odpoveď na: {message}"

        with patch("api.main.run_agent", side_effect=fake_run) as run:
            response = self.client.post(
                "/api/chat",
                json={"message": "ahoj tomas"},
                headers={"X-Brumais-Token": "token-tomas-123"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["answer"], "Odpoveď na: ahoj tomas")
        tomas_id = run.call_args[0][0]

        with patch("api.main.run_agent", side_effect=fake_run) as run_kamos:
            self.client.post(
                "/api/chat",
                json={"message": "ahoj kamos"},
                headers={"X-Brumais-Token": "token-kamos-456"},
            )
        kamos_id = run_kamos.call_args[0][0]
        # Každý vidí len svoju históriu.
        tomas_history = self.client.get(
            "/api/history", headers={"X-Brumais-Token": "token-tomas-123"}
        ).get_json()["messages"]
        kamos_history = self.client.get(
            "/api/history", headers={"X-Brumais-Token": "token-kamos-456"}
        ).get_json()["messages"]
        self.assertEqual(len(tomas_history), 2)
        self.assertEqual(len(kamos_history), 2)
        self.assertNotEqual(tomas_id, kamos_id)
        self.assertIn("ahoj tomas", str(tomas_history))
        self.assertNotIn("ahoj kamos", str(tomas_history))

    def test_chat_rate_limit_returns_429(self):
        self.limiter = web_auth.RateLimiter(limit_per_hour=1)
        self.client = create_app(auth=self.auth, limiter=self.limiter).test_client()
        with patch("api.main.run_agent", return_value="OK"):
            first = self.client.post(
                "/api/chat",
                json={"message": "ahoj"},
                headers={"X-Brumais-Token": "token-tomas-123"},
            )
            second = self.client.post(
                "/api/chat",
                json={"message": "znova"},
                headers={"X-Brumais-Token": "token-tomas-123"},
            )
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 429)

    def test_facts_are_isolated_per_user(self):
        headers_tomas = {"X-Brumais-Token": "token-tomas-123"}
        headers_kamos = {"X-Brumais-Token": "token-kamos-456"}
        self.client.post("/api/remember", json={"fact": "Mám rád kávu"}, headers=headers_tomas)
        tomas_facts = self.client.get("/api/facts", headers=headers_tomas).get_json()["facts"]
        kamos_facts = self.client.get("/api/facts", headers=headers_kamos).get_json()["facts"]
        self.assertEqual(len(tomas_facts), 1)
        self.assertEqual(len(kamos_facts), 0)

    def test_invites_owner_only_and_revoke(self):
        headers_kamos = {"X-Brumais-Token": "token-kamos-456"}
        headers_tomas = {"X-Brumais-Token": "token-tomas-123"}
        self.assertEqual(self.client.get("/api/invites", headers=headers_kamos).status_code, 403)
        invites = self.client.get("/api/invites", headers=headers_tomas).get_json()["invites"]
        self.assertEqual([i["name"] for i in invites], ["tomas", "kamos"])
        self.assertNotIn("token-kamos-456", str(invites))
        response = self.client.delete("/api/invites/kamos", headers=headers_tomas)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.get("/api/status", headers=headers_kamos).status_code, 401
        )

    def test_github_status_uses_read_only_api(self):
        with patch(
            "api.main.get_repository_status",
            return_value={"full_name": "Brumik926/Brumais-AI", "branch": "main"},
        ):
            response = self.client.get(
                "/api/github/status", headers={"X-Brumais-Token": "token-tomas-123"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["full_name"], "Brumik926/Brumais-AI")

    def test_calendar_events_owner_only(self):
        headers_kamos = {"X-Brumais-Token": "token-kamos-456"}
        headers_tomas = {"X-Brumais-Token": "token-tomas-123"}
        # Známy dostane 403, majiteľ s mocknutým klientom 200.
        self.assertEqual(
            self.client.get("/api/calendar/events", headers=headers_kamos).status_code,
            403,
        )
        with patch(
            "api.main.calendar_client.list_events_for_day",
            return_value=[{"id": "1", "title": "Porada", "start": "2026-12-15T10:00:00+01:00",
                           "end": "2026-12-15T11:00:00+01:00", "all_day": False,
                           "description": "", "html_link": ""}],
        ):
            response = self.client.get(
                "/api/calendar/events?date=2026-12-15", headers=headers_tomas
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["date"], "2026-12-15")
        self.assertEqual(len(response.get_json()["events"]), 1)

    def test_calendar_events_invalid_date_returns_422(self):
        headers = {"X-Brumais-Token": "token-tomas-123"}
        response = self.client.get("/api/calendar/events?date=15.12.2026", headers=headers)
        self.assertEqual(response.status_code, 422)

    def test_calendar_create_owner_only_and_validates(self):
        headers_kamos = {"X-Brumais-Token": "token-kamos-456"}
        headers_tomas = {"X-Brumais-Token": "token-tomas-123"}
        self.assertEqual(
            self.client.post(
                "/api/calendar/events",
                json={"title": "X", "start": "2026-12-15 10:00", "end": "2026-12-15 11:00"},
                headers=headers_kamos,
            ).status_code,
            403,
        )
        # Koniec pred začiatkom -> 422, kalendár sa ani nevolá.
        response = self.client.post(
            "/api/calendar/events",
            json={"title": "X", "start": "2026-12-15 11:00", "end": "2026-12-15 10:00"},
            headers=headers_tomas,
        )
        self.assertEqual(response.status_code, 422)
        with patch(
            "api.main.calendar_client.create_event",
            return_value={"id": "9", "title": "Porada",
                          "start": "2026-12-15T10:00:00+01:00",
                          "end": "2026-12-15T11:00:00+01:00",
                          "all_day": False, "description": "",
                          "html_link": ""},
        ) as create:
            response = self.client.post(
                "/api/calendar/events",
                json={"title": "Porada", "start": "2026-12-15 10:00",
                      "end": "2026-12-15 11:00"},
                headers=headers_tomas,
            )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["event"]["title"], "Porada")
        create.assert_called_once()

if __name__ == "__main__":
    unittest.main()
