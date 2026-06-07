"""CLI entry point.

Commands:
    agents init                 Scaffold .agents/ in the current directory.
    agents run "<feature>"      Run the pipeline.
    agents artifacts <run_id>   List artifacts for a run.
    agents list-runs            Show recent runs.
    agents doctor               Sanity-check the environment.
"""
from __future__ import annotations

import importlib.resources as resources
import json
import shutil
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .config import find_config, load_config

app = typer.Typer(add_completion=False, help="agentic-sdlc multi-agent SDLC pipeline.")
console = Console()


TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "templates"


def _template_path(name: str) -> Path:
    """Templates live next to the source tree during dev, inside the package after install."""
    candidate = TEMPLATES_DIR / name
    if candidate.exists():
        return candidate
    # Fallback for installed package — copy templates into the package eventually.
    raise FileNotFoundError(f"Template '{name}' not found. Expected at {candidate}.")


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
    console.print(f"\n[bold]Next:[/] edit [cyan]{target / 'config.yaml'}[/] and set the model for each agent.")


@app.command()
def run(
    feature_request: str = typer.Argument(..., help="What you want built."),
) -> None:
    """Run the full pipeline on the given feature request."""
    cfg = load_config()
    _validate_models(cfg)
    from .orchestrator import run_pipeline
    run_pipeline(feature_request, cfg)


@app.command(name="list-runs")
def list_runs() -> None:
    """List the most recent runs in this project."""
    cfg_path = find_config()
    runs_dir = cfg_path.parent / "runs"
    if not runs_dir.exists():
        console.print("No runs yet.")
        raise typer.Exit()

    table = Table(title="Runs")
    table.add_column("run_id")
    table.add_column("cost ($)")
    table.add_column("feature")
    for run_dir in sorted(runs_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        meta = run_dir / "meta.json"
        if not meta.exists():
            continue
        data = json.loads(meta.read_text())
        table.add_row(
            data.get("run_id", run_dir.name),
            f"{data.get('total_cost_usd', 0):.4f}",
            (data.get("feature_request") or "")[:60],
        )
    console.print(table)


@app.command()
def artifacts(run_id: str = typer.Argument(..., help="Run ID to list artifacts for.")) -> None:
    """List artifacts produced by a specific run."""
    cfg_path = find_config()
    run_dir = cfg_path.parent / "runs" / run_id / "artifacts"
    if not run_dir.exists():
        console.print(f"[red]No artifacts found at {run_dir}[/]")
        raise typer.Exit(code=1)
    for path in sorted(run_dir.iterdir()):
        console.print(f"{path.stat().st_size:>8} B  {path.name}")


@app.command()
def doctor() -> None:
    """Sanity-check the environment."""
    import importlib

    ok = True

    # Config
    try:
        cfg_path = find_config()
        console.print(f"[green]✓[/] config:  {cfg_path}")
    except FileNotFoundError:
        console.print("[red]✗[/] config:  not found — run `agents init`")
        ok = False

    # Required deps
    for mod in ("litellm", "pydantic", "typer", "rich", "yaml"):
        try:
            importlib.import_module(mod)
            console.print(f"[green]✓[/] import: {mod}")
        except ImportError:
            console.print(f"[red]✗[/] import: {mod}")
            ok = False

    # API key env-var hints (only those LiteLLM commonly uses)
    import os
    keys = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"]
    for k in keys:
        present = "set" if os.environ.get(k) else "not set"
        mark = "[green]✓[/]" if os.environ.get(k) else "[yellow]·[/]"
        console.print(f"{mark} env:    {k} {present}")

    raise typer.Exit(code=0 if ok else 1)


@app.command()
def version() -> None:
    """Print the installed version."""
    console.print(f"agentic-sdlc {__version__}")


def _validate_models(cfg) -> None:
    missing = [name for name, ac in cfg.agents.items() if not ac.model]
    if missing:
        console.print(
            f"[red]Missing model assignments for agents: {', '.join(missing)}[/]\n"
            f"Edit your .agents/config.yaml and set a `model:` value for each."
        )
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
