"""Walking-skeleton orchestrator.

Sequential pipeline:
    PM -> Architect -> [UIUX if frontend] -> Developer -> Tester -> E2E Judge

A step-Judge runs after each producer. On Judge FAIL, the responsible agent
retries (limited by config). E2E Judge can route back to a single agent for one
e2e retry; further failures escalate to the user.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from rich.console import Console

from .agents import (
    ArchitectAgent,
    DeveloperAgent,
    JudgeAgent,
    PMAgent,
    TesterAgent,
    UIUXDesignerAgent,
)
from .agents.base import ProducerAgent
from .config import Config
from .envelope import MessageEnvelope, Status

console = Console()


@dataclass
class RunState:
    run_id: str
    feature_request: str
    artifacts: dict[str, str] = field(default_factory=dict)  # label -> content
    envelopes: list[MessageEnvelope] = field(default_factory=list)
    total_cost_usd: float = 0.0
    artifacts_dir: Path = Path(".")

    def record(self, envelope: MessageEnvelope, label: Optional[str] = None,
               content: Optional[str] = None) -> None:
        self.envelopes.append(envelope)
        self.total_cost_usd += envelope.cost_usd
        if label and content is not None:
            self.artifacts[label] = content


def _new_run_id(feature_request: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in feature_request.lower())[:40].strip("-") or "run"
    return f"{int(time.time())}_{slug}_{uuid.uuid4().hex[:6]}"


def _read(path: Path) -> str:
    return path.read_text() if path.exists() else ""


def _step_label(agent_name: str) -> str:
    return {
        "pm": "PRD",
        "architect": "Architecture",
        "uiux_designer": "Design Spec",
        "developer": "Implementation",
        "tester": "Test Plan",
    }.get(agent_name, agent_name)


def _check_budget(state: RunState, cfg: Config) -> None:
    if state.total_cost_usd >= cfg.budget.max_usd_per_run:
        raise RuntimeError(
            f"Budget exhausted: ${state.total_cost_usd:.2f} >= ${cfg.budget.max_usd_per_run:.2f}"
        )


def _max_retries(agent_name: str, judge_cfg) -> int:
    return judge_cfg.dev_step_retries if agent_name == "developer" else judge_cfg.step_retries


def _finish_run(state: RunState, runs_root: Path) -> RunState:
    """Persist the run summary and print the final run details."""
    (runs_root / "meta.json").write_text(json.dumps({
        "run_id": state.run_id,
        "feature_request": state.feature_request,
        "total_cost_usd": round(state.total_cost_usd, 4),
        "envelopes": [env.model_dump(mode="json") for env in state.envelopes],
    }, indent=2, default=str))

    console.rule("[bold]Run complete[/]")
    console.print(f"Total cost: [bold]${state.total_cost_usd:.4f}[/]")
    console.print(f"Artifacts:  {state.artifacts_dir}")
    return state


def _run_producer_with_judge(
    *,
    producer: ProducerAgent,
    judge: JudgeAgent,
    state: RunState,
    step_index: int,
    cfg: Config,
) -> MessageEnvelope:
    """Run one producer, then judge it. Retries the producer up to its limit."""
    label = _step_label(producer.name)
    max_retries = _max_retries(producer.name, cfg.agent("judge"))
    retry_feedback: Optional[str] = None
    last_judge: Optional[MessageEnvelope] = None

    for attempt in range(max_retries + 1):
        _check_budget(state, cfg)
        console.print(f"[bold cyan]>>> {producer.name}[/] (attempt {attempt + 1}/{max_retries + 1})")
        produced = producer.run(
            feature_request=state.feature_request,
            prior_artifacts=state.artifacts,
            retry_feedback=retry_feedback,
        )
        produced.retry_count = attempt
        new_content = _read(produced.artifact_path) if produced.artifact_path else ""
        state.record(produced, label=label, content=new_content)

        _check_budget(state, cfg)
        console.print(f"[bold magenta]>>> judge[/] evaluating {producer.name}")
        verdict = judge.step(
            step_name=producer.name,
            prior_artifacts={k: v for k, v in state.artifacts.items() if k != label},
            new_artifact=new_content,
            step_index=step_index,
        )
        state.record(verdict)
        last_judge = verdict

        if verdict.is_pass():
            console.print(f"[green]✓ judge PASS: {producer.name}[/]")
            # Surface architect's frontend flag back up to the caller.
            produced.has_frontend = produced.has_frontend
            return produced

        console.print(f"[yellow]✗ judge FAIL: {producer.name}[/]")
        for issue in verdict.issues:
            console.print(f"    - {issue}")
        retry_feedback = "\n".join(f"- {i}" for i in verdict.issues)

    console.print(f"[red]judge kept failing {producer.name} after {max_retries + 1} attempts[/]")
    assert last_judge is not None
    last_judge.needs_human = True
    return last_judge


def run_pipeline(feature_request: str, cfg: Config) -> RunState:
    run_id = _new_run_id(feature_request)
    runs_root = cfg.project_root / ".agents" / "runs" / run_id
    artifacts_dir = runs_root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    state = RunState(run_id=run_id, feature_request=feature_request, artifacts_dir=artifacts_dir)

    # Update the "latest" symlink so `.agents/artifacts/` always points to the
    # most recent run. Best-effort: if symlinks aren't supported, skip silently.
    latest = cfg.project_root / ".agents" / "artifacts"
    try:
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        latest.symlink_to(artifacts_dir.resolve())
    except (OSError, NotImplementedError):
        pass

    console.rule(f"[bold]Run {run_id}[/]")
    console.print(f"[dim]Feature:[/] {feature_request}")
    console.print(f"[dim]Workspace:[/] {runs_root}")

    universal_checklist = _read(cfg.project_root / cfg.universal_checklist_file)
    business_rules = _read(cfg.project_root / cfg.business_rules_file)
    judge = JudgeAgent(
        cfg=cfg.agent("judge"),
        artifacts_dir=artifacts_dir,
        universal_checklist=universal_checklist,
        business_rules=business_rules,
    )

    # 1. PM
    pm = PMAgent(cfg.agent("pm"), artifacts_dir)
    pm_env = _run_producer_with_judge(
        producer=pm, judge=judge, state=state, step_index=1, cfg=cfg
    )
    if pm_env.needs_human:
        return _finish_run(state, runs_root)

    # 2. Architect
    architect = ArchitectAgent(cfg.agent("architect"), artifacts_dir)
    arch_env = _run_producer_with_judge(
        producer=architect, judge=judge, state=state, step_index=2, cfg=cfg
    )
    if arch_env.needs_human:
        return _finish_run(state, runs_root)

    # 3. UI/UX (conditional)
    uiux_cfg = cfg.agent("uiux_designer")
    has_frontend = bool(arch_env.has_frontend)
    uiux_enabled = uiux_cfg.enabled or "auto"
    should_run_uiux = uiux_enabled == "always" or (uiux_enabled == "auto" and has_frontend)
    if should_run_uiux:
        uiux = UIUXDesignerAgent(uiux_cfg, artifacts_dir)
        uiux_env = _run_producer_with_judge(
            producer=uiux, judge=judge, state=state, step_index=3, cfg=cfg
        )
        if uiux_env.needs_human:
            return _finish_run(state, runs_root)
    else:
        console.print("[dim]Skipping UI/UX (no frontend detected)[/]")

    # 4. Developer
    developer = DeveloperAgent(cfg.agent("developer"), artifacts_dir)
    developer_env = _run_producer_with_judge(
        producer=developer, judge=judge, state=state, step_index=4, cfg=cfg
    )
    if developer_env.needs_human:
        return _finish_run(state, runs_root)

    # 5. Tester
    tester = TesterAgent(cfg.agent("tester"), artifacts_dir)
    tester_env = _run_producer_with_judge(
        producer=tester, judge=judge, state=state, step_index=5, cfg=cfg
    )
    if tester_env.needs_human:
        return _finish_run(state, runs_root)

    # 6. E2E Judge (with one retry, routing back to specific agent)
    e2e_attempts = 0
    while True:
        _check_budget(state, cfg)
        console.rule("[bold magenta]E2E Judge[/]")
        e2e = judge.e2e(state.artifacts)
        state.record(e2e)
        if e2e.is_pass():
            console.print("[green]✓ E2E PASS[/]")
            break
        console.print("[yellow]✗ E2E FAIL[/]")
        for issue in e2e.issues:
            console.print(f"    - {issue}")
        if e2e_attempts >= cfg.loop.max_e2e_retries or not e2e.retry_target:
            e2e.needs_human = True
            console.print("[red]E2E retries exhausted — needs human review[/]")
            break
        # Re-run the named agent (and downstream agents) once.
        e2e_attempts += 1
        console.print(f"[yellow]Re-running {e2e.retry_target} per E2E feedback[/]")
        _rerun_from(e2e.retry_target, e2e.issues, state, cfg, judge, artifacts_dir)

    return _finish_run(state, runs_root)


def _rerun_from(
    agent_name: str,
    e2e_issues: list[str],
    state: RunState,
    cfg: Config,
    judge: JudgeAgent,
    artifacts_dir: Path,
) -> None:
    """Re-run the named agent (and every producer after it) with e2e feedback."""
    order: list[tuple[str, ProducerAgent, int]] = [
        ("pm", PMAgent(cfg.agent("pm"), artifacts_dir), 1),
        ("architect", ArchitectAgent(cfg.agent("architect"), artifacts_dir), 2),
    ]
    if (cfg.project_root / cfg.artifacts_dir / "design_spec.md").exists():
        order.append(("uiux_designer", UIUXDesignerAgent(cfg.agent("uiux_designer"), artifacts_dir), 3))
    order.append(("developer", DeveloperAgent(cfg.agent("developer"), artifacts_dir), 4))
    order.append(("tester", TesterAgent(cfg.agent("tester"), artifacts_dir), 5))

    start_idx = next((i for i, (n, _, _) in enumerate(order) if n == agent_name), None)
    if start_idx is None:
        console.print(f"[red]Unknown retry_target '{agent_name}' — skipping[/]")
        return

    # Drop downstream artifacts so the re-running agents start clean for the
    # affected steps.
    for label in [_step_label(n) for n, _, _ in order[start_idx:]]:
        state.artifacts.pop(label, None)

    feedback_summary = "E2E Judge identified these issues:\n" + "\n".join(f"- {i}" for i in e2e_issues)
    state.feature_request = state.feature_request + "\n\n" + feedback_summary

    for _, producer, idx in order[start_idx:]:
        _run_producer_with_judge(producer=producer, judge=judge, state=state, step_index=idx, cfg=cfg)
