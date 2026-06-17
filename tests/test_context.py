from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agentic_sdlc.config import ContextConfig
from agentic_sdlc.context_manager import ContextGatherer, is_denied, redact


class RedactionTests(unittest.TestCase):
    def test_redacts_aws_key(self) -> None:
        out, found = redact('aws = "AKIAIOSFODNN7EXAMPLE"')
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", out)
        self.assertTrue(found)

    def test_redacts_generic_secret_assignment(self) -> None:
        out, found = redact('API_KEY = "abcdef0123456789abcdef"')
        self.assertNotIn("abcdef0123456789abcdef", out)
        self.assertTrue(found)

    def test_clean_text_unchanged(self) -> None:
        out, found = redact("def hello():\n    return 1\n")
        self.assertEqual(out, "def hello():\n    return 1\n")
        self.assertEqual(found, [])

    def test_hard_deny_globs(self) -> None:
        self.assertTrue(is_denied(Path("/x/.env")))
        self.assertTrue(is_denied(Path("/x/server.pem")))
        self.assertTrue(is_denied(Path("/x/id_rsa")))
        self.assertFalse(is_denied(Path("/x/main.py")))


class GathererTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "pyproject.toml").write_text("[project]\nname='x'\n")
        (self.root / "README.md").write_text("# Title\nhello\n")
        (self.root / "app.py").write_text("def main():\n    pass\n\nclass Server:\n    pass\n")
        (self.root / ".env").write_text("SECRET=topsecret\n")
        self.g = ContextGatherer(root=self.root, cfg=ContextConfig())

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_read_file_denies_secret_paths(self) -> None:
        with self.assertRaises(PermissionError):
            self.g.read_file(".env")

    def test_read_file_jails_to_root(self) -> None:
        with self.assertRaises(PermissionError):
            self.g.read_file("../outside.txt")

    def test_read_file_truncates(self) -> None:
        big = "\n".join(str(i) for i in range(50))
        (self.root / "big.txt").write_text(big)
        self.g.cfg.max_lines_per_file = 10
        out = self.g.read_file("big.txt")
        self.assertIn("truncated", out)

    def test_repo_map_includes_manifest_and_symbols(self) -> None:
        rm = self.g.repo_map()
        self.assertIn("pyproject.toml", rm)
        self.assertIn("main", rm)        # symbol index
        self.assertIn("Server", rm)

    def test_read_file_redacts_and_logs(self) -> None:
        (self.root / "conf.py").write_text('TOKEN = "abcdef0123456789abcdef"')
        out = self.g.read_file("conf.py")
        self.assertNotIn("abcdef0123456789abcdef", out)
        self.assertTrue(self.g.redactions)


if __name__ == "__main__":
    unittest.main()
