"""Pipeline orchestrator (Phase 1b).

Drives:  [Triage] -> Context -> route(PM, Architect, [UIUX], Developer, Tester)
         -> E2E Judge, with a step-Judge after every producer.

Phase 1b adds: per-run isolation + lockfile, git scratch-branch isolation with
reset-on-fail and backtracking, tiered HITL gates, triage routing, a budget
controller, secret-redacted workspace context, and sandboxed test execution.
"""
from __future__ import annotations

import json
import shutil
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
    TriageAgent,
    UIUXDesignerAgent,
)
from .agents.base import ProducerAgent
from .budget import BudgetController, BudgetExceeded
from .config import Config
from .context_manager import ContextGatherer
from .envelope import MessageEnvelope
from .git_ops import GitRepo
from .hitl import HITL, GateAction
from .sandbox import CommandPolicy, Decision, make_sandbox

console = Console()

DEFAULT_ROUTE = ["pm", "architect", "uiux_designer", "developer", "tester"]
_STEP_INDEX = {"pm": 1, "architect": 2, "uiux_designer": 3, "developer": 4, "tester": 5}
_STEP_LABELS = {
    "pm": "PRD",
    "architect": "Architecture",
    "uiux_designer": "Design Spec",
    "developer": "Implementation",
    "tester": "Test Plan",
}
_STEP_FILENAMES = {
    "pm": "prd.md", "architect": "architecture.md", "uiux_designer": "design_spec.md",
    "developer": "implementation.md", "tester": "test_plan.md",
}


# --- control-flow signals -------------------------------------------------
class _ExitPipeline(Exception):
    def __init__(self, reason: str):
        self.reason = reason


class _Backtrack(Exception):
    def __init__(self, target: str):
        self.target = target


@dataclass
class RunState:
    run_id: str
    feature_request: str
    artifacts_dir: Path
    runs_root: Path
    artifacts: dict[str, str] = field(default_factory=dict)
    envelopes: list[MessageEnvelope] = field(default_factory=list)
    total_cost_usd: float = 0.0

    request_type: Optional[str] = None
    route: list[str] = field(default_factory=lambda: list(DEFAULT_ROUTE))
    mode: str = "assisted"
    has_frontend: bool = False
    completed_steps: list[str] = field(default_factory=list)

    branch: Optional[str] = None
    base_commit: Optional[str] = None
    step_commits: dict[str, str] = field(default_factory=dict)
    redactions: list[str] = field(default_factory=list)

    status: str = "running"     # running | done | needs_human | exited
    needs_human: bool = False
    backtracks: int = 0

    def record(self, envelope: MessageEnvelope, label: Optional[str] = None,
               content: Optional[str] = None) -> None:
        self.envelopes.append(envelope)
        self.total_cost_usd += envelope.cost_usd
        if label and content is not None:
            self.artifacts[label] = content


# --- small helpers --------------------------------------------------------
def _new_run_id(feature_request: str) -> str:
    slug = "".join(c if c.isalnum() else "-" for c in feature_request.lower())[:40].strip("-") or "run"
    return f"{int(time.time())}_{slug}_{uuid.uuid4().hex[:6]}"


def _read(path: Optional[Path]) -> str:
    return path.read_text() if path and path.exists() else ""


def _step_label(agent_name: str) -> str:
    return _STEP_LABELS.get(agent_name, agent_name)


def _max_retries(agent_name: str, judge_cfg) -> int:
    return judge_cfg.dev_step_retries if agent_name == "developer" else judge_cfg.step_retries


def _account(env: MessageEnvelope, budget: BudgetController) -> None:
    budget.add(env.cost_usd)
    if budget.should_warn():
        console.print(
            f"[yellow]Budget warning: ${budget.spent_usd:.2f} of ${budget.max_usd:.2f} used[/]"
        )


def _build_producers(cfg: Config, artifacts_dir: Path, worktree: Optional[Path]) -> dict[str, ProducerAgent]:
    return {
        "pm": PMAgent(cfg.agent("pm"), artifacts_dir),
        "architect": ArchitectAgent(cfg.agent("architect"), artifacts_dir),
        "uiux_designer": UIUXDesignerAgent(cfg.agent("uiux_designer"), artifacts_dir),
        "developer": DeveloperAgent(cfg.agent("developer"), artifacts_dir, worktree=worktree),
        "tester": TesterAgent(cfg.agent("tester"), artifacts_dir),
    }


