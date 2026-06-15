"""Configuration loading.

Reads `.agents/config.yaml` from the current working directory (or any parent).
Returns a typed `Config` object.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel, Field


class AgentConfig(BaseModel):
    model: str
    temperature: float = 0.2
    fallback_model: Optional[str] = None
    mode: Optional[str] = None
    enabled: Optional[str] = None
    step_retries: int = 2
    dev_step_retries: int = 3

    # Developer-only knobs (ignored by other agents)
    backend: Optional[str] = None      # "aider" | "inline" (default: inline)
    apply_to_disk: bool = False        # write produced code files into the worktree


class LoopConfig(BaseModel):
    max_e2e_retries: int = 1


class BudgetConfig(BaseModel):
    max_usd_per_run: float = 5.00
    warn_usd: float = 3.00             # print a warning once cumulative cost crosses this


class HITLConfig(BaseModel):
    """Tiered human-in-the-loop gating."""
    mode: str = "assisted"             # guided | assisted | dry-run | auto
    remember_approvals: bool = False


class GitConfig(BaseModel):
    enabled: bool = True
    branch_prefix: str = "agents"


class SandboxConfig(BaseModel):
    backend: str = "auto"              # auto | docker | local | none
    image: str = "python:3.12-slim"
    network: bool = False
    timeout_seconds: int = 300
    # Commands the sandbox may run without an explicit permission prompt.
    allowlist: list[str] = Field(default_factory=lambda: [
        "pytest", "python -m pytest", "python -m unittest", "unittest",
        "npm test", "npm run test", "jest", "vitest", "go test", "cargo test",
        "ruff", "flake8", "mypy", "eslint", "tsc", "python -m compileall",
    ])
    # Commands that always require explicit human permission (network installs, etc.).
    install_prefixes: list[str] = Field(default_factory=lambda: [
        "pip install", "pip3 install", "uv pip install", "npm install",
        "npm i ", "yarn add", "pnpm add", "poetry add", "go get", "cargo add",
    ])
    # Irreversible / destructive operations — blocked outright until the Judge passes.
    deny_patterns: list[str] = Field(default_factory=lambda: [
        "rm -rf", "git push", "git reset --hard origin", "drop table", "drop database",
        "alembic upgrade", "alembic downgrade", "django-admin migrate", "manage.py migrate",
        "npm publish", "pypi", "twine upload", "terraform apply", "terraform destroy",
        "kubectl delete", "docker push", "aws s3 rm", "shutdown", "mkfs",
    ])


class TriageConfig(BaseModel):
    enabled: bool = True
    model: Optional[str] = None        # falls back to the PM agent's model if unset


class ContextConfig(BaseModel):
    enabled: bool = True
    max_files_per_agent: int = 20
    max_lines_per_file: int = 2000
    tree_depth: int = 3
    tree_max_entries: int = 200
    readme_head_lines: int = 100


class Config(BaseModel):
    agents: dict[str, AgentConfig]
    loop: LoopConfig = Field(default_factory=LoopConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    hitl: HITLConfig = Field(default_factory=HITLConfig)
    git: GitConfig = Field(default_factory=GitConfig)
    sandbox: SandboxConfig = Field(default_factory=SandboxConfig)
    triage: TriageConfig = Field(default_factory=TriageConfig)
    context: ContextConfig = Field(default_factory=ContextConfig)

    artifacts_dir: Path = Path(".agents/artifacts")
    business_rules_file: Path = Path(".agents/business_rules.md")
    universal_checklist_file: Path = Path(".agents/universal_checklist.md")

    # Set after load
    project_root: Path = Path(".")

    def agent(self, name: str) -> AgentConfig:
        if name not in self.agents:
            raise KeyError(f"No config for agent '{name}'. Add it under `agents:` in config.yaml.")
        return self.agents[name]

    def triage_model(self) -> str:
        """Model used by the Triage agent: its own, or the PM's as a fallback."""
        if self.triage.model:
            return self.triage.model
        return self.agent("pm").model


def find_config(start: Optional[Path] = None) -> Path:
    """Walk up from `start` (default cwd) looking for `.agents/config.yaml`."""
    current = (start or Path.cwd()).resolve()
    for parent in [current, *current.parents]:
        candidate = parent / ".agents" / "config.yaml"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        "No .agents/config.yaml found. Run `agents init` in your project root first."
    )


def load_config(path: Optional[Path] = None) -> Config:
    cfg_path = path or find_config()
    with cfg_path.open() as f:
        raw = yaml.safe_load(f)
    cfg = Config(**raw)
    cfg.project_root = cfg_path.parent.parent  # .agents/config.yaml -> project root
    return cfg
