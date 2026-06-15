"""Judge agent — two-pass quality gate with a PRD-derived + universal checklist.

Pass 1  (Checklist Extraction): derive a concrete, PRD-specific checklist once,
        the first time a PRD is available. Cached for the rest of the run.
Pass 1b (Universal Checklist):  the standing checklist, always applied.
Pass 2  (Atomic Verification):  judge the new artifact against both checklists,
        returning pass / warn / fail.

The `step`, `e2e`, `_parse_verdict`, and `_format_user` interfaces are unchanged
from Phase 1a so existing callers and tests keep working; extraction is lazy and
internal to `step`/`e2e`.
"""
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


CHECKLIST_EXTRACTION_PROMPT = """You are extracting an objective verification checklist from a PRD.

Read the PRD and the project business rules. Produce a list of concrete,
atomic, individually-verifiable checklist items that any later artifact
(architecture, code, tests) must satisfy. Each item is one short sentence,
phrased so it can be marked pass/fail by inspection.

# Project Business Rules
{business_rules}

Return ONLY a JSON array of strings on the LAST LINE, preceded by brief reasoning:
["item 1", "item 2", ...]"""


STEP_SYSTEM_PROMPT = """You are an impartial senior engineer acting as Judge.

Read the prior artifacts and the new artifact from the {step_name} agent. Decide
whether the new artifact is acceptable given everything that came before.

Apply this rubric for this step:
{rubric}

Verify the new artifact against EACH item of the two checklists below, one at a
time. Do not hallucinate a pass — if an item cannot be confirmed from the
artifact, it fails.

# PRD-derived Checklist
{prd_checklist}

# Universal Checklist
{universal_checklist}

# Project Business Rules
{business_rules}

Return ONLY a JSON object on the LAST LINE of your response, preceded by your
reasoning in markdown. Format:

```
<your reasoning here>

{{"status": "pass" | "warn" | "fail", "issues": ["..."], "warnings": ["..."], "summary": "one-line verdict"}}
```

- `fail`: a real violation of the rubric or a checklist item. Be specific in `issues`.
- `warn`: only minor/stylistic issues; the pipeline proceeds but a human is told.
- `pass`: every applicable checklist item is satisfied.
- Judge on real violations, not preferences. `summary` is one short sentence."""


E2E_SYSTEM_PROMPT = """You are an impartial senior engineer acting as Judge.

You are doing the FINAL end-to-end review. Read ALL artifacts from the pipeline
and check whether they are mutually consistent and whether the original feature
request is fully delivered.

Look for:
- Architecture diverging from the PRD
- Implementation missing requirements the architecture promised
- Tests not covering features that were implemented
- Design referencing components the developer did not build
- Any PRD-derived or universal checklist item violated end-to-end

# PRD-derived Checklist
{prd_checklist}

# Universal Checklist
{universal_checklist}

# Project Business Rules
{business_rules}

Return ONLY a JSON object on the LAST LINE of your response, preceded by your
reasoning. Format:

```
<your reasoning>

{{"status": "pass" | "warn" | "fail", "issues": ["..."], "warnings": ["..."], "retry_target": "pm|architect|uiux_designer|developer|tester|null", "summary": "one-line verdict"}}
```

If `status` is `pass` or `warn`, set `retry_target` to null. If `fail`, name the
SPECIFIC agent whose output needs revision."""


