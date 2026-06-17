from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from agentic_sdlc.git_ops import GitRepo


def _init_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / "a.txt").write_text("one\n")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                    "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "-m", "init"], cwd=root, check=True)


class GitOpsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _init_repo(self.root)
        self.repo = GitRepo(self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_is_repo(self) -> None:
        self.assertTrue(GitRepo.is_repo(self.root))
        with tempfile.TemporaryDirectory() as plain:
            self.assertFalse(GitRepo.is_repo(Path(plain)))

    def test_branch_create_commit_and_reset(self) -> None:
        base = self.repo.head()
        self.repo.create_branch("agents/run-1")
        self.assertEqual(self.repo.current_branch(), "agents/run-1")
        self.assertTrue(self.repo.branch_exists("agents/run-1"))

        (self.root / "b.txt").write_text("two\n")
        sha = self.repo.commit_all("add b")
        self.assertIsNotNone(sha)
        self.assertTrue((self.root / "b.txt").exists())

        # Nothing to commit the second time.
        self.assertIsNone(self.repo.commit_all("noop"))

        # Reset back to base drops the new file.
        self.repo.reset_hard(base)
        self.assertFalse((self.root / "b.txt").exists())

    def test_commit_works_without_global_identity(self) -> None:
        # commit_all injects an identity, so this succeeds regardless of host config.
        self.repo.create_branch("agents/run-2")
        (self.root / "c.txt").write_text("three\n")
        self.assertIsNotNone(self.repo.commit_all("add c"))


if __name__ == "__main__":
    unittest.main()
