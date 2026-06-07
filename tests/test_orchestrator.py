from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentic_sdlc.envelope import JudgeMode, MessageEnvelope, Status
from agentic_sdlc.llm_client import LLMResult
from agentic_sdlc.orchestrator import run_pipeline

from tests.helpers import make_config, scaffold_project


def fake_producer_complete(*, system: str, **kwargs) -> LLMResult:
    if "Solution Architect" in system:
        text = "# Architecture\n\n## Frontend?\nYES - a browser UI is required."
    else:
        text = "# Artifact\n\nComplete output."
    return LLMResult(text=text, cost_usd=0.01, input_tokens=5, output_tokens=5, model_used="test")


def passing_step(self, step_name, prior_artifacts, new_artifact, step_index):
    path = self.artifacts_dir / f"judge_step_{step_index}_{step_name}.md"
    path.write_text('{"status":"pass","issues":[]}')
    return MessageEnvelope(
        agent="judge",
        mode=JudgeMode.STEP,
        step_evaluated=step_name,
        status=Status.PASS,
        artifact_path=path,
        cost_usd=0.01,
    )


def passing_e2e(self, all_artifacts):
    path = self.artifacts_dir / "judge_e2e.md"
    path.write_text('{"status":"pass","issues":[],"retry_target":null}')
    return MessageEnvelope(
        agent="judge",
        mode=JudgeMode.E2E,
        status=Status.PASS,
        artifact_path=path,
        cost_usd=0.01,
    )


class OrchestratorTests(unittest.TestCase):
    def test_full_mocked_pipeline_creates_expected_artifacts_and_meta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            config = make_config(root)

            with (
                patch("agentic_sdlc.agents.base.complete", side_effect=fake_producer_complete),
                patch("agentic_sdlc.orchestrator.JudgeAgent.step", new=passing_step),
                patch("agentic_sdlc.orchestrator.JudgeAgent.e2e", new=passing_e2e),
            ):
                state = run_pipeline("add a settings screen", config)

            expected = {
                "prd.md",
                "architecture.md",
                "design_spec.md",
                "implementation.md",
                "test_plan.md",
                "judge_e2e.md",
            }
            self.assertTrue(expected.issubset({p.name for p in state.artifacts_dir.iterdir()}))
            meta = json.loads((state.artifacts_dir.parent / "meta.json").read_text())
            self.assertEqual(meta["feature_request"], "add a settings screen")
            self.assertGreater(meta["total_cost_usd"], 0)

    def test_uiux_never_skips_design_even_when_architect_declares_frontend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            config = make_config(root, uiux_enabled="never")

            with (
                patch("agentic_sdlc.agents.base.complete", side_effect=fake_producer_complete),
                patch("agentic_sdlc.orchestrator.JudgeAgent.step", new=passing_step),
                patch("agentic_sdlc.orchestrator.JudgeAgent.e2e", new=passing_e2e),
            ):
                state = run_pipeline("add a settings screen", config)

            self.assertFalse((state.artifacts_dir / "design_spec.md").exists())
            self.assertNotIn("Design Spec", state.artifacts)

    def test_exhausted_step_judge_stops_downstream_pipeline(self) -> None:
        def failing_step(self, step_name, prior_artifacts, new_artifact, step_index):
            return MessageEnvelope(
                agent="judge",
                mode=JudgeMode.STEP,
                step_evaluated=step_name,
                status=Status.FAIL,
                issues=["artifact rejected"],
                retry_target=step_name,
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            config = make_config(root)

            with (
                patch("agentic_sdlc.agents.base.complete", side_effect=fake_producer_complete),
                patch("agentic_sdlc.orchestrator.JudgeAgent.step", new=failing_step),
                patch(
                    "agentic_sdlc.orchestrator.JudgeAgent.e2e",
                    side_effect=AssertionError("E2E Judge must not run after a failed step"),
                ),
            ):
                state = run_pipeline("add a settings screen", config)

            self.assertTrue(state.envelopes[-1].needs_human)
            self.assertNotIn("Architecture", state.artifacts)
            self.assertFalse((state.artifacts_dir / "architecture.md").exists())


if __name__ == "__main__":
    unittest.main()