def _should_run_uiux(cfg: Config, has_frontend: bool, request_type: Optional[str]) -> bool:
    enabled = cfg.agent("uiux_designer").enabled or "auto"
    if enabled == "never":
        return False
    if enabled == "always":
        return True
    return bool(has_frontend) or request_type == "frontend_feature"


# --- producer + judge with retries ---------------------------------------
def _produce_and_judge(
    *, producer: ProducerAgent, judge: JudgeAgent, state: RunState,
    cfg: Config, budget: BudgetController, retry_feedback: Optional[str] = None,
) -> MessageEnvelope:
    label = _step_label(producer.name)
    max_retries = _max_retries(producer.name, cfg.agent("judge"))
    feedback = retry_feedback
    last_judge: Optional[MessageEnvelope] = None

    for attempt in range(max_retries + 1):
        budget.check()
        console.print(f"[bold cyan]>>> {producer.name}[/] (attempt {attempt + 1}/{max_retries + 1})")
        produced = producer.run(
            feature_request=state.feature_request,
            prior_artifacts=state.artifacts,
            retry_feedback=feedback,
        )
        produced.retry_count = attempt
        new_content = _read(produced.artifact_path)
        state.record(produced, label=label, content=new_content)
        _account(produced, budget)

        budget.check()
        console.print(f"[bold magenta]>>> judge[/] evaluating {producer.name}")
        verdict = judge.step(
            step_name=producer.name,
            prior_artifacts={k: v for k, v in state.artifacts.items() if k != label},
            new_artifact=new_content,
            step_index=_STEP_INDEX.get(producer.name, 0),
        )
        state.record(verdict)
        _account(verdict, budget)
        last_judge = verdict

        if verdict.is_pass():
            tag = "WARN" if verdict.is_warn() else "PASS"
            color = "yellow" if verdict.is_warn() else "green"
            console.print(f"[{color}]✓ judge {tag}: {producer.name}[/]")
            for w in verdict.warnings:
                console.print(f"    [yellow]! {w}[/]")
            return produced

        console.print(f"[yellow]✗ judge FAIL: {producer.name}[/]")
        for issue in verdict.issues:
            console.print(f"    - {issue}")
        feedback = "\n".join(f"- {i}" for i in verdict.issues)

    console.print(f"[red]judge kept failing {producer.name} after {max_retries + 1} attempts[/]")
    assert last_judge is not None
    last_judge.needs_human = True
    return last_judge


# --- one route step, including HITL gate ----------------------------------
def _run_step(
    name: str, *, state: RunState, cfg: Config, judge: JudgeAgent, hitl: HITL,
    budget: BudgetController, git: Optional[GitRepo], producers: dict[str, ProducerAgent],
) -> None:
    if name == "uiux_designer" and not _should_run_uiux(cfg, state.has_frontend, state.request_type):
        console.print("[dim]Skipping UI/UX (no frontend)[/]")
        return

    feedback: Optional[str] = None
    while True:
        produced = _produce_and_judge(
            producer=producers[name], judge=judge, state=state, cfg=cfg,
            budget=budget, retry_feedback=feedback,
        )
        if produced.needs_human:
            state.needs_human = True
            raise _ExitPipeline(reason=f"judge could not pass {name}")

        if name == "architect":
            state.has_frontend = bool(produced.has_frontend)

        _commit_step(git, state, name)

        if not hitl.should_gate(name):
            break
        decision = hitl.gate(name, _read(produced.artifact_path),
                             prior_agents=list(state.completed_steps))
        if decision.action == GateAction.APPROVE:
            break
        if decision.action == GateAction.EXIT:
            raise _ExitPipeline(reason="user exit")
        if decision.action == GateAction.BACKTRACK:
            raise _Backtrack(target=decision.target or name)
        if decision.action == GateAction.RETRY:
            feedback = decision.feedback or "Address the reviewer's concerns."
            continue

    if name not in state.completed_steps:
        state.completed_steps.append(name)


def _commit_step(git: Optional[GitRepo], state: RunState, name: str) -> None:
    if not git:
        return
    sha = git.commit_all(f"agents[{state.run_id}]: {name}")
    state.step_commits[name] = sha or state.step_commits.get(name) or (state.base_commit or "")


