import pathlib
import threading
import unittest
import urllib.request
from unittest.mock import Mock, patch

import tools.calendar_auth as auth


class ParseCodeTests(unittest.TestCase):
    def test_full_redirect_url(self):
        self.assertEqual(
            auth.parse_code_from_redirect(
                "http://127.0.0.1:8765/?code=4%2Fabc123&scope=x"
            ),
            "4/abc123",
        )

    def test_redirect_url_with_extra_params(self):
        self.assertEqual(
            auth.parse_code_from_redirect(
                "http://127.0.0.1:8765/?scope=x&code=kod-xyz&authuser=0"
            ),
            "kod-xyz",
        )

    def test_bare_code(self):
        self.assertEqual(auth.parse_code_from_redirect("4/0abc123"), "4/0abc123")

    def test_error_url_returns_none(self):
        self.assertIsNone(
            auth.parse_code_from_redirect(
                "http://127.0.0.1:8765/?error=access_denied"
            )
        )

    def test_empty_and_garbage_return_none(self):
        self.assertIsNone(auth.parse_code_from_redirect(""))
        self.assertIsNone(auth.parse_code_from_redirect("   "))
        self.assertIsNone(auth.parse_code_from_redirect("nie je to kod ani url"))


class AuthUrlTests(unittest.TestCase):
    def test_loopback_redirect_and_no_oob(self):
        url = auth.build_auth_url(
            "client-123", "http://127.0.0.1:8765/"
        )
        self.assertIn("redirect_uri=http%3A%2F%2F127.0.0.1%3A8765%2F", url)
        self.assertIn("client_id=client-123", url)
        self.assertIn("response_type=code", url)
        self.assertNotIn("oob", url)

    def test_scope_covers_calendar_and_tasks(self):
        url = auth.build_auth_url(
            "client-123", "http://127.0.0.1:8765/"
        )
        self.assertIn("auth%2Fcalendar", url)
        self.assertIn("auth%2Ftasks", url)

    def test_no_oob_anywhere_in_source(self):
        source = pathlib.Path(auth.__file__).read_text(encoding="utf-8")
        self.assertNotIn("urn:ietf:wg:oauth:2.0:oob", source)
        self.assertNotIn("oob", source.lower().replace("google", ""))


class FindPortTests(unittest.TestCase):
    def test_find_free_port_is_bindable(self):
        import socket

        port = auth.find_free_port()
        self.assertIsNotNone(port)
        self.assertIn(port, auth.LOOPBACK_PORTS)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", port))
        finally:
            sock.close()


class ExchangeTokenTests(unittest.TestCase):
    def test_exchange_posts_same_redirect_uri(self):
        redirect_uri = "http://127.0.0.1:8765/"
        fake = Mock()
        fake.status_code = 200
        fake.json.return_value = {
            "access_token": "acc-1",
            "refresh_token": "ref-1",
            "expires_in": 3600,
        }
        with patch.object(auth.requests, "post", return_value=fake) as post:
            payload = auth.exchange_code_for_token(
                "kod-1", "id-1", "secret-1", redirect_uri
            )
        self.assertEqual(payload["access_token"], "acc-1")
        data = post.call_args[1]["data"]
        self.assertEqual(data["redirect_uri"], redirect_uri)
        self.assertEqual(data["code"], "kod-1")
        self.assertEqual(data["grant_type"], "authorization_code")

    def test_exchange_rejected_code_raises(self):
        fake = Mock()
        fake.status_code = 400
        with patch.object(auth.requests, "post", return_value=fake):
            with self.assertRaises(RuntimeError):
                auth.exchange_code_for_token(
                    "zly-kod", "id-1", "secret-1", "http://127.0.0.1:8765/"
                )


class LoopbackServerTests(unittest.TestCase):
    def test_server_captures_code_from_redirect(self):
        port = auth.find_free_port()
        self.assertIsNotNone(port)
        result = {}

        def run():
            result["code"], result["error"] = auth.wait_for_code(port, timeout=10)

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        # Počkaj, kým server začne počúvať.
        import time

        for _ in range(50):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/?code=kod-zo-servera", timeout=2
                ) as response:
                    self.assertEqual(response.status, 200)
                break
            except Exception:
                time.sleep(0.1)
        thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(result.get("code"), "kod-zo-servera")
        self.assertIsNone(result.get("error"))


if __name__ == "__main__":
    unittest.main()
