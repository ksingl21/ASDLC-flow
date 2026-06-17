"""CLI entry point.

Commands:
    agents init                      Scaffold .agents/ in the current directory.
    agents run "<feature>"           Run the pipeline.
    agents resume <run_id>           Continue a paused/exited run.
    agents backtrack <run_id> --to   Rewind a run to an earlier agent and continue.
    agents status [run_id]           Show a run's status.
    agents diff <run_id>             Show the scratch-branch git diff.
    agents artifacts <run_id>        List artifacts for a run.
    agents artifact <run_id> <name>  Print one artifact.
    agents list-runs                 Show recent runs.
    agents checklist | config        Open the universal checklist / config in $EDITOR.
    agents doctor                    Sanity-check the environment.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .config import find_config, load_config

app = typer.Typer(add_completion=False, help="agentic-sdlc multi-agent SDLC pipeline.")
console = Console()


_PKG_TEMPLATES = Path(__file__).resolve().parent / "templates"           # wheel install
_REPO_TEMPLATES = Path(__file__).resolve().parent.parent.parent / "templates"  # dev/editable

_VALID_MODES = {"guided", "assisted", "dry-run", "auto"}


def _template_path(name: str) -> Path:
    for base in (_PKG_TEMPLATES, _REPO_TEMPLATES):
        candidate = base / name
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        f"Template '{name}' not found in {_PKG_TEMPLATES} or {_REPO_TEMPLATES}."
    )


@app.command()
def init(force: bool = typer.Option(False, "--force", help="Overwrite existing .agents/ files.")) -> None:
    """Scaffold .agents/ in the current directory."""
    target = Path.cwd() / ".agents"
    target.mkdir(exist_ok=True)

    files = {
        "config.yaml": _template_path("config.yaml"),
        "business_rules.md": _template_path("business_rules.md"),
        "universal_checklist.md": _template_path("universal_checklist.md"),
    }
    for name, src in files.items():
        dest = target / name
        if dest.exists() and not force:
            console.print(f"[dim]skip[/] {dest} (use --force to overwrite)")
            continue
        shutil.copy(src, dest)
        console.print(f"[green]created[/] {dest}")

    (target / "runs").mkdir(exist_ok=True)
    gitignore = target / ".gitignore"
    if not gitignore.exists() or force:
        gitignore.write_text("runs/\nartifacts\n.lock\n")
        console.print(f"[green]created[/] {gitignore}")

    console.print(f"\n[bold]Next:[/] edit [cyan]{target / 'config.yaml'}[/] and set the model for each agent.")


@app.command()
def run(
    feature_request: str = typer.Argument(..., help="What you want built."),
    mode: Optional[str] = typer.Option(None, "--mode", help="guided | assisted | dry-run | auto"),
    budget: Optional[float] = typer.Option(None, "--budget", help="Hard USD cap for this run."),
    json_out: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """Run the full pipeline on the given feature request."""
    cfg = load_config()
    _validate_models(cfg)
    if mode and mode not in _VALID_MODES:
        console.print(f"[red]Invalid --mode '{mode}'. Choose: {', '.join(sorted(_VALID_MODES))}[/]")
        raise typer.Exit(code=1)

    from .orchestrator import run_pipeline
    state = run_pipeline(feature_request, cfg, mode=mode, budget_usd=budget)
    if json_out:
        _print_json(state)
    raise typer.Exit(code=0 if state.status == "done" else 2)


@app.command()
def resume(
    run_id: str = typer.Argument(..., help="Run ID to resume."),
    mode: Optional[str] = typer.Option(None, "--mode", help="Override the HITL mode."),
    budget: Optional[float] = typer.Option(None, "--budget", help="Override the USD cap."),
    json_out: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """Continue a paused or exited run."""
    cfg = load_config()
    _validate_models(cfg)
    from .orchestrator import resume_pipeline
    state = resume_pipeline(run_id, cfg, mode=mode, budget_usd=budget)
    if json_out:
        _print_json(state)
    raise typer.Exit(code=0 if state.status == "done" else 2)


@app.command()
def backtrack(
    run_id: str = typer.Argument(..., help="Run ID to rewind."),
    to: str = typer.Option(..., "--to", help="Agent to rewind to (e.g. architect)."),
    mode: Optional[str] = typer.Option(None, "--mode", help="Override the HITL mode."),
) -> None:
    """Rewind a run to an earlier agent, then continue from there."""
    cfg = load_config()
    _validate_models(cfg)
    from .orchestrator import resume_pipeline
    state = resume_pipeline(run_id, cfg, mode=mode, backtrack_to=to)
    raise typer.Exit(code=0 if state.status == "done" else 2)


@app.command(name="list-runs")
def list_runs() -> None:
    """List the most recent runs in this project."""
    runs_dir = find_config().parent / "runs"
    if not runs_dir.exists():
        console.print("No runs yet.")
        raise typer.Exit()

    table = Table(title="Runs")
    for col in ("run_id", "status", "cost ($)", "feature"):
        table.add_column(col)
    for run_dir in sorted(runs_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        meta = run_dir / "meta.json"
        if not meta.exists():
            continue
        data = json.loads(meta.read_text())
        table.add_row(
            data.get("run_id", run_dir.name),
            data.get("status", "?"),
            f"{data.get('total_cost_usd', 0):.4f}",
            (data.get("feature_request") or "")[:50],
        )
    console.print(table)


@app.command()
def status(run_id: Optional[str] = typer.Argument(None, help="Run ID (default: latest).")) -> None:
    """Show a run's status and step progress."""
    meta = _load_meta(run_id)
    console.print(f"[bold]{meta.get('run_id')}[/]  ({meta.get('status')})")
    console.print(f"Feature:   {meta.get('feature_request')}")
    console.print(f"Mode:      {meta.get('mode')}   Type: {meta.get('request_type')}")
    console.print(f"Route:     {', '.join(meta.get('route', []))}")
    console.print(f"Completed: {', '.join(meta.get('completed_steps', [])) or '(none)'}")
    console.print(f"Branch:    {meta.get('branch')}")
    console.print(f"Cost:      ${meta.get('total_cost_usd', 0):.4f}")
    if meta.get("redactions"):
        console.print(f"[dim]Redacted: {', '.join(meta['redactions'])}[/]")