# --- backtrack ------------------------------------------------------------
def _do_backtrack(target: str, state: RunState, git: Optional[GitRepo]) -> None:
    if target not in state.route:
        console.print(f"[red]Cannot backtrack to unknown agent '{target}'[/]")
        return
    target_idx = state.route.index(target)
    console.print(f"[yellow]Backtracking to {target}[/]")
    state.backtracks += 1

    _version_artifacts(state)

    # Git: reset to the last approved commit *before* the target step.
    if git and state.branch:
        reset_to = state.base_commit
        for prior in state.route[:target_idx][::-1]:
            if state.step_commits.get(prior):
                reset_to = state.step_commits[prior]
                break
        if reset_to:
            git.reset_hard(reset_to)

    # Invalidate the target step and everything downstream.
    for name in state.route[target_idx:]:
        state.artifacts.pop(_step_label(name), None)
        state.step_commits.pop(name, None)
        filename = _STEP_FILENAMES.get(name)
        if filename:
            artifact = state.artifacts_dir / filename
            if artifact.exists():
                artifact.unlink()
    state.completed_steps = [s for s in state.completed_steps
                             if state.route.index(s) < target_idx]


def _version_artifacts(state: RunState) -> None:
    history = state.runs_root / "history" / f"run_{state.backtracks}"
    if state.artifacts_dir.exists():
        shutil.copytree(state.artifacts_dir, history, dirs_exist_ok=True)


# --- sandboxed test execution ---------------------------------------------
def _detect_test_command(state: RunState, worktree: Optional[Path]) -> Optional[str]:
    plan = state.artifacts.get("Test Plan", "")
    for line in plan.splitlines():
        s = line.strip().strip("`")
        if s.lower().startswith("test command:"):
            return s.split(":", 1)[1].strip()
    if not worktree:
        return None
    if (worktree / "pyproject.toml").exists() or (worktree / "tests").is_dir() \
            or (worktree / "pytest.ini").exists():
        return "python -m pytest -q"
    pkg = worktree / "package.json"
    if pkg.exists() and '"test"' in pkg.read_text(errors="replace"):
        return "npm test"
    return None


def _maybe_run_tests(state: RunState, cfg: Config, hitl: HITL,
                     sandbox, worktree: Optional[Path]) -> None:
    if sandbox is None:
        return
    command = _detect_test_command(state, worktree)
    if not command:
        console.print("[dim]No test command detected — skipping sandbox run[/]")
        return

    policy = CommandPolicy.from_config(cfg.sandbox)
    decision, why = policy.classify(command)
    if decision == Decision.DENY:
        console.print(f"[red]Refusing to run blocked command ({why}): {command}[/]")
        return
    if decision == Decision.NEEDS_PERMISSION:
        if not hitl.request_permission(why, command):
            console.print(f"[yellow]Permission denied — skipping: {command}[/]")
            return

    console.print(f"[bold]>>> sandbox[/] ({sandbox.backend}) running: {command}")
    result = sandbox.run(command)
    report = (
        f"# Test Execution\n\nCommand: `{result.command}`\n"
        f"Backend: {result.backend}\nExit code: {result.exit_code}\n"
        f"Duration: {result.duration_s:.1f}s\n\n## Output\n```\n{result.stdout}\n{result.stderr}\n```\n"
    )
    (state.artifacts_dir / "test_results.md").write_text(report)
    state.artifacts["Test Results"] = report
    console.print(("[green]✓ tests passed[/]" if result.ok
                   else f"[red]✗ tests failed (exit {result.exit_code})[/]"))


# --- E2E judge ------------------------------------------------------------
def _run_e2e(state: RunState, cfg: Config, judge: JudgeAgent, hitl: HITL,
             budget: BudgetController, git: Optional[GitRepo],
             producers: dict[str, ProducerAgent]) -> None:
    attempts = 0
    while True:
        budget.check()
        console.rule("[bold magenta]E2E Judge[/]")
        e2e = judge.e2e(state.artifacts)
        state.record(e2e)
        _account(e2e, budget)

        if e2e.is_pass():
            console.print("[green]✓ E2E PASS[/]")
            decision = hitl.gate_final(
                _read(e2e.artifact_path), prior_agents=list(state.completed_steps))
            if decision.action == GateAction.EXIT:
                raise _ExitPipeline(reason="user exit at final review")
            if decision.action == GateAction.BACKTRACK and decision.target:
                _do_backtrack(decision.target, state, git)
                _replay_route(decision.target, state, cfg, judge, hitl, budget, git, producers)
                attempts += 1
                continue
            return

        console.print("[yellow]✗ E2E FAIL[/]")
        for issue in e2e.issues:
            console.print(f"    - {issue}")
        if attempts >= cfg.loop.max_e2e_retries or not e2e.retry_target:
            e2e.needs_human = True
            state.needs_human = True
            console.print("[red]E2E retries exhausted — needs human review[/]")
            return

        attempts += 1
        console.print(f"[yellow]Re-running {e2e.retry_target} per E2E feedback[/]")
        state.feature_request += "\n\nE2E Judge feedback:\n" + "\n".join(
            f"- {i}" for i in e2e.issues)
        _replay_route(e2e.retry_target, state, cfg, judge, hitl, budget, git, producers)


