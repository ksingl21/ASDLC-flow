"""Judge agent — single-pass for Phase 1a, two-pass + universal checklist in Phase 1b."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from ..config import AgentConfig
from ..envelope import JudgeMode, MessageEnvelope, Status
from ..llm_client import complete


STEP_RUBRIC = {
    "pm": "PRD is clear, testable, no contradictions. Acceptance criteria exist and are verifiable.",
    "architect": "Architecture implements every PRD requirement. No over- or under-engineering. Data model and APIs are explicit.",
    "uiux_designer": "Design matches PRD user stories. Component hierarchy matches architecture. Accessibility addressed.",
    "developer": "Code matches architecture and PRD. No security issues (injection, secrets, eval). Errors handled at I/O boundaries.",
    "tester": "Every PRD acceptance criterion has at least one test. Edge cases and negative cases covered. Tests are runnable.",
}


STEP_SYSTEM_PROMPT = """You are an impartial senior engineer acting as Judge.

Read the prior artifacts and the new artifact from the {step_name} agent. Decide
whether the new artifact is acceptable given everything that came before.

Apply this rubric for this step:
{rubric}

ALSO apply the universal checklist (security, reliability, performance,
accessibility-if-frontend, maintainability) — included below.

# Universal Checklist
{universal_checklist}

# Project Business Rules
{business_rules}

Return ONLY a JSON object on the LAST LINE of your response, preceded by your
reasoning in markdown. Format:

```
<your reasoning here>

{{"status": "pass" | "fail", "issues": ["..."], "summary": "one-line verdict"}}
```

- `status: "fail"` means the responsible agent must retry. Be specific in `issues`.
- Only fail on real violations of the rubric or checklists — not stylistic preferences.
- `summary` is one short sentence the human will see in the run log."""


E2E_SYSTEM_PROMPT = """You are an impartial senior engineer acting as Judge.

You are doing the FINAL end-to-end review. Read ALL artifacts from the pipeline
and check whether they are mutually consistent and whether the original feature
request is fully delivered.

Look for:
- Architecture diverging from the PRD
- Implementation missing requirements the architecture promised
- Tests not covering features that were implemented
- Design referencing components the developer did not build
- Anything in the universal checklist or business rules violated end-to-end

# Universal Checklist
{universal_checklist}

# Project Business Rules
{business_rules}

Return ONLY a JSON object on the LAST LINE of your response, preceded by your
reasoning. Format:

```
<your reasoning>

{{"status": "pass" | "fail", "issues": ["..."], "retry_target": "pm|architect|uiux_designer|developer|tester|null", "summary": "one-line verdict"}}
```

If `status` is `pass`, set `retry_target` to null. If `fail`, name the SPECIFIC
agent whose output needs revision."""


class JudgeAgent:
    name = "judge"

    def __init__(self, cfg: AgentConfig, artifacts_dir: Path,
                 universal_checklist: str, business_rules: str):
        self.cfg = cfg
        self.artifacts_dir = artifacts_dir
        self.universal_checklist = universal_checklist
        self.business_rules = business_rules

    def step(self, step_name: str, prior_artifacts: dict[str, str],
             new_artifact: str, step_index: int) -> MessageEnvelope:
        rubric = STEP_RUBRIC.get(step_name, "Verify the artifact is correct and complete.")
        system = STEP_SYSTEM_PROMPT.format(
            step_name=step_name,
            rubric=rubric,
            universal_checklist=self.universal_checklist or "(none)",
            business_rules=self.business_rules or "(none)",
        )
        user = self._format_user(prior_artifacts, step_name, new_artifact)
        result = complete(model=self.cfg.model, system=system, user=user,
                          temperature=self.cfg.temperature)

        verdict_path = self.artifacts_dir / f"judge_step_{step_index}_{step_name}.md"
        verdict_path.parent.mkdir(parents=True, exist_ok=True)
        verdict_path.write_text(result.text)

        parsed = self._parse_verdict(result.text)
        status = Status.PASS if parsed.get("status") == "pass" else Status.FAIL
        return MessageEnvelope(
            agent=self.name,
            mode=JudgeMode.STEP,
            step_evaluated=step_name,
            status=status,
            artifact_path=verdict_path,
            issues=parsed.get("issues", []),
            retry_target=step_name if status == Status.FAIL else None,
            cost_usd=result.cost_usd,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

    def e2e(self, all_artifacts: dict[str, str]) -> MessageEnvelope:
        system = E2E_SYSTEM_PROMPT.format(
            universal_checklist=self.universal_checklist or "(none)",
            business_rules=self.business_rules or "(none)",
        )
        user = "\n\n".join(
            f"# {label}\n{content}" for label, content in all_artifacts.items()
        )
        result = complete(model=self.cfg.model, system=system, user=user,
                          temperature=self.cfg.temperature)

        verdict_path = self.artifacts_dir / "judge_e2e.md"
        verdict_path.write_text(result.text)

        parsed = self._parse_verdict(result.text)
        status = Status.PASS if parsed.get("status") == "pass" else Status.FAIL
        retry_target = parsed.get("retry_target") if status == Status.FAIL else None
        if retry_target in (None, "null", ""):
            retry_target = None
        return MessageEnvelope(
            agent=self.name,
            mode=JudgeMode.E2E,
            status=status,
            artifact_path=verdict_path,
            issues=parsed.get("issues", []),
            retry_target=retry_target,
            cost_usd=result.cost_usd,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

    @staticmethod
    def _format_user(prior: dict[str, str], step_name: str, new: str) -> str:
        sections = []
        for label, content in prior.items():
            sections.append(f"# Prior Artifact: {label}\n{content}")
        sections.append(f"# NEW Artifact from {step_name}\n{new}")
        return "\n\n---\n\n".join(sections)

    @staticmethod
    def _parse_verdict(text: str) -> dict:
        """Extract the trailing JSON object from the Judge's response."""
        # Strip code fences first
        candidates = re.findall(r"\{[^{}]*\"status\"\s*:[^{}]*\}", text, re.DOTALL)
        for candidate in reversed(candidates):
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue
        # Fallback: assume the response IS the JSON
        try:
            return json.loads(text.strip().splitlines()[-1])
        except Exception:
            return {"status": "fail", "issues": ["Judge response could not be parsed as JSON"],
                    "summary": "parse failure"}
