from __future__ import annotations

from pathlib import Path

from ..config import AgentConfig
from ..envelope import MessageEnvelope
from .base import ProducerAgent

SYSTEM_PROMPT = """You are a senior Solution Architect.

Read the PRD and produce architecture.md with these sections:

1. **Overview** — one paragraph describing the solution approach.
2. **Components** — bullet list of services, modules, or libraries to build/modify.
3. **Data Model** — entities, fields, relationships. SQL-like or JSON schema is fine.
4. **APIs / Interfaces** — endpoints, function signatures, message shapes.
5. **External Dependencies** — third-party services, libraries, APIs.
6. **Cross-cutting Concerns** — auth, logging, error handling, rate limiting.
7. **Frontend?** — answer YES or NO with one sentence justification.
   This determines whether the UI/UX Designer runs next.

Match the PRD exactly. Do not invent requirements. If the PRD is incomplete,
note the gap in a final "Gaps Found in PRD" section rather than papering over it.
Prefer the simplest design that satisfies the acceptance criteria."""


class ArchitectAgent(ProducerAgent):
    name = "architect"
    artifact_filename = "architecture.md"
    system_prompt = SYSTEM_PROMPT

    def run(self, feature_request, prior_artifacts, retry_feedback=None) -> MessageEnvelope:
        envelope = super().run(feature_request, prior_artifacts, retry_feedback)
        # Parse the Frontend section out of the artifact
        if envelope.artifact_path:
            text = envelope.artifact_path.read_text().lower()
            envelope.has_frontend = self._detect_frontend(text)
        return envelope

    @staticmethod
    def _detect_frontend(text: str) -> bool:
        # Look for the "Frontend?" line and the first YES/NO after it.
        anchor = text.find("frontend?")
        if anchor == -1:
            return False
        window = text[anchor : anchor + 200]
        if "yes" in window and "no" not in window.split("yes")[0]:
            return True
        return False
