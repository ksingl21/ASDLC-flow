"""Triage agent — scopes the request and picks the minimal safe pipeline."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from ..envelope import MessageEnvelope, Status
from ..llm_client import complete

# request_type -> ordered list of producer agents the orchestrator should run.
# (Context is always gathered separately; it is not a gated producer.)
ROUTES: dict[str, list[str]] = {
    "patch": ["developer", "tester"],
    "backend_feature": ["pm", "architect", "developer", "tester"],
    "frontend_feature": ["pm", "architect", "uiux_designer", "developer", "tester"],
    "full": ["pm", "architect", "uiux_designer", "developer", "tester"],
}

SYSTEM_PROMPT = """You are the Triage agent for a multi-agent software pipeline.

Classify the incoming request into exactly one category so the orchestrator can
run the minimal safe pipeline:

- "patch": a small bug fix or local change to existing code. No new product
  surface. (Pipeline: Developer -> Tester.)
- "backend_feature": a new backend/server/API/data feature with no user-facing
  UI. (Pipeline: PM -> Architect -> Developer -> Tester.)
- "frontend_feature": a feature that includes a user-facing UI.
  (Pipeline: PM -> Architect -> UI/UX -> Developer -> Tester.)
- "full": a large or ambiguous product feature that warrants the complete
  pipeline with every checkpoint.

Consider the repo context if provided. When in doubt, prefer the more thorough
category.

Return your reasoning, then ONLY a JSON object on the LAST LINE:
{"request_type": "patch|backend_feature|frontend_feature|full", "summary": "one line"}"""


class TriageAgent:
    name = "triage"

    def __init__(self, model: str, artifacts_dir: Path, temperature: float = 0.0):
        self.model = model
        self.artifacts_dir = artifacts_dir
        self.temperature = temperature

    def run(self, feature_request: str, repo_map: str = "") -> MessageEnvelope:
        user = f"# Feature Request\n{feature_request}\n"
        if repo_map:
            user += f"\n# Repo Context (summary)\n{repo_map[:6000]}\n"
        user += "\nClassify this request."

        result = complete(
            model=self.model, system=SYSTEM_PROMPT, user=user,
            temperature=self.temperature,
        )

        parsed = self._parse(result.text)
        request_type = parsed.get("request_type", "full")
        if request_type not in ROUTES:
            request_type = "full"

        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        (self.artifacts_dir / "triage.md").write_text(result.text)

        return MessageEnvelope(
            agent=self.name,
            status=Status.PASS,
            artifact_path=self.artifacts_dir / "triage.md",
            request_type=request_type,
            pipeline_route=list(ROUTES[request_type]),
            cost_usd=result.cost_usd,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

    @staticmethod
    def _parse(text: str) -> dict:
        for candidate in reversed(re.findall(r"\{[^{}]*\"request_type\"[^{}]*\}", text, re.DOTALL)):
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue
        # Fail closed to the most thorough pipeline.
        return {"request_type": "full", "summary": "triage parse failure; defaulting to full"}