class JudgeAgent:
    name = "judge"

    def __init__(self, cfg: AgentConfig, artifacts_dir: Path,
                 universal_checklist: str, business_rules: str):
        self.cfg = cfg
        self.artifacts_dir = artifacts_dir
        self.universal_checklist = universal_checklist
        self.business_rules = business_rules
        self.prd_checklist: Optional[list[str]] = None  # cached after Pass 1

    # --- Pass 1: checklist extraction (lazy, once) ------------------------
    def _ensure_checklist(self, prd_text: str) -> float:
        """Extract the PRD-derived checklist once. Returns the LLM cost incurred."""
        if self.prd_checklist is not None or not prd_text.strip():
            return 0.0
        system = CHECKLIST_EXTRACTION_PROMPT.format(
            business_rules=self.business_rules or "(none)"
        )
        result = complete(model=self.cfg.model, system=system,
                          user=f"# PRD\n{prd_text}", temperature=self.cfg.temperature)
        self.prd_checklist = self._parse_checklist(result.text)
        (self.artifacts_dir / "judge_checklist.json").write_text(
            json.dumps(self.prd_checklist, indent=2)
        )
        return result.cost_usd

    def _checklist_text(self) -> str:
        if not self.prd_checklist:
            return "(no PRD-derived checklist available)"
        return "\n".join(f"- {item}" for item in self.prd_checklist)

    # --- Pass 2: per-step verification ------------------------------------
    def step(self, step_name: str, prior_artifacts: dict[str, str],
             new_artifact: str, step_index: int) -> MessageEnvelope:
        prd_text = self._find_prd(prior_artifacts, step_name, new_artifact)
        extraction_cost = self._ensure_checklist(prd_text)

        rubric = STEP_RUBRIC.get(step_name, "Verify the artifact is correct and complete.")
        system = STEP_SYSTEM_PROMPT.format(
            step_name=step_name,
            rubric=rubric,
            prd_checklist=self._checklist_text(),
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
        status = self._status(parsed)
        return MessageEnvelope(
            agent=self.name,
            mode=JudgeMode.STEP,
            step_evaluated=step_name,
            status=status,
            artifact_path=verdict_path,
            issues=parsed.get("issues", []),
            warnings=parsed.get("warnings", []),
            retry_target=step_name if status == Status.FAIL else None,
            cost_usd=result.cost_usd + extraction_cost,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

    def e2e(self, all_artifacts: dict[str, str]) -> MessageEnvelope:
        extraction_cost = self._ensure_checklist(all_artifacts.get("PRD", ""))
        system = E2E_SYSTEM_PROMPT.format(
            prd_checklist=self._checklist_text(),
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
        status = self._status(parsed)
        retry_target = parsed.get("retry_target") if status == Status.FAIL else None
        if retry_target in (None, "null", ""):
            retry_target = None
        return MessageEnvelope(
            agent=self.name,
            mode=JudgeMode.E2E,
            status=status,
            artifact_path=verdict_path,
            issues=parsed.get("issues", []),
            warnings=parsed.get("warnings", []),
            retry_target=retry_target,
            cost_usd=result.cost_usd + extraction_cost,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
        )

    # --- helpers ----------------------------------------------------------
    @staticmethod
    def _status(parsed: dict) -> Status:
        raw = (parsed.get("status") or "").lower()
        if raw == "pass":
            return Status.PASS
        if raw == "warn":
            return Status.WARN
        return Status.FAIL

    @staticmethod
    def _find_prd(prior: dict[str, str], step_name: str, new_artifact: str) -> str:
        if step_name == "pm":
            return new_artifact
        return prior.get("PRD", "")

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
        candidates = re.findall(r"\{[^{}]*\"status\"\s*:[^{}]*\}", text, re.DOTALL)
        for candidate in reversed(candidates):
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                continue
        try:
            return json.loads(text.strip().splitlines()[-1])
        except Exception:
            return {"status": "fail", "issues": ["Judge response could not be parsed as JSON"],
                    "summary": "parse failure"}

    @staticmethod
    def _parse_checklist(text: str) -> list[str]:
        """Extract the trailing JSON array of checklist items."""
        for candidate in reversed(re.findall(r"\[[^\[\]]*\]", text, re.DOTALL)):
            try:
                items = json.loads(candidate)
                if isinstance(items, list) and all(isinstance(i, str) for i in items):
                    return items
            except json.JSONDecodeError:
                continue
        return []
