from __future__ import annotations

from pathlib import Path

from agentic_sdlc.config import (
    AgentConfig,
    BudgetConfig,
    Config,
    ContextConfig,
    GitConfig,
    HITLConfig,
    LoopConfig,
    SandboxConfig,
    TriageConfig,
)


def make_config(project_root: Path, *, uiux_enabled: str = "auto") -> Config:
    agents = {
        name: AgentConfig(model=f"test/{name}")
        for name in ("pm", "architect", "developer", "tester", "judge")
    }
    agents["uiux_designer"] = AgentConfig(
        model="test/uiux_designer",
        enabled=uiux_enabled,
    )
    agents["judge"].step_retries = 0
    agents["judge"].dev_step_retries = 0
    return Config(
        agents=agents,
        loop=LoopConfig(max_e2e_retries=0),
        budget=BudgetConfig(max_usd_per_run=5),
        # Keep the core producer+judge tests isolated from Phase 1b subsystems.
        hitl=HITLConfig(mode="auto"),
        triage=TriageConfig(enabled=False),
        sandbox=SandboxConfig(backend="none"),
        git=GitConfig(enabled=False),
        context=ContextConfig(enabled=False),
        project_root=project_root,
    )


def scaffold_project(project_root: Path) -> None:
    agents_dir = project_root / ".agents"
    agents_dir.mkdir(parents=True)
    (agents_dir / "business_rules.md").write_text("# Rules\n- No hardcoded secrets.\n")
    (agents_dir / "universal_checklist.md").write_text("# Checklist\n- Tests are required.\n")