def _replay_route(start: str, state: RunState, cfg: Config, judge: JudgeAgent,
                  hitl: HITL, budget: BudgetController, git: Optional[GitRepo],
                  producers: dict[str, ProducerAgent]) -> None:
    """Re-run `start` and every downstream agent in the route."""
    if start not in state.route:
        return
    for name in state.route[state.route.index(start):]:
        _run_step(name, state=state, cfg=cfg, judge=judge, hitl=hitl,
                  budget=budget, git=git, producers=producers)


# --- top-level driver -----------------------------------------------------
def _drive(state: RunState, cfg: Config, judge: JudgeAgent, hitl: HITL,
           budget: BudgetController, git: Optional[GitRepo], sandbox,
           producers: dict[str, ProducerAgent], worktree: Optional[Path]) -> None:
    i = 0
    while i < len(state.route):
        name = state.route[i]
        if name in state.completed_steps:   # already done (e.g. resuming a run)
            i += 1
            continue
        try:
            _run_step(name, state=state, cfg=cfg, judge=judge, hitl=hitl,
                      budget=budget, git=git, producers=producers)
        except _Backtrack as bt:
            _do_backtrack(bt.target, state, git)
            i = state.route.index(bt.target)
            continue
        i += 1

    _maybe_run_tests(state, cfg, hitl, sandbox, worktree)
    _run_e2e(state, cfg, judge, hitl, budget, git, producers)


# --- public entry points --------------------------------------------------
def run_pipeline(
    feature_request: str, cfg: Config, *,
    mode: Optional[str] = None, budget_usd: Optional[float] = None,
    hitl: Optional[HITL] = None,
) -> RunState:
    run_id = _new_run_id(feature_request)
    runs_root = cfg.project_root / ".agents" / "runs" / run_id
    artifacts_dir = runs_root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    state = RunState(run_id=run_id, feature_request=feature_request,
                     artifacts_dir=artifacts_dir, runs_root=runs_root)
    state.mode = mode or cfg.hitl.mode

    _update_latest_symlink(cfg, artifacts_dir)
    lock = _acquire_lock(cfg, run_id)

    console.rule(f"[bold]Run {run_id}[/]")
    console.print(f"[dim]Feature:[/] {feature_request}")
    console.print(f"[dim]Mode:[/] {state.mode}   [dim]Workspace:[/] {runs_root}")

    hitl = hitl or HITL(mode=state.mode, console=console)
    budget = BudgetController(
        max_usd=budget_usd or cfg.budget.max_usd_per_run, warn_usd=cfg.budget.warn_usd)
    worktree = cfg.project_root

    # Workspace context (secret-redacted), shared with every agent.
    if cfg.context.enabled:
        gatherer = ContextGatherer(root=worktree, cfg=cfg.context)
        repo_map = gatherer.repo_map()
        if repo_map.strip():
            state.artifacts["Repo Context"] = repo_map
        state.redactions = gatherer.redactions

    # Git isolation: scratch branch off current HEAD.
    git = _setup_git(cfg, worktree, run_id, state)

    judge = JudgeAgent(
        cfg=cfg.agent("judge"), artifacts_dir=artifacts_dir,
        universal_checklist=_read(cfg.project_root / cfg.universal_checklist_file),
        business_rules=_read(cfg.project_root / cfg.business_rules_file),
    )
    producers = _build_producers(cfg, artifacts_dir, worktree)
    sandbox = make_sandbox(cfg.sandbox, worktree) if worktree else None

    try:
        _run_triage(state, cfg, hitl, budget, producers, artifacts_dir)
        _drive(state, cfg, judge, hitl, budget, git, sandbox, producers, worktree)
        if not state.needs_human:
            state.status = "done"
    except _ExitPipeline as exc:
        console.print(f"[yellow]Pipeline stopped: {exc.reason}[/]")
        state.status = "needs_human" if state.needs_human else "exited"
    except BudgetExceeded as exc:
        console.print(f"[red]{exc}[/]")
        state.needs_human = True
        state.status = "needs_human"
    finally:
        _release_lock(lock)

    return _finish_run(state)


