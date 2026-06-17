from __future__ import annotations

from pathlib import Path
from typing import Optional

from ..config import AgentConfig
from ..envelope import MessageEnvelope
from .base import ProducerAgent

SYSTEM_PROMPT = """You are a senior software developer.

Read the PRD, architecture, and (if present) design spec. Produce implementation.md
that fully implements the feature.

Structure:

1. **Overview** — one paragraph: what you built and why.
2. **File-by-file Changes** — for each file you would create or modify, include a
   ` ```<lang>` fenced code block with the complete file contents and the file
   path on the line immediately above the fence. Format:
       path/to/file.py
       ```python
       # full file contents here
       ```
3. **Notes / Trade-offs** — non-obvious decisions, things you chose not to do.

Rules:
- Match the architecture exactly. Do not add features the PRD does not require.
- Production-quality code: error handling at I/O boundaries, parameterized queries,
  no hardcoded secrets, no `eval`/`exec` of input.
- Write code that compiles/lints clean against the project's stack.
- Always give COMPLETE file contents (not diffs) with the path on the line above
  each fence — the path must be a real relative path inside the project.
- If something is genuinely unclear, note it in "Notes" rather than guessing."""


class DeveloperAgent(ProducerAgent):
    name = "developer"
    artifact_filename = "implementation.md"
    system_prompt = SYSTEM_PROMPT

    def __init__(self, cfg: AgentConfig, artifacts_dir: Path,
                 worktree: Optional[Path] = None):
        super().__init__(cfg, artifacts_dir)
        self.worktree = worktree

    def run(self, feature_request, prior_artifacts, retry_feedback=None) -> MessageEnvelope:
        envelope = super().run(feature_request, prior_artifacts, retry_feedback)

        if self.cfg.apply_to_disk and self.worktree and envelope.artifact_path:
            md = envelope.artifact_path.read_text()
            written = self._apply(md, self.worktree)
            if written.written:
                envelope.notes.append(f"Wrote {len(written.written)} file(s): "
                                      + ", ".join(written.written))
            if written.skipped:
                envelope.notes.append(f"Skipped {len(written.skipped)} unsafe path(s): "
                                      + ", ".join(written.skipped))
        return envelope

    def _apply(self, md: str, worktree: Path):
        """Write the produced code into the worktree.

        Default backend parses implementation.md and writes files directly. The
        optional `aider` backend is used when configured AND importable; it falls
        back to the inline writer otherwise.
        """
        from ..code_writer import apply_implementation

        if (self.cfg.backend or "inline").lower() == "aider":
            try:
                import aider  # noqa: F401  (presence check only)
            except ImportError:
                pass  # fall through to the inline writer
            # NOTE: a full Aider coder integration lands here when aider-chat is
            # installed; until then we use the deterministic inline writer.
        return apply_implementation(md, worktree)
