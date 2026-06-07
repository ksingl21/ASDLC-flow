"""Producer-agent base.

Each producer agent (PM, Architect, Designer, Developer, Tester) inherits from
this. The Judge has its own structure in `judge.py` because it returns verdicts,
not artifacts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from ..config import AgentConfig
from ..envelope import MessageEnvelope, Status
from ..llm_client import complete


class ProducerAgent:
    name: str = "producer"
    artifact_filename: str = "output.md"
    system_prompt: str = ""

    def __init__(self, cfg: AgentConfig, artifacts_dir: Path):
        self.cfg = cfg
        self.artifacts_dir = artifacts_dir

    def build_user_prompt(self, feature_request: str, prior_artifacts: dict[str, str]) -> str:
        """Subclasses may override to format prior artifacts differently."""
        parts = [f"# Feature Request\n{feature_request}\n"]
        for label, content in prior_artifacts.items():
            parts.append(f"# {label}\n{content}\n")
        parts.append(f"Produce the {self.artifact_filename} as specified by your system prompt.")
        return "\n---\n".join(parts)

    def run(
        self,
        feature_request: str,
        prior_artifacts: dict[str, str],
        retry_feedback: Optional[str] = None,
    ) -> MessageEnvelope:
        user_prompt = self.build_user_prompt(feature_request, prior_artifacts)
        if retry_feedback:
            user_prompt += (
                f"\n\n# Previous Attempt Was Rejected by the Judge\n"
                f"Address every issue below in your new output:\n{retry_feedback}\n"
            )

        result = complete(
            model=self.cfg.model,
            system=self.system_prompt,
            user=user_prompt,
            temperature=self.cfg.temperature,
            fallback_model=self.cfg.fallback_model,
        )

        artifact_path = self.artifacts_dir / self.artifact_filename
        artifact_path.parent.mkdir(parents=True, exist_ok=True)
        artifact_path.write_text(result.text)

        return MessageEnvelope(
            agent=self.name,
            status=Status.PASS,
            artifact_path=artifact_path,
            cost_usd=result.cost_usd,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )
