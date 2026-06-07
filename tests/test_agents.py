from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentic_sdlc.agents.architect import ArchitectAgent
from agentic_sdlc.agents.base import ProducerAgent
from agentic_sdlc.agents.judge import JudgeAgent
from agentic_sdlc.config import AgentConfig
from agentic_sdlc.llm_client import LLMResult


class AgentTests(unittest.TestCase):
    def test_frontend_detection_uses_declared_frontend_section(self) -> None:
        self.assertTrue(ArchitectAgent._detect_frontend("## frontend?\nyes - browser ui"))
        self.assertFalse(ArchitectAgent._detect_frontend("## frontend?\nno - api only"))
        self.assertFalse(
            ArchitectAgent._detect_frontend(
                "## frontend?\nno frontend is needed; yes, an api is needed"
            )
        )

    def test_judge_parses_trailing_json_and_fails_closed(self) -> None:
        parsed = JudgeAgent._parse_verdict(
            'Reasoning first.\n{"status":"fail","issues":["missing test"],"summary":"bad"}'
        )
        self.assertEqual(parsed["status"], "fail")
        self.assertEqual(parsed["issues"], ["missing test"])

        malformed = JudgeAgent._parse_verdict("not valid JSON")
        self.assertEqual(malformed["status"], "fail")
        self.assertIn("could not be parsed", malformed["issues"][0])

    def test_producer_writes_artifact_and_tracks_usage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            agent = ProducerAgent(AgentConfig(model="test/model"), Path(tmp))
            result = LLMResult("artifact body", 0.12, 10, 20, "test/model")

            with patch("agentic_sdlc.agents.base.complete", return_value=result):
                envelope = agent.run("feature", {"PRD": "requirements"})

            self.assertEqual(envelope.artifact_path.read_text(), "artifact body")
            self.assertEqual(envelope.cost_usd, 0.12)
            self.assertEqual(envelope.input_tokens, 10)
            self.assertEqual(envelope.output_tokens, 20)


if __name__ == "__main__":
    unittest.main()
