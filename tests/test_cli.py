from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from typer.testing import CliRunner

from agentic_sdlc.cli import app


class CLITests(unittest.TestCase):
    def test_init_creates_project_configuration(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            previous = Path.cwd()
            try:
                os.chdir(tmp)
                result = runner.invoke(app, ["init"])

                self.assertEqual(result.exit_code, 0, result.output)
                self.assertIn("created", result.output)
                for name in ("config.yaml", "business_rules.md", "universal_checklist.md"):
                    self.assertTrue((Path(".agents") / name).exists())
                self.assertTrue(Path(".agents/runs").is_dir())
            finally:
                os.chdir(previous)

    def test_run_rejects_missing_model_assignments_before_calling_llm(self) -> None:
        runner = CliRunner()
        with tempfile.TemporaryDirectory() as tmp:
            previous = Path.cwd()
            try:
                os.chdir(tmp)
                self.assertEqual(runner.invoke(app, ["init"]).exit_code, 0)
                result = runner.invoke(app, ["run", "add login"])

                self.assertEqual(result.exit_code, 1)
                self.assertIn("Missing model assignments", result.output)
            finally:
                os.chdir(previous)


if __name__ == "__main__":
    unittest.main()
