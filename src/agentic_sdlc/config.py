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


class LoopConfig(BaseModel):
    max_e2e_retries: int = 1


class BudgetConfig(BaseModel):
    max_usd_per_run: float = 5.00


class Config(BaseModel):
    agents: dict[str, AgentConfig]
    loop: LoopConfig = Field(default_factory=LoopConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    artifacts_dir: Path = Path(".agents/artifacts")
    business_rules_file: Path = Path(".agents/business_rules.md")
    universal_checklist_file: Path = Path(".agents/universal_checklist.md")

    # Set after load
    project_root: Path = Path(".")

    def agent(self, name: str) -> AgentConfig:
        if name not in self.agents:
            raise KeyError(f"No config for agent '{name}'. Add it under `agents:` in config.yaml.")
        return self.agents[name]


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