@app.command()
def diff(run_id: str = typer.Argument(..., help="Run ID to diff.")) -> None:
    """Show the git diff produced on a run's scratch branch."""
    meta = _load_meta(run_id)
    branch, base = meta.get("branch"), meta.get("base_commit")
    if not branch or not base:
        console.print("[yellow]No git branch recorded for this run.[/]")
        raise typer.Exit(code=1)
    from .git_ops import GitRepo
    root = find_config().parent.parent
    if not GitRepo.is_repo(root):
        console.print("[yellow]Project is not a git repo.[/]")
        raise typer.Exit(code=1)
    out = GitRepo(root)._run("diff", f"{base}..{branch}", check=False)
    console.print(out or "[dim](no changes)[/]")


@app.command()
def artifacts(run_id: str = typer.Argument(..., help="Run ID to list artifacts for.")) -> None:
    """List artifacts produced by a specific run."""
    run_dir = find_config().parent / "runs" / run_id / "artifacts"
    if not run_dir.exists():
        console.print(f"[red]No artifacts found at {run_dir}[/]")
        raise typer.Exit(code=1)
    for path in sorted(run_dir.iterdir()):
        console.print(f"{path.stat().st_size:>8} B  {path.name}")


@app.command()
def artifact(
    run_id: str = typer.Argument(..., help="Run ID."),
    name: str = typer.Argument(..., help="Artifact file or stem, e.g. prd or prd.md."),
) -> None:
    """Print one artifact to stdout."""
    run_dir = find_config().parent / "runs" / run_id / "artifacts"
    candidate = run_dir / (name if name.endswith(".md") or name.endswith(".json") else f"{name}.md")
    if not candidate.exists():
        console.print(f"[red]No such artifact: {candidate.name}[/]")
        raise typer.Exit(code=1)
    console.print(candidate.read_text())


@app.command()
def checklist() -> None:
    """Open the universal checklist in $EDITOR."""
    _edit(find_config().parent / "universal_checklist.md")


@app.command()
def config() -> None:
    """Open the project config in $EDITOR."""
    _edit(find_config())


@app.command()
def doctor() -> None:
    """Sanity-check the environment."""
    import importlib

    ok = True
    try:
        console.print(f"[green]✓[/] config:  {find_config()}")
    except FileNotFoundError:
        console.print("[red]✗[/] config:  not found — run `agents init`")
        ok = False

    for mod in ("litellm", "pydantic", "typer", "rich", "yaml"):
        try:
            importlib.import_module(mod)
            console.print(f"[green]✓[/] import: {mod}")
        except ImportError:
            console.print(f"[red]✗[/] import: {mod}")
            ok = False

    # Optional, capability-enhancing tools.
    console.print(f"{_mark(shutil.which('git'))} tool:   git {'found' if shutil.which('git') else 'missing'}")
    try:
        from .sandbox import docker_available
        console.print(f"{_mark(docker_available())} tool:   docker (sandbox) "
                      f"{'available' if docker_available() else 'unavailable — local fallback'}")
    except Exception:
        console.print("[yellow]·[/] tool:   docker check failed")
    try:
        importlib.import_module("aider")
        console.print("[green]✓[/] import: aider (optional)")
    except ImportError:
        console.print("[yellow]·[/] import: aider (optional) — inline writer used")

    keys = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"]
    for k in keys:
        present = bool(os.environ.get(k))
        console.print(f"{_mark(present)} env:    {k} {'set' if present else 'not set'}")

    raise typer.Exit(code=0 if ok else 1)


@app.command()
def version() -> None:
    """Print the installed version."""
    console.print(f"agentic-sdlc {__version__}")


# --- helpers --------------------------------------------------------------
def _validate_models(cfg) -> None:
    missing = [name for name, ac in cfg.agents.items() if not ac.model]
    if missing:
        console.print(
            f"[red]Missing model assignments for agents: {', '.join(missing)}[/]\n"
            f"Edit your .agents/config.yaml and set a `model:` value for each."
        )
        raise typer.Exit(code=1)


def _load_meta(run_id: Optional[str]) -> dict:
    runs_dir = find_config().parent / "runs"
    if run_id:
        meta = runs_dir / run_id / "meta.json"
    else:
        candidates = sorted(runs_dir.glob("*/meta.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not candidates:
            console.print("No runs yet.")
            raise typer.Exit(code=1)
        meta = candidates[0]
    if not meta.exists():
        console.print(f"[red]No run found: {run_id}[/]")
        raise typer.Exit(code=1)
    return json.loads(meta.read_text())


def _print_json(state) -> None:
    print(json.dumps({
        "run_id": state.run_id,
        "status": state.status,
        "needs_human": state.needs_human,
        "request_type": state.request_type,
        "route": state.route,
        "completed_steps": state.completed_steps,
        "branch": state.branch,
        "total_cost_usd": round(state.total_cost_usd, 4),
        "artifacts_dir": str(state.artifacts_dir),
    }))


def _edit(path: Path) -> None:
    editor = os.environ.get("EDITOR", "vi")
    subprocess.call([editor, str(path)])


def _mark(ok: bool) -> str:
    return "[green]✓[/]" if ok else "[yellow]·[/]"


if __name__ == "__main__":
    app()
