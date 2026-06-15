from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentic_sdlc.agents.triage import TriageAgent
from agentic_sdlc.llm_client import LLMResult


def _result(text: str) -> LLMResult:
    return LLMResult(text=text, cost_usd=0.01, input_tokens=1, output_tokens=1, model_used="test")


class TriageTests(unittest.TestCase):
    def _run(self, verdict_text: str):
        with tempfile.TemporaryDirectory() as tmp:
            agent = TriageAgent("test/model", Path(tmp))
            with patch("agentic_sdlc.agents.triage.complete", return_value=_result(verdict_text)):
                return agent.run("do the thing")

    def test_patch_route_skips_pm_and_architect(self) -> None:
        env = self._run('reasoning\n{"request_type":"patch","summary":"small fix"}')
        self.assertEqual(env.request_type, "patch")
        self.assertEqual(env.pipeline_route, ["developer", "tester"])

    def test_frontend_route_includes_uiux(self) -> None:
        env = self._run('{"request_type":"frontend_feature","summary":"ui"}')
        self.assertIn("uiux_designer", env.pipeline_route)

    def test_unparseable_fails_closed_to_full(self) -> None:
        env = self._run("the model rambled with no json")
        self.assertEqual(env.request_type, "full")
        self.assertIn("pm", env.pipeline_route)

    def test_unknown_type_falls_back_to_full(self) -> None:
        env = self._run('{"request_type":"nonsense","summary":"x"}')
        self.assertEqual(env.request_type, "full")


if __name__ == "__main__":
    unittest.main()
