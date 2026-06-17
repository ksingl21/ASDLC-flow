"""Git-based isolation and rollback.

Each pipeline run happens on a scratch branch (`agents/{run_id}`) created from
the current HEAD. The Developer's commits land there only — `main` is never
touched. On a Judge failure or a backtrack the branch is hard-reset to the
commit that represents the target step's last approved state.

If the project is not a git repo (or git is disabled), the orchestrator skips
all of this; nothing here is required for the pipeline to produce artifacts.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class GitError(RuntimeError):
    pass


# Identity used for agent commits so they succeed even without a global git config.
_IDENTITY = ["-c", "user.name=agentic-sdlc", "-c", "user.email=agents@localhost"]


@dataclass
class GitRepo:
    root: Path

    @staticmethod
    def is_repo(path: Path) -> bool:
        try:
            out = subprocess.run(
                ["git", "rev-parse", "--is-inside-work-tree"],
                cwd=path, capture_output=True, text=True,
            )
            return out.returncode == 0 and out.stdout.strip() == "true"
        except (OSError, FileNotFoundError):
            return False

    def _run(self, *args: str, check: bool = True) -> str:
        result = subprocess.run(
            ["git", *args], cwd=self.root, capture_output=True, text=True,
        )
        if check and result.returncode != 0:
            raise GitError(
                f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
            )
        return result.stdout.strip()

    # --- queries -----------------------------------------------------------
    def head(self) -> str:
        return self._run("rev-parse", "HEAD")

    def current_branch(self) -> str:
        return self._run("rev-parse", "--abbrev-ref", "HEAD")

    def has_changes(self) -> bool:
        return bool(self._run("status", "--porcelain"))

    def branch_exists(self, name: str) -> bool:
        return subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{name}"],
            cwd=self.root, capture_output=True, text=True,
        ).returncode == 0

    # --- mutations ---------------------------------------------------------
    def create_branch(self, name: str, base: Optional[str] = None) -> None:
        """Create `name` from `base` (default current HEAD) and check it out."""
        args = ["checkout", "-b", name]
        if base:
            args.append(base)
        self._run(*args)

    def checkout(self, name: str) -> None:
        self._run("checkout", name)

    def commit_all(self, message: str) -> Optional[str]:
        """Stage every change (respecting .gitignore) and commit.

        Returns the new commit SHA, or None when there was nothing to commit.
        """
        self._run("add", "-A")
        if not self._run("status", "--porcelain"):
            return None
        self._run(*_IDENTITY, "commit", "-m", message)
        return self.head()

    def reset_hard(self, ref: str) -> None:
        self._run("reset", "--hard", ref)

    def diff(self, base: Optional[str] = None) -> str:
        return self._run("diff", base) if base else self._run("diff", "HEAD")

    def delete_branch(self, name: str, force: bool = True) -> None:
        self._run("branch", "-D" if force else "-d", name, check=False)
