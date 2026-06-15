from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentic_sdlc.config import AgentConfig
from agentic_sdlc.agents.judge import JudgeAgent
from agentic_sdlc.envelope import Status
from agentic_sdlc.llm_client import LLMResult


def _result(text: str) -> LLMResult:
    return LLMResult(text=text, cost_usd=0.02, input_tokens=1, output_tokens=1, model_used="test")


class TwoPassJudgeTests(unittest.TestCase):
    def _judge(self, tmp: str) -> JudgeAgent:
        return JudgeAgent(
            cfg=AgentConfig(model="test/judge"),
            artifacts_dir=Path(tmp),
            universal_checklist="- no secrets",
            business_rules="- be nice",
        )

    def test_checklist_extracted_once_then_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            judge = self._judge(tmp)
            calls: list[str] = []

            def fake(*, system, user, **kw):
                calls.append(system[:40])
                if "extracting an objective verification" in system:
                    return _result('reason\n["PRD item A", "PRD item B"]')
                return _result('verdict\n{"status":"pass","issues":[],"warnings":[]}')

            with patch("agentic_sdlc.agents.judge.complete", side_effect=fake):
                v1 = judge.step("pm", {}, "PRD body", 1)
                v2 = judge.step("architect", {"PRD": "PRD body"}, "arch body", 2)

            self.assertEqual(v1.status, Status.PASS)
            self.assertEqual(v2.status, Status.PASS)
            self.assertEqual(judge.prd_checklist, ["PRD item A", "PRD item B"])
            # extraction happened exactly once across the two steps
            extraction_calls = [c for c in calls if "extract" in c.lower()]
            self.assertEqual(len(extraction_calls), 1)
            self.assertTrue((Path(tmp) / "judge_checklist.json").exists())

    def test_warn_status_is_soft_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            judge = self._judge(tmp)

            def fake(*, system, user, **kw):
                if "extracting" in system:
                    return _result('["x"]')
                return _result('{"status":"warn","issues":[],"warnings":["minor style"]}')

            with patch("agentic_sdlc.agents.judge.complete", side_effect=fake):
                v = judge.step("pm", {}, "PRD", 1)
            self.assertEqual(v.status, Status.WARN)
            self.assertTrue(v.is_pass())          # WARN proceeds
            self.assertEqual(v.warnings, ["minor style"])

    def test_parse_checklist_handles_garbage(self) -> None:
        self.assertEqual(JudgeAgent._parse_checklist("no array here"), [])
        self.assertEqual(JudgeAgent._parse_checklist('x\n["a","b"]'), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
