from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agentic_sdlc.config import find_config, load_config


CONFIG = """
agents:
  pm: {model: test/pm}
  architect: {model: test/architect}
  uiux_designer: {model: test/uiux}
  developer: {model: test/developer}
  tester: {model: test/tester}
  judge: {model: test/judge}
"""


class ConfigTests(unittest.TestCase):
    def test_find_and_load_config_from_nested_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / ".agents" / "config.yaml"
            config_path.parent.mkdir()
            config_path.write_text(CONFIG)
            nested = root / "src" / "package"
            nested.mkdir(parents=True)

            self.assertEqual(find_config(nested), config_path.resolve())
            config = load_config(config_path)
            self.assertEqual(config.project_root, root)
            self.assertEqual(config.agent("developer").model, "test/developer")

    def test_missing_agent_has_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_path = root / ".agents" / "config.yaml"
            config_path.parent.mkdir()
            config_path.write_text("agents: {pm: {model: test/pm}}")

            config = load_config(config_path)
            with self.assertRaisesRegex(KeyError, "No config for agent 'judge'"):
                config.agent("judge")


if __name__ == "__main__":
    unittest.main()
