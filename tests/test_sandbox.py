from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agentic_sdlc.config import SandboxConfig
from agentic_sdlc.sandbox import (
    CommandPolicy,
    Decision,
    LocalSandbox,
    make_sandbox,
)


class CommandPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = CommandPolicy.from_config(SandboxConfig())

    def test_allowlisted_test_command(self) -> None:
        decision, _ = self.policy.classify("python -m pytest -q")
        self.assertEqual(decision, Decision.ALLOW)

    def test_install_needs_permission(self) -> None:
        decision, _ = self.policy.classify("pip install requests")
        self.assertEqual(decision, Decision.NEEDS_PERMISSION)

    def test_destructive_is_denied(self) -> None:
        for cmd in ("rm -rf /", "git push origin main", "alembic upgrade head"):
            decision, _ = self.policy.classify(cmd)
            self.assertEqual(decision, Decision.DENY, cmd)

    def test_unknown_command_needs_permission(self) -> None:
        decision, _ = self.policy.classify("./weird-script.sh")
        self.assertEqual(decision, Decision.NEEDS_PERMISSION)

    def test_install_inside_compound_command_is_caught(self) -> None:
        decision, _ = self.policy.classify("pytest && pip install evil")
        self.assertEqual(decision, Decision.NEEDS_PERMISSION)


class LocalSandboxTests(unittest.TestCase):
    def test_runs_command_and_captures_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sb = LocalSandbox(workdir=Path(tmp))
            result = sb.run("echo hello-sandbox")
            self.assertTrue(result.ok)
            self.assertIn("hello-sandbox", result.stdout)

    def test_nonzero_exit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sb = LocalSandbox(workdir=Path(tmp))
            self.assertFalse(sb.run("exit 3").ok)


class FactoryTests(unittest.TestCase):
    def test_backend_none_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(make_sandbox(SandboxConfig(backend="none"), Path(tmp)))

    def test_local_backend(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sb = make_sandbox(SandboxConfig(backend="local"), Path(tmp))
            self.assertEqual(sb.backend, "local")


if __name__ == "__main__":
    unittest.main()
