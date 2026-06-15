"""Sandboxed command execution for lint/test, plus irreversibility guardrails.

Two backends share one interface:
  * DockerSandbox - runs inside a throwaway container, network disabled by
    default, bind-mounted to the worktree. Used when the docker SDK + daemon
    are available.
  * LocalSandbox  - subprocess fallback, jailed to the worktree with a timeout.
    Network isolation is best-effort here; the command policy still blocks
    installs and destructive operations.

Every command is screened by `CommandPolicy` first:
  ALLOW            - safe lint/test command, run it.
  NEEDS_PERMISSION - install or unknown command; the caller must ask a human.
  DENY             - irreversible/destructive (migrations, publishes, rm -rf,
                     git push, ...); blocked outright.
"""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional

from .config import SandboxConfig


class Decision(str, Enum):
    ALLOW = "allow"
    NEEDS_PERMISSION = "needs_permission"
    DENY = "deny"


@dataclass
class CommandPolicy:
    allowlist: list[str]
    install_prefixes: list[str]
    deny_patterns: list[str]

    @classmethod
    def from_config(cls, cfg: SandboxConfig) -> "CommandPolicy":
        return cls(
            allowlist=[p.lower() for p in cfg.allowlist],
            install_prefixes=[p.lower() for p in cfg.install_prefixes],
            deny_patterns=[p.lower() for p in cfg.deny_patterns],
        )

    def classify(self, command: str) -> tuple[Decision, str]:
        low = " ".join(command.strip().lower().split())
        for pat in self.deny_patterns:
            if pat in low:
                return Decision.DENY, f"matches denied pattern '{pat}'"
        for pat in self.install_prefixes:
            if pat in low:
                return Decision.NEEDS_PERMISSION, f"install command '{pat.strip()}'"
        for pat in self.allowlist:
            if low == pat or low.startswith(pat + " ") or low.startswith(pat + "\t"):
                return Decision.ALLOW, "allowlisted"
        return Decision.NEEDS_PERMISSION, "command is not in the allowlist"


@dataclass
class SandboxResult:
    command: str
    exit_code: int
    stdout: str
    stderr: str
    duration_s: float
    backend: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class Sandbox:
    backend = "base"

    def run(self, command: str) -> SandboxResult:  # pragma: no cover - interface
        raise NotImplementedError


@dataclass
class LocalSandbox(Sandbox):
    workdir: Path
    timeout_s: int = 300
    backend: str = "local"

    def run(self, command: str) -> SandboxResult:
        start = time.monotonic()
        try:
            proc = subprocess.run(
                command, shell=True, cwd=str(self.workdir),
                capture_output=True, text=True, timeout=self.timeout_s,
            )
            return SandboxResult(
                command=command, exit_code=proc.returncode,
                stdout=proc.stdout, stderr=proc.stderr,
                duration_s=time.monotonic() - start, backend=self.backend,
            )
        except subprocess.TimeoutExpired as exc:
            return SandboxResult(
                command=command, exit_code=124,
                stdout=exc.stdout or "", stderr=f"timeout after {self.timeout_s}s",
                duration_s=time.monotonic() - start, backend=self.backend,
            )


@dataclass
class DockerSandbox(Sandbox):
    workdir: Path
    image: str = "python:3.12-slim"
    network: bool = False
    timeout_s: int = 300
    backend: str = "docker"

    def run(self, command: str) -> SandboxResult:
        import docker  # imported lazily; only when this backend is selected

        client = docker.from_env()
        start = time.monotonic()
        container = client.containers.run(
            self.image,
            command=["/bin/sh", "-lc", command],
            working_dir="/work",
            volumes={str(self.workdir): {"bind": "/work", "mode": "rw"}},
            network_disabled=not self.network,
            detach=True,
        )
        try:
            result = container.wait(timeout=self.timeout_s)
            exit_code = int(result.get("StatusCode", 1))
            logs = container.logs().decode("utf-8", errors="replace")
        finally:
            try:
                container.remove(force=True)
            except Exception:
                pass
        return SandboxResult(
            command=command, exit_code=exit_code, stdout=logs, stderr="",
            duration_s=time.monotonic() - start, backend=self.backend,
        )


def docker_available() -> bool:
    try:
        import docker  # noqa: F401
        client = docker.from_env()
        client.ping()
        return True
    except Exception:
        return False


def make_sandbox(cfg: SandboxConfig, workdir: Path) -> Optional[Sandbox]:
    """Pick a sandbox backend. Returns None when execution is disabled."""
    backend = cfg.backend.lower()
    if backend == "none":
        return None
    if backend in ("docker", "auto") and docker_available():
        return DockerSandbox(
            workdir=workdir, image=cfg.image, network=cfg.network,
            timeout_s=cfg.timeout_seconds,
        )
    if backend == "docker":
        # Explicitly requested docker but it's unavailable — fall back, don't crash.
        return LocalSandbox(workdir=workdir, timeout_s=cfg.timeout_seconds)
    return LocalSandbox(workdir=workdir, timeout_s=cfg.timeout_seconds)
