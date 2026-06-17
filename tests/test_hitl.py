from __future__ import annotations

import unittest

from agentic_sdlc.hitl import GateAction, HITL


def _hitl(mode: str, answers: list[str]) -> HITL:
    it = iter(answers)
    return HITL(mode=mode, input_fn=lambda prompt: next(it))


class GatePolicyTests(unittest.TestCase):
    def test_assisted_gates_subset(self) -> None:
        h = HITL(mode="assisted")
        self.assertTrue(h.should_gate("architect"))
        self.assertTrue(h.should_gate("developer"))
        self.assertFalse(h.should_gate("pm"))

    def test_guided_gates_everything(self) -> None:
        h = HITL(mode="guided")
        for a in ("triage", "pm", "architect", "developer", "tester"):
            self.assertTrue(h.should_gate(a))

    def test_auto_is_non_interactive(self) -> None:
        h = HITL(mode="auto")
        self.assertFalse(h.interactive)
        self.assertEqual(h.gate("pm", "x").action, GateAction.APPROVE)


class GateActionTests(unittest.TestCase):
    def test_approve(self) -> None:
        d = _hitl("guided", ["a"]).gate("pm", "artifact")
        self.assertEqual(d.action, GateAction.APPROVE)

    def test_retry_collects_feedback(self) -> None:
        d = _hitl("guided", ["r", "make it better"]).gate("pm", "artifact")
        self.assertEqual(d.action, GateAction.RETRY)
        self.assertEqual(d.feedback, "make it better")

    def test_backtrack_picks_target(self) -> None:
        d = _hitl("guided", ["b", "pm"]).gate("architect", "x", prior_agents=["pm"])
        self.assertEqual(d.action, GateAction.BACKTRACK)
        self.assertEqual(d.target, "pm")

    def test_exit(self) -> None:
        d = _hitl("guided", ["e"]).gate("pm", "x")
        self.assertEqual(d.action, GateAction.EXIT)

    def test_request_permission(self) -> None:
        self.assertTrue(_hitl("guided", ["y"]).request_permission("install", "pip install x"))
        self.assertFalse(_hitl("guided", ["n"]).request_permission("install", "pip install x"))
        # auto mode cannot ask -> denies by default
        self.assertFalse(HITL(mode="auto").request_permission("install", "pip install x"))


if __name__ == "__main__":
    unittest.main()
