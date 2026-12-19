import io
import json
import unittest
from unittest.mock import patch

from core import config, vscreen


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class VScreenTests(unittest.TestCase):
    def setUp(self):
        self.old_url = config.VSCREEN_URL
        self.old_token = config.VSCREEN_TOKEN
        config.VSCREEN_URL = "http://127.0.0.1:18765"
        config.VSCREEN_TOKEN = "test-token"

    def tearDown(self):
        config.VSCREEN_URL = self.old_url
        config.VSCREEN_TOKEN = self.old_token

    def test_rejects_public_url(self):
        config.VSCREEN_URL = "https://example.com/mcp"
        with self.assertRaises(vscreen.VScreenError):
            vscreen.status()

    def test_missing_token_does_not_call_network(self):
        config.VSCREEN_TOKEN = ""
        with patch("core.vscreen.urlopen") as mocked:
            with self.assertRaises(vscreen.VScreenError):
                vscreen.status()
        mocked.assert_not_called()

    def test_status_uses_argument_array_and_bearer_header(self):
        payload = {"ok": True, "text": "Ready"}
        with patch(
            "core.vscreen.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ) as mocked:
            self.assertEqual(vscreen.status(), "Ready")
        request = mocked.call_args.args[0]
        body = json.loads(request.data.decode())
        self.assertEqual(body["args"], ["status"])
        self.assertEqual(body["session"], "brumais")
        self.assertEqual(request.headers["Authorization"], "Bearer test-token")

    def test_status_json_is_summarised_without_network_details(self):
        payload = {
            "ok": True,
            "text": json.dumps({
                "ok": True,
                "data": {
                    "ready": True,
                    "app_version": "2.0.5",
                    "connection": "READY",
                    "privilege": "READY",
                    "accessibility_connected": True,
                    "screen": "1080x2392@450dpi",
                    "remote": {"ip": "100.0.0.1", "dns_name": "private.example"},
                },
            }),
        }
        with patch(
            "core.vscreen.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ):
            result = vscreen.status()
        self.assertIn("Agent-VScreen: READY", result)
        self.assertNotIn("100.0.0.1", result)
        self.assertNotIn("private.example", result)

    def test_apps_json_is_formatted_as_list(self):
        payload = {
            "ok": True,
            "text": json.dumps({
                "ok": True,
                "data": {"apps": [
                    {"name": "Nastavenia", "package": "com.android.settings"}
                ]},
            }),
        }
        with patch(
            "core.vscreen.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ):
            result = vscreen.apps("Settings")
        self.assertEqual(
            result,
            "Nájdené aplikácie (1):\n- Nastavenia (com.android.settings)",
        )

    def test_apps_keyword_is_one_argument_not_shell_text(self):
        payload = {"ok": True, "text": "Settings"}
        with patch(
            "core.vscreen.urlopen",
            return_value=FakeResponse(json.dumps(payload).encode()),
        ) as mocked:
            vscreen.apps("set; rm -rf /")
        body = json.loads(mocked.call_args.args[0].data.decode())
        self.assertEqual(body["args"], ["apps", "set; rm -rf /"])

    def test_open_settings_verifies_expected_app(self):
        replies = [
            {"ok": True, "text": "launched"},
            {
                "ok": True,
                "text": "[Now] Settings",
                "screen": {"app": "com.android.settings"},
            },
        ]
        with patch.object(vscreen, "run_command", side_effect=replies) as mocked:
            result = vscreen.open_settings()
        self.assertIn("Nastavenia sú otvorené", result)
        self.assertEqual(
            mocked.call_args_list[0].args[0],
            ["launch", "com.android.settings"],
        )
        self.assertEqual(
            mocked.call_args_list[1].args[0],
            ["act", "wait app:com.android.settings 5s"],
        )

    def test_open_settings_stops_on_unexpected_state(self):
        replies = [
            {"ok": True, "text": "launched"},
            {"ok": False, "code": "STEP_MISSED", "text": "[Now] Other app"},
        ]
        with patch.object(vscreen, "run_command", side_effect=replies):
            with self.assertRaises(vscreen.VScreenError) as caught:
                vscreen.open_settings()
        self.assertIn("STEP_MISSED", str(caught.exception))
        self.assertIn("Other app", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
