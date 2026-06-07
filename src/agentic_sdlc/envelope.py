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
    FAIL = "fail"
    NEEDS_HUMAN = "needs_human"


class JudgeMode(str, Enum):
    STEP = "step"
    E2E = "e2e"


class MessageEnvelope(BaseModel):
    """Returned by every agent invocation."""

    agent: str
    status: Status = Status.PASS
    artifact_path: Optional[Path] = None

    # Routing
    next_agent: Optional[str] = None       # producer agents may suggest the next step
    retry_target: Optional[str] = None     # judge sets this on FAIL
    retry_count: int = 0

    # Findings (used by judge; producers may also list known limitations)
    issues: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    # Flags
    has_frontend: Optional[bool] = None    # architect sets this
    needs_human: bool = False

    # Judge-specific
    mode: Optional[JudgeMode] = None
    step_evaluated: Optional[str] = None

    # Cost tracking
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0

    def is_pass(self) -> bool:
        return self.status == Status.PASS

    def is_fail(self) -> bool:
        return self.status == Status.FAIL
