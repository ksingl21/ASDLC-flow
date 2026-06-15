"""Workspace Context Gatherer.

A lazy, layered, secret-safe view of the target repo for the agents.

Layer 1 (always, cheap):  directory tree, manifest files, README head, a compact
                          symbol index ("poor-man's ctags").
Layer 2 (on demand):      `read_file` with per-file line caps and a per-run file cap.
Layer 3 (always enforced): hard-deny secret-bearing paths, redact secrets in any
                          content before it reaches an LLM.
"""
from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import ContextConfig

# Directories never worth crawling.
NOISE_DIRS = {
    ".git", "node_modules", "__pycache__", ".venv", "venv", "env", ".env.d",
    ".mypy_cache", ".pytest_cache", ".ruff_cache", "dist", "build", ".next",
    "target", ".agents", ".idea", ".vscode", ".gradle", "coverage", ".tox",
    "vendor", ".terraform",
}

# Files whose mere contents are secret-bearing — never read, never redact-and-read.
HARD_DENY_GLOBS = [
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx",
    "credentials*", "secrets*", "id_rsa*", "id_ed25519*", "*.keystore",
    "*.jks", ".npmrc", ".pypirc",
]

MANIFEST_FILES = [
    "package.json", "requirements.txt", "pyproject.toml", "setup.py",
    "go.mod", "Cargo.toml", "pom.xml", "build.gradle", "Gemfile",
    "composer.json", "pubspec.yaml",
]

# (pattern, replacement) — applied to every file body before it leaves this module.
SECRET_PATTERNS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_ACCESS_KEY]"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
     "[REDACTED_PRIVATE_KEY_HEADER]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
     "[REDACTED_JWT]"),
    (re.compile(
        r"(?i)\b(api[_-]?key|secret|token|password|passwd|access[_-]?key)\b"
        r"\s*[:=]\s*['\"]?([A-Za-z0-9_\-/+]{16,})['\"]?"),
     r"\1=[REDACTED_SECRET]"),
]

SOURCE_EXTS = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rb", ".java", ".rs"}

_SYMBOL_RES = [
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?def\s+([A-Za-z_]\w*)"),       # py
    re.compile(r"^\s*(?:export\s+)?class\s+([A-Za-z_]\w*)"),                  # py/ts/java
    re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_]\w*)"),  # js/ts
    re.compile(r"^\s*func\s+([A-Za-z_]\w*)"),                                 # go
]


def redact(text: str) -> tuple[str, list[str]]:
    """Return (redacted_text, list_of_redaction_labels)."""
    found: list[str] = []
    out = text
    for pattern, repl in SECRET_PATTERNS:
        if pattern.search(out):
            found.append(repl if repl.startswith("[") else "[REDACTED_SECRET]")
            out = pattern.sub(repl, out)
    return out, found


def is_denied(path: Path) -> bool:
    name = path.name
    return any(fnmatch.fnmatch(name, glob) for glob in HARD_DENY_GLOBS)


@dataclass
class ContextGatherer:
    root: Path
    cfg: ContextConfig = field(default_factory=ContextConfig)
    redactions: list[str] = field(default_factory=list)

    # --- Layer 2: on-demand file reads ------------------------------------
    def read_file(self, relpath: str) -> str:
        """Read a project file safely: deny secret paths, redact, cap lines."""
        target = (self.root / relpath).resolve()
        if not str(target).startswith(str(self.root.resolve())):
            raise PermissionError(f"Refusing to read outside the project root: {relpath}")
        if is_denied(target):
            raise PermissionError(f"Refusing to read secret-bearing file: {relpath}")
        if not target.is_file():
            raise FileNotFoundError(relpath)

        lines = target.read_text(errors="replace").splitlines()
        truncated = len(lines) > self.cfg.max_lines_per_file
        body = "\n".join(lines[: self.cfg.max_lines_per_file])
        if truncated:
            body += f"\n... [truncated at {self.cfg.max_lines_per_file} lines]"
        clean, found = redact(body)
        if found:
            self.redactions.append(f"{relpath}: {', '.join(sorted(set(found)))}")
        return clean

    # --- Layer 1: cheap, always-loaded summary ----------------------------
    def tree(self) -> str:
        entries: list[str] = []
        max_entries = self.cfg.tree_max_entries
        root = self.root

        def walk(d: Path, depth: int) -> None:
            if depth > self.cfg.tree_depth or len(entries) >= max_entries:
                return
            try:
                children = sorted(d.iterdir(), key=lambda p: (p.is_file(), p.name))
            except OSError:
                return
            for child in children:
                if len(entries) >= max_entries:
                    entries.append("  ... [truncated]")
                    return
                if child.name in NOISE_DIRS or child.name.startswith("."):
                    if child.name not in MANIFEST_FILES:
                        continue
                rel = child.relative_to(root)
                indent = "  " * (len(rel.parts) - 1)
                entries.append(f"{indent}{child.name}{'/' if child.is_dir() else ''}")
                if child.is_dir():
                    walk(child, depth + 1)

        walk(root, 1)
        return "\n".join(entries)

    def manifests(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in MANIFEST_FILES:
            p = self.root / name
            if p.is_file():
                clean, _ = redact(p.read_text(errors="replace"))
                out[name] = clean
        return out

    def readme_head(self) -> str:
        for name in ("README.md", "README.rst", "README.txt", "readme.md"):
            p = self.root / name
            if p.is_file():
                lines = p.read_text(errors="replace").splitlines()
                return "\n".join(lines[: self.cfg.readme_head_lines])
        return ""

    def symbol_index(self, max_files: int = 80, max_symbols: int = 400) -> str:
        """Compact symbol summary across source files (cheap ctags substitute)."""
        lines: list[str] = []
        count = 0
        for path in sorted(self._iter_source_files()):
            if count >= max_files or len(lines) >= max_symbols:
                break
            symbols: list[str] = []
            try:
                for raw in path.read_text(errors="replace").splitlines():
                    for rx in _SYMBOL_RES:
                        m = rx.match(raw)
                        if m:
                            symbols.append(m.group(1))
                            break
            except OSError:
                continue
            if symbols:
                rel = path.relative_to(self.root)
                lines.append(f"{rel}: {', '.join(symbols[:25])}")
                count += 1
        return "\n".join(lines)

    def _iter_source_files(self):
        for path in self.root.rglob("*"):
            if not path.is_file() or path.suffix not in SOURCE_EXTS:
                continue
            if any(part in NOISE_DIRS for part in path.parts):
                continue
            if is_denied(path):
                continue
            yield path

    def repo_map(self) -> str:
        """The Layer-1 bundle agents see by default."""
        sections = [f"## Directory tree\n{self.tree()}"]
        manifests = self.manifests()
        if manifests:
            joined = "\n\n".join(f"### {n}\n{c}" for n, c in manifests.items())
            sections.append(f"## Manifests\n{joined}")
        readme = self.readme_head()
        if readme:
            sections.append(f"## README (head)\n{readme}")
        symbols = self.symbol_index()
        if symbols:
            sections.append(f"## Symbol index\n{symbols}")
        return "\n\n".join(sections)
