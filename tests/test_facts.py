import pathlib
import tempfile
import unittest

from core import facts, memory


class FactsTests(unittest.TestCase):
    """Testy faktov nad dočasnou SQLite databázou."""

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

    def test_remember_and_get_facts(self):
        self.assertTrue(facts.remember("u1", "Mám mačku Micku"))
        rows = facts.get_facts("u1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], "Mám mačku Micku")

    def test_remember_empty_fact_returns_false(self):
        self.assertFalse(facts.remember("u1", "   "))
        self.assertEqual(facts.get_facts("u1"), [])

    def test_remember_duplicate_is_ignored(self):
        facts.remember("u1", "Fakt")
        facts.remember("u1", "Fakt")
        self.assertEqual(len(facts.get_facts("u1")), 1)

    def test_remember_trims_whitespace(self):
        facts.remember("u1", "  Fakt s medzerami  ")
        self.assertEqual(facts.get_facts("u1")[0][1], "Fakt s medzerami")

    def test_forget_existing_and_missing(self):
        facts.remember("u1", "Fakt")
        self.assertTrue(facts.forget("u1", "Fakt"))
        self.assertEqual(facts.get_facts("u1"), [])
        self.assertFalse(facts.forget("u1", "Fakt"))

    def test_facts_are_isolated_per_user(self):
        facts.remember("u1", "Fakt jedna")
        self.assertEqual(facts.get_facts("u2"), [])


if __name__ == "__main__":
    unittest.main()
