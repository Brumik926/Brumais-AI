import pathlib
import tempfile
import unittest

from core import facts, memory


class _TempDbTest(unittest.TestCase):
    """Spoločný základ: testy bežia nad dočasnou SQLite databázou."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self._tmp.name) / "test.db"
        self._orig_memory_db = memory.DB
        self._orig_facts_db = facts.DB
        memory.DB = self.db
        facts.DB = self.db
        memory.initialize()
        facts.initialize()

    def tearDown(self):
        memory.DB = self._orig_memory_db
        facts.DB = self._orig_facts_db
        self._tmp.cleanup()


class MemoryTests(_TempDbTest):
    def test_save_and_load_history_keeps_order(self):
        memory.save_exchange("u1", "Ahoj", "Ahoj, ako sa máš?")
        memory.save_exchange("u1", "Dobre", "Super.")
        history = memory.load_history("u1", 10)
        self.assertEqual(
            history,
            [
                ("Používateľ", "Ahoj"),
                ("Asistent", "Ahoj, ako sa máš?"),
                ("Používateľ", "Dobre"),
                ("Asistent", "Super."),
            ],
        )

    def test_load_history_limit_and_user_isolation(self):
        for i in range(5):
            memory.save_exchange("u1", f"otázka {i}", f"odpoveď {i}")
        memory.save_exchange("u2", "cudzia", "odpoveď")
        self.assertEqual(len(memory.load_history("u1", 2)), 2)
        self.assertEqual(memory.load_history("u1", 2)[-1], ("Asistent", "odpoveď 4"))
        self.assertEqual(len(memory.load_history("u2", 10)), 2)

    def test_clear_history(self):
        memory.save_exchange("u1", "Ahoj", "Ahoj.")
        memory.clear_history("u1")
        self.assertEqual(memory.load_history("u1", 10), [])

    def test_search_history_finds_keyword(self):
        memory.save_exchange("u1", "Riešim GitHub token", "OK.")
        memory.save_exchange("u1", "Počasie je fajn", "Súhlasím.")
        memory.save_exchange("u1", "Token mi vypršal", "Obnov ho.")
        found = memory.search_history("u1", "token")
        self.assertEqual(len(found), 2)
        self.assertTrue(all("oken" in content.lower() for _role, content in found))

    def test_search_history_ignores_short_words_and_empty_query(self):
        memory.save_exchange("u1", "Ahoj", "Ahoj.")
        self.assertEqual(memory.search_history("u1", "je a"), [])
        self.assertEqual(memory.search_history("u1", ""), [])

    def test_search_history_does_not_match_other_user(self):
        memory.save_exchange("u1", "tajné heslo", "OK.")
        self.assertEqual(memory.search_history("u2", "heslo"), [])

    def test_summarize_history_returns_none_when_too_short(self):
        memory.save_exchange("u1", "Ahoj", "Ahoj.")
        self.assertIsNone(memory.summarize_history("u1", keep_recent=10))


if __name__ == "__main__":
    unittest.main()
