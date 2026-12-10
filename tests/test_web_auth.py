import pathlib
import tempfile
import unittest

from core import web_auth


class WebAuthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self._tmp.name) / "test.db"
        self.auth = web_auth.InviteAuth(
            [("tomas", "token-tomas-123"), ("kamos", "token-kamos-456")],
            db_path=self.db,
        )

    def tearDown(self):
        self._tmp.cleanup()

    def test_parse_invite_tokens(self):
        parsed = web_auth.parse_invite_tokens("tomas:aaa,kamos:bbb")
        self.assertEqual(parsed, [("tomas", "aaa"), ("kamos", "bbb")])
        self.assertEqual(web_auth.parse_invite_tokens(""), [])
        self.assertEqual(web_auth.parse_invite_tokens("len-token"), [("host1", "len-token")])

    def test_authenticate_owner_and_guest(self):
        owner = self.auth.authenticate("token-tomas-123")
        self.assertEqual(owner["name"], "tomas")
        self.assertTrue(owner["is_owner"])
        guest = self.auth.authenticate("token-kamos-456")
        self.assertEqual(guest["name"], "kamos")
        self.assertFalse(guest["is_owner"])
        self.assertNotEqual(owner["user_id"], guest["user_id"])

    def test_authenticate_wrong_token_is_none(self):
        self.assertIsNone(self.auth.authenticate("zly-token"))
        self.assertIsNone(self.auth.authenticate(""))
        self.assertIsNone(self.auth.authenticate(None))

    def test_user_id_is_hash_not_plain_token(self):
        user = self.auth.authenticate("token-tomas-123")
        self.assertNotIn("token-tomas-123", user["user_id"])
        self.assertTrue(user["user_id"].startswith("web:"))
        self.assertEqual(len(user["user_id"]), len("web:") + 16)

    def test_list_invites_hides_tokens(self):
        invites = self.auth.list_invites()
        text = str(invites)
        self.assertNotIn("token-tomas-123", text)
        self.assertNotIn("token-kamos-456", text)
        self.assertEqual([i["name"] for i in invites], ["tomas", "kamos"])
        self.assertTrue(invites[0]["is_owner"])

    def test_revoke_guest_blocks_token(self):
        self.assertTrue(self.auth.revoke("kamos"))
        self.assertIsNone(self.auth.authenticate("token-kamos-456"))
        # Majiteľa zrušiť nejde, neznáme meno tiež nie.
        self.assertFalse(self.auth.revoke("tomas"))
        self.assertFalse(self.auth.revoke("nikto"))

    def test_unconfigured_auth_authenticates_nothing(self):
        empty = web_auth.InviteAuth([], db_path=self.db)
        self.assertFalse(empty.configured)
        self.assertIsNone(empty.authenticate("hocico"))


class RateLimiterTests(unittest.TestCase):
    def test_allow_up_to_limit_then_deny(self):
        limiter = web_auth.RateLimiter(limit_per_hour=2)
        self.assertTrue(limiter.allow("u1"))
        self.assertTrue(limiter.allow("u1"))
        self.assertFalse(limiter.allow("u1"))
        self.assertEqual(limiter.remaining("u1"), 0)
        # Iný používateľ má vlastný limit.
        self.assertTrue(limiter.allow("u2"))
        self.assertEqual(limiter.remaining("u2"), 1)


if __name__ == "__main__":
    unittest.main()