def _load_artifacts_from_disk(artifacts_dir: Path) -> dict[str, str]:
    """Reconstruct the label->content artifact map from files on disk (for resume)."""
    artifacts: dict[str, str] = {}
    for name, filename in _STEP_FILENAMES.items():
        path = artifacts_dir / filename
        if path.exists():
            artifacts[_step_label(name)] = path.read_text()
    results = artifacts_dir / "test_results.md"
    if results.exists():
        artifacts["Test Results"] = results.read_text()
    return artifacts


def resume_pipeline(
    run_id: str, cfg: Config, *,
    mode: Optional[str] = None, budget_usd: Optional[float] = None,
    hitl: Optional[HITL] = None, backtrack_to: Optional[str] = None,
) -> RunState:
    """Continue a paused/exited run from its saved meta.json + on-disk artifacts.

    If `backtrack_to` is given, the target step and everything downstream are
    invalidated (artifacts versioned, git reset) before the run continues.
    """
    runs_root = cfg.project_root / ".agents" / "runs" / run_id
    meta_path = runs_root / "meta.json"
    if not meta_path.exists():
        raise FileNotFoundError(f"No run found at {runs_root}")
    meta = json.loads(meta_path.read_text())
    artifacts_dir = runs_root / "artifacts"

    state = RunState(run_id=run_id, feature_request=meta.get("feature_request", ""),
                     artifacts_dir=artifacts_dir, runs_root=runs_root)
    state.mode = mode or meta.get("mode") or cfg.hitl.mode
    state.route = meta.get("route") or list(DEFAULT_ROUTE)
    state.request_type = meta.get("request_type")
    state.completed_steps = list(meta.get("completed_steps", []))
    state.branch = meta.get("branch")
    state.base_commit = meta.get("base_commit")
    state.step_commits = dict(meta.get("step_commits", {}))
    state.total_cost_usd = float(meta.get("total_cost_usd", 0.0))
    state.has_frontend = "Design Spec" in _load_artifacts_from_disk(artifacts_dir)
    state.artifacts.update(_load_artifacts_from_disk(artifacts_dir))

    console.rule(f"[bold]Resume {run_id}[/]")
    console.print(f"[dim]Completed so far:[/] {', '.join(state.completed_steps) or '(none)'}")

    hitl = hitl or HITL(mode=state.mode, console=console)
    budget = BudgetController(max_usd=budget_usd or cfg.budget.max_usd_per_run,
                              warn_usd=cfg.budget.warn_usd, spent_usd=state.total_cost_usd)
    worktree = cfg.project_root

    if cfg.context.enabled:
        gatherer = ContextGatherer(root=worktree, cfg=cfg.context)
        repo_map = gatherer.repo_map()
        if repo_map.strip():
            state.artifacts["Repo Context"] = repo_map
        state.redactions = gatherer.redactions

    git: Optional[GitRepo] = None
    if cfg.git.enabled and state.branch and GitRepo.is_repo(worktree):
        git = GitRepo(worktree)
        try:
            if git.branch_exists(state.branch):
                git.checkout(state.branch)
            else:
                git = None
        except Exception:  # noqa: BLE001
            git = None

    judge = JudgeAgent(
        cfg=cfg.agent("judge"), artifacts_dir=artifacts_dir,
        universal_checklist=_read(cfg.project_root / cfg.universal_checklist_file),
        business_rules=_read(cfg.project_root / cfg.business_rules_file),
    )
    producers = _build_producers(cfg, artifacts_dir, worktree)
    sandbox = make_sandbox(cfg.sandbox, worktree) if worktree else None

    if backtrack_to:
        _do_backtrack(backtrack_to, state, git)

    state.status = "running"
    state.needs_human = False
    try:
        _drive(state, cfg, judge, hitl, budget, git, sandbox, producers, worktree)
        if not state.needs_human:
            state.status = "done"
    except _ExitPipeline as exc:
        console.print(f"[yellow]Pipeline stopped: {exc.reason}[/]")
        state.status = "needs_human" if state.needs_human else "exited"
    except BudgetExceeded as exc:
        console.print(f"[red]{exc}[/]")
        state.needs_human = True
        state.status = "needs_human"

    return _finish_run(state)


