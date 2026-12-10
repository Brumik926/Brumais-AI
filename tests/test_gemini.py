import unittest
from unittest.mock import patch

import core.gemini as gemini
from core.gemini import GeminiError


class _FakeResponse:
    def __init__(self, ok=True, status_code=200, payload=None):
        self.ok = ok
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _gemini_payload(text):
    return {
        "steps": [
            {
                "type": "model_output",
                "content": [{"type": "text", "text": text}],
            }
        ]
    }


class GeminiTests(unittest.TestCase):
    def test_extract_gemini_text(self):
        self.assertEqual(
            gemini.extract_gemini_text(_gemini_payload("Ahoj!")), "Ahoj!"
        )

    def test_extract_gemini_text_empty_raises(self):
        with self.assertRaises(GeminiError):
            gemini.extract_gemini_text({"steps": []})

    def test_call_gemini_returns_text(self):
        with patch.object(
            gemini.requests, "post", return_value=_FakeResponse(payload=_gemini_payload("OK"))
        ) as post, patch.object(gemini, "GEMINI_API_KEY", "kľúč"):
            self.assertEqual(gemini.call_gemini("Ahoj"), "OK")
            _args, kwargs = post.call_args
            self.assertEqual(kwargs["json"]["model"], gemini.MODEL)
            # Kľúč ide len do hlavičky, nikdy do tela požiadavky.
            self.assertNotIn("kľúč", str(kwargs["json"]))

    def test_call_gemini_missing_key_raises(self):
        with patch.object(gemini, "GEMINI_API_KEY", ""):
            with self.assertRaises(GeminiError):
                gemini.call_gemini("Ahoj")

    def test_call_gemini_http_error_raises_without_body(self):
        with patch.object(
            gemini.requests,
            "post",
            return_value=_FakeResponse(ok=False, status_code=429),
        ), patch.object(gemini, "GEMINI_API_KEY", "kľúč"):
            with self.assertRaises(GeminiError) as ctx:
                gemini.call_gemini("Ahoj")
            self.assertNotIn("kľúč", str(ctx.exception))

    def test_call_gemini_network_error_raises(self):
        import requests

        with patch.object(
            gemini.requests, "post", side_effect=requests.RequestException("down")
        ), patch.object(gemini, "GEMINI_API_KEY", "kľúč"):
            with self.assertRaises(GeminiError):
                gemini.call_gemini("Ahoj")


if __name__ == "__main__":
    unittest.main()
