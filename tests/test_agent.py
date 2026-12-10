import unittest
from unittest.mock import patch

import core.agent as agent
from core.gemini import GeminiError


class AgentTests(unittest.TestCase):
    def _run_with_mocks(self, gemini_side_effect, **kwargs):
        """Spustí run_agent s mocknutým Gemini, nástrojmi a pamäťou."""
        patches = [
            patch.object(agent, "call_gemini", side_effect=gemini_side_effect),
            patch.object(agent, "run_tool", return_value="výsledok nástroja"),
            patch.object(agent, "get_facts", return_value=[]),
            patch.object(agent, "load_history", return_value=[]),
            patch.object(agent, "search_history", return_value=[]),
            patch.object(agent, "save_exchange"),
        ]
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        return agent.run_agent("123", "test správa", **kwargs)

    def test_parse_tool_call_valid(self):
        self.assertEqual(
            agent.parse_tool_call(
                'text ```tool\n{"name": "github_log", "arguments": {"limit": 3}}\n```'
            ),
            ("github_log", {"limit": 3}),
        )

    def test_parse_tool_call_none_and_invalid(self):
        self.assertIsNone(agent.parse_tool_call("len odpoveď bez nástroja"))
        self.assertIsNone(agent.parse_tool_call(""))
        self.assertIsNone(agent.parse_tool_call('```tool\n{nie json}\n```'))
        self.assertIsNone(agent.parse_tool_call('```tool\n{"arguments": {}}\n```'))
        self.assertIsNone(
            agent.parse_tool_call('```tool\n{"name": "x", "arguments": "nie"}\n```')
        )

    def test_direct_answer_without_tool(self):
        answer = self._run_with_mocks(lambda prompt: "Priama odpoveď.")
        self.assertEqual(answer, "Priama odpoveď.")

    def test_tool_call_flow(self):
        calls = {"n": 0}

        def fake_gemini(prompt):
            calls["n"] += 1
            if calls["n"] == 1:
                return '```tool\n{"name": "github_status", "arguments": {}}\n```'
            self.assertIn("výsledok nástroja", prompt)
            return "Repozitár je v poriadku."

        with patch.object(agent, "call_gemini", side_effect=fake_gemini), patch.object(
            agent, "run_tool", return_value="výsledok nástroja"
        ) as rt, patch.object(agent, "get_facts", return_value=[]), patch.object(
            agent, "load_history", return_value=[]
        ), patch.object(agent, "search_history", return_value=[]), patch.object(
            agent, "save_exchange"
        ):
            answer = agent.run_agent("123", "test správa")
        self.assertEqual(answer, "Repozitár je v poriadku.")
        rt.assert_called_once_with("github_status", {})

    def test_invalid_tool_arguments_do_not_crash_loop(self):
        calls = {"n": 0}

        def fake_gemini(prompt):
            calls["n"] += 1
            if calls["n"] == 1:
                return '```tool\n{"name": "github_files", "arguments": {"path": 1}}\n```'
            self.assertIn("Neplatné volanie nástroja", prompt)
            return "Opravená odpoveď."

        with patch.object(agent, "call_gemini", side_effect=fake_gemini), patch.object(
            agent, "run_tool", side_effect=ValueError("path musí byť text")
        ), patch.object(agent, "get_facts", return_value=[]), patch.object(
            agent, "load_history", return_value=[]
        ), patch.object(agent, "search_history", return_value=[]), patch.object(
            agent, "save_exchange"
        ):
            answer = agent.run_agent("123", "test správa")
        self.assertEqual(answer, "Opravená odpoveď.")
        self.assertEqual(calls["n"], 2)

    def test_gemini_failure_falls_back_to_direct_answer(self):
        calls = {"n": 0}

        def fake_gemini(prompt):
            calls["n"] += 1
            if calls["n"] == 1:
                raise GeminiError("boom")
            return "Priama odpoveď po chybe."

        answer = self._run_with_mocks(fake_gemini)
        self.assertEqual(answer, "Priama odpoveď po chybe.")

    def test_max_steps_exhaustion_gives_final_answer(self):
        def fake_gemini(prompt):
            if "Už nevolaj žiadny nástroj" in prompt:
                return "Finálna odpoveď po krokoch."
            return '```tool\n{"name": "github_log", "arguments": {}}\n```'

        answer = self._run_with_mocks(fake_gemini, max_steps=2)
        self.assertEqual(answer, "Finálna odpoveď po krokoch.")

    def test_relevant_history_is_deduplicated(self):
        with patch.object(
            agent, "load_history", return_value=[("Používateľ", "staré o GitHube")]
        ), patch.object(
            agent,
            "search_history",
            return_value=[("Používateľ", "staré o GitHube")],
        ), patch.object(
            agent, "call_gemini", return_value="OK"
        ) as gemini, patch.object(
            agent, "get_facts", return_value=[]
        ), patch.object(
            agent, "save_exchange"
        ):
            agent.run_agent("123", "GitHub")
            prompt = gemini.call_args[0][0]
        self.assertEqual(prompt.count("staré o GitHube"), 1)


if __name__ == "__main__":
    unittest.main()
