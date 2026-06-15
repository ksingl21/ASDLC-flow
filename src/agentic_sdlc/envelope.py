"""MessageEnvelope: structured handoff between agents.

Every agent (including the Judge) returns one of these. The orchestrator reads
`status` and `retry_target` to decide what runs next.
"""
from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field


class Status(str, Enum):
    PASS = "pass"
    WARN = "warn"          # minor issues; proceed but surface to the human
    FAIL = "fail"
    NEEDS_HUMAN = "needs_human"


class JudgeMode(str, Enum):
    STEP = "step"
    E2E = "e2e"


class PermissionRequest(BaseModel):
    """Raised by the Tester when it needs a non-allowlisted command/install."""
    reason: str
    command: str


class MessageEnvelope(BaseModel):
    """Returned by every agent invocation."""

    agent: str
    status: Status = Status.PASS
    artifact_path: Optional[Path] = None

    # Routing
    next_agent: Optional[str] = None       # producer agents may suggest the next step
    retry_target: Optional[str] = None     # judge sets this on FAIL
    retry_count: int = 0

    # Triage routing
    request_type: Optional[str] = None     # patch | backend_feature | frontend_feature | full
    pipeline_route: list[str] = Field(default_factory=list)  # ordered producer agent names

    # Findings (used by judge; producers may also list known limitations)
    issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    # Flags
    has_frontend: Optional[bool] = None    # architect sets this
    needs_human: bool = False

    # Tester escalation
    permission_request: Optional[PermissionRequest] = None

    # Judge-specific
    mode: Optional[JudgeMode] = None
    step_evaluated: Optional[str] = None

    # Cost tracking
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def is_pass(self) -> bool:
        # WARN is a soft pass: the pipeline proceeds but the human is notified.
        return self.status in (Status.PASS, Status.WARN)

    def is_warn(self) -> bool:
        return self.status == Status.WARN

    def is_fail(self) -> bool:
        return self.status == Status.FAIL
