"""Tiered Human-in-the-loop gates.

Modes (configured per run via `--mode`):
  guided   - pause at every agent (+ triage scope + final review)
  assisted - pause at architect, developer, tester (default)
  dry-run  - pause only at the final review
  auto     - never pause interactively; the orchestrator still stops on
             `needs_human` flags and budget limits.

At a gate the human chooses:
  [A]pprove   proceed to the next agent
  [R]etry     send the current artifact back with feedback
  [B]acktrack rewind to an earlier agent
  [E]xit      stop the pipeline (state is saved; resumable)
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from rich.console import Console

# Which producer agents pause for approval, per mode.
_GATE_AGENTS = {
    "guided": {"triage", "pm", "architect", "uiux_designer", "developer", "tester"},
    "assisted": {"architect", "developer", "tester"},
    "dry-run": set(),
    "auto": set(),
}
_GATE_FINAL = {"guided", "dry-run"}


class GateAction(str, Enum):
    APPROVE = "approve"
    RETRY = "retry"
    BACKTRACK = "backtrack"
    EXIT = "exit"


@dataclass
class GateDecision:
    action: GateAction
    feedback: Optional[str] = None   # for RETRY
    target: Optional[str] = None     # for BACKTRACK


class HITL:
    def __init__(
        self,
        mode: str = "assisted",
        console: Optional[Console] = None,
        input_fn: Callable[[str], str] = input,
    ):
        self.mode = mode if mode in _GATE_AGENTS else "assisted"
        self.console = console or Console()
        self.input_fn = input_fn

    # --- policy -----------------------------------------------------------
    def should_gate(self, agent_name: str) -> bool:
        return agent_name in _GATE_AGENTS[self.mode]

    def should_gate_final(self) -> bool:
        return self.mode in _GATE_FINAL

    @property
    def interactive(self) -> bool:
        return self.mode != "auto"

    # --- gates ------------------------------------------------------------
    def gate(
        self,
        agent_name: str,
        artifact_preview: str,
        prior_agents: Optional[list[str]] = None,
    ) -> GateDecision:
        """Show the artifact and ask the human what to do."""
        if not self.interactive:
            return GateDecision(GateAction.APPROVE)

        self.console.rule(f"[bold]Review: {agent_name}[/]")
        preview = artifact_preview if len(artifact_preview) < 4000 else (
            artifact_preview[:4000] + "\n... [truncated]"
        )
        self.console.print(preview)
        self.console.print()

        while True:
            raw = self.input_fn(
                "[A]pprove / [R]etry / [B]acktrack / [E]xit > "
            ).strip().lower()
            if raw in ("a", "approve", ""):
                return GateDecision(GateAction.APPROVE)
            if raw in ("e", "exit"):
                return GateDecision(GateAction.EXIT)
            if raw in ("r", "retry"):
                feedback = self.input_fn("Feedback for the retry: ").strip()
                return GateDecision(GateAction.RETRY, feedback=feedback)
            if raw in ("b", "backtrack"):
                target = self._ask_backtrack_target(prior_agents or [])
                if target:
                    return GateDecision(GateAction.BACKTRACK, target=target)
                continue
            self.console.print("[yellow]Unrecognized. Choose A, R, B, or E.[/]")

    def gate_final(self, summary: str, prior_agents: Optional[list[str]] = None) -> GateDecision:
        if not (self.interactive and self.should_gate_final()):
            return GateDecision(GateAction.APPROVE)
        return self.gate("final review", summary, prior_agents)

    def request_permission(self, reason: str, command: str) -> bool:
        """Tester escalation: ask the human to allow one specific command."""
        if not self.interactive:
            # Cannot ask anyone in auto mode — deny by default (fail safe).
            return False
        self.console.rule("[bold yellow]Permission requested[/]")
        self.console.print(f"Reason:  {reason}")
        self.console.print(f"Command: [cyan]{command}[/]")
        raw = self.input_fn("Allow this once? [y/N] > ").strip().lower()
        return raw in ("y", "yes")

    # --- helpers ----------------------------------------------------------
    def _ask_backtrack_target(self, prior_agents: list[str]) -> Optional[str]:
        if not prior_agents:
            self.console.print("[yellow]No earlier agent to backtrack to.[/]")
            return None
        self.console.print(f"Backtrack to which agent? {', '.join(prior_agents)}")
        raw = self.input_fn("Target agent > ").strip().lower()
        if raw in prior_agents:
            return raw
        self.console.print(f"[yellow]'{raw}' is not an earlier agent.[/]")
        return None
