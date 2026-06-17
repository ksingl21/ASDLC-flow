from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentic_sdlc.budget import BudgetController
from agentic_sdlc.config import BudgetConfig
from agentic_sdlc.envelope import JudgeMode, MessageEnvelope, Status
from agentic_sdlc.git_ops import GitRepo
from agentic_sdlc.hitl import HITL
from agentic_sdlc.llm_client import LLMResult
from agentic_sdlc.orchestrator import resume_pipeline, run_pipeline

from tests.helpers import make_config, scaffold_project


def producer_complete(*, system: str, **kwargs) -> LLMResult:
    return LLMResult(text="# Artifact\n\nbody", cost_usd=0.01,
                     input_tokens=1, output_tokens=1, model_used="test")


def passing_step(self, step_name, prior_artifacts, new_artifact, step_index):
    path = self.artifacts_dir / f"judge_step_{step_index}_{step_name}.md"
    path.write_text('{"status":"pass"}')
    return MessageEnvelope(agent="judge", mode=JudgeMode.STEP, step_evaluated=step_name,
                           status=Status.PASS, artifact_path=path, cost_usd=0.01)


def passing_e2e(self, all_artifacts):
    path = self.artifacts_dir / "judge_e2e.md"
    path.write_text('{"status":"pass","retry_target":null}')
    return MessageEnvelope(agent="judge", mode=JudgeMode.E2E, status=Status.PASS,
                           artifact_path=path, cost_usd=0.01)


def _patches():
    return (
        patch("agentic_sdlc.agents.base.complete", side_effect=producer_complete),
        patch("agentic_sdlc.orchestrator.JudgeAgent.step", new=passing_step),
        patch("agentic_sdlc.orchestrator.JudgeAgent.e2e", new=passing_e2e),
    )


class TriageRoutingTests(unittest.TestCase):
    def test_patch_route_runs_only_developer_and_tester(self) -> None:
        def triage_complete(*, system, user, **kw):
            return LLMResult('{"request_type":"patch","summary":"fix"}', 0.01, 1, 1, "test")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            cfg = make_config(root)
            cfg.triage.enabled = True

            p_base, p_step, p_e2e = _patches()
            with p_base, p_step, p_e2e, \
                    patch("agentic_sdlc.agents.triage.complete", side_effect=triage_complete):
                state = run_pipeline("fix the date bug", cfg)

            self.assertEqual(state.route, ["developer", "tester"])
            self.assertTrue((state.artifacts_dir / "implementation.md").exists())
            self.assertFalse((state.artifacts_dir / "prd.md").exists())
            self.assertFalse((state.artifacts_dir / "architecture.md").exists())
            self.assertEqual(state.status, "done")


class HitlGateTests(unittest.TestCase):
    def test_exit_at_gate_then_resume_completes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            cfg = make_config(root)

            answers = iter(["a", "e"])  # approve pm, exit at architect
            hitl = HITL(mode="guided", input_fn=lambda prompt: next(answers))

            p_base, p_step, p_e2e = _patches()
            with p_base, p_step, p_e2e:
                state = run_pipeline("add a thing", cfg, hitl=hitl)

            self.assertEqual(state.status, "exited")
            self.assertEqual(state.completed_steps, ["pm"])

            # Resume non-interactively -> should finish.
            with p_base, p_step, p_e2e:
                resumed = resume_pipeline(state.run_id, cfg, mode="auto")

            self.assertEqual(resumed.status, "done")
            self.assertIn("tester", resumed.completed_steps)


class GitIsolationTests(unittest.TestCase):
    def test_scratch_branch_and_commits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            (root / "seed.txt").write_text("x\n")
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                            "add", "-A"], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                            "commit", "-q", "-m", "seed"], cwd=root, check=True)
            scaffold_project(root)
            cfg = make_config(root)
            cfg.git.enabled = True

            p_base, p_step, p_e2e = _patches()
            with p_base, p_step, p_e2e:
                state = run_pipeline("add a thing", cfg)

            self.assertIsNotNone(state.branch)
            self.assertTrue(GitRepo.is_repo(root))
            self.assertTrue(GitRepo(root).branch_exists(state.branch))
            self.assertTrue(state.step_commits)  # at least one step committed


class BudgetStopTests(unittest.TestCase):
    def test_budget_exhaustion_stops_with_needs_human(self) -> None:
        def expensive(*, system, **kw):
            return LLMResult("# Artifact\n\nbody", 0.6, 1, 1, "test")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            cfg = make_config(root)
            cfg.budget = BudgetConfig(max_usd_per_run=1.0, warn_usd=0.5)

            _, p_step, p_e2e = _patches()
            with patch("agentic_sdlc.agents.base.complete", side_effect=expensive), \
                    p_step, p_e2e:
                state = run_pipeline("add a thing", cfg)

            self.assertTrue(state.needs_human)
            self.assertEqual(state.status, "needs_human")

    def test_meta_written_with_phase1b_fields(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scaffold_project(root)
            cfg = make_config(root)

            p_base, p_step, p_e2e = _patches()
            with p_base, p_step, p_e2e:
                state = run_pipeline("add a thing", cfg)

            meta = json.loads((state.runs_root / "meta.json").read_text())
            for key in ("status", "mode", "route", "completed_steps", "step_commits"):
                self.assertIn(key, meta)


if __name__ == "__main__":
    unittest.main()