def _run_triage(state: RunState, cfg: Config, hitl: HITL, budget: BudgetController,
                producers: dict[str, ProducerAgent], artifacts_dir: Path) -> None:
    if not cfg.triage.enabled:
        return
    budget.check()
    console.print("[bold cyan]>>> triage[/]")
    triage = TriageAgent(cfg.triage_model(), artifacts_dir, cfg.agent("judge").temperature)
    env = triage.run(state.feature_request, state.artifacts.get("Repo Context", ""))
    state.record(env)
    _account(env, budget)
    state.request_type = env.request_type
    state.route = [a for a in env.pipeline_route if a in DEFAULT_ROUTE] or list(DEFAULT_ROUTE)
    console.print(f"[dim]Triage:[/] {env.request_type} -> {', '.join(state.route)}")

    if hitl.should_gate("triage"):
        decision = hitl.gate("triage", _read(env.artifact_path))
        if decision.action == GateAction.EXIT:
            raise _ExitPipeline(reason="user exit at triage")


def _setup_git(cfg: Config, worktree: Path, run_id: str, state: RunState) -> Optional[GitRepo]:
    if not cfg.git.enabled or not GitRepo.is_repo(worktree):
        if cfg.git.enabled:
            console.print("[dim]Not a git repo — skipping branch isolation[/]")
        return None
    git = GitRepo(worktree)
    try:
        state.base_commit = git.head()
        branch = f"{cfg.git.branch_prefix}/{run_id}"
        git.create_branch(branch)
        state.branch = branch
        console.print(f"[dim]Scratch branch:[/] {branch}")
        return git
    except Exception as exc:  # noqa: BLE001 - git is best-effort
        console.print(f"[yellow]Git setup failed ({exc}); continuing without isolation[/]")
        return None


def _update_latest_symlink(cfg: Config, artifacts_dir: Path) -> None:
    latest = cfg.project_root / ".agents" / "artifacts"
    try:
        if latest.is_symlink() or latest.exists():
            latest.unlink()
        latest.symlink_to(artifacts_dir.resolve())
    except (OSError, NotImplementedError):
        pass


def _acquire_lock(cfg: Config, run_id: str) -> Optional[Path]:
    lock = cfg.project_root / ".agents" / ".lock"
    try:
        if lock.exists():
            console.print(f"[dim]Note: {lock} exists ({lock.read_text().strip()}); "
                          f"per-run isolation keeps runs independent.[/]")
        lock.write_text(run_id)
        return lock
    except OSError:
        return None


def _release_lock(lock: Optional[Path]) -> None:
    try:
        if lock and lock.exists():
            lock.unlink()
    except OSError:
        pass


def _finish_run(state: RunState) -> RunState:
    meta = {
        "run_id": state.run_id,
        "feature_request": state.feature_request.split("\n\nE2E Judge feedback:")[0],
        "status": state.status,
        "needs_human": state.needs_human,
        "mode": state.mode,
        "request_type": state.request_type,
        "route": state.route,
        "completed_steps": state.completed_steps,
        "branch": state.branch,
        "base_commit": state.base_commit,
        "step_commits": state.step_commits,
        "redactions": state.redactions,
        "total_cost_usd": round(state.total_cost_usd, 4),
        "backtracks": state.backtracks,
        "envelopes": [env.model_dump(mode="json") for env in state.envelopes],
    }
    (state.runs_root / "meta.json").write_text(json.dumps(meta, indent=2, default=str))

    console.rule("[bold]Run complete[/]")
    console.print(f"Status:     [bold]{state.status}[/]")
    console.print(f"Total cost: [bold]${state.total_cost_usd:.4f}[/]")
    if state.branch:
        console.print(f"Branch:     {state.branch}  (review & merge yourself)")
    if state.redactions:
        console.print(f"[dim]Redacted secrets in: {', '.join(state.redactions)}[/]")
    console.print(f"Artifacts:  {state.artifacts_dir}")
    return state
