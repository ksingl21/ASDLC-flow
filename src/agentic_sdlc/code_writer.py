"""Turn the Developer's `implementation.md` into real files on disk.

The Developer (inline backend) emits, for each file, a path on the line above a
fenced code block:

    path/to/file.py
    ```python
    # full file contents
    ```

This module parses those blocks and writes the files into the worktree, jailed
to the project root (no absolute paths, no `..` escapes).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# A path-looking token: no spaces, has a slash or a dotted extension. A leading
# "/" is allowed so absolute paths are recognized and then explicitly rejected by
# `_safe_relpath` (the single safety chokepoint) rather than silently ignored.
_PATH_RE = re.compile(r"^[A-Za-z0-9_./][A-Za-z0-9_./\-]*$")
_LANG_HINTS = {
    "python", "py", "javascript", "js", "ts", "typescript", "tsx", "jsx",
    "go", "rust", "rs", "java", "ruby", "rb", "bash", "sh", "shell", "json",
    "yaml", "yml", "toml", "html", "css", "sql", "text", "diff", "",
}


@dataclass
class ParsedFile:
    path: str
    content: str


@dataclass
class WriteResult:
    written: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _clean_path_candidate(line: str) -> str:
    s = line.strip()
    # Strip common markdown / prose decoration.
    s = s.strip("`*_ ")
    for prefix in ("file:", "path:", "filename:", "#", "//"):
        if s.lower().startswith(prefix):
            s = s[len(prefix):].strip()
    s = s.strip("`*_ ")
    return s


def _looks_like_path(s: str) -> bool:
    if not s or len(s) > 200 or s.lower() in _LANG_HINTS:
        return False
    if not _PATH_RE.match(s):
        return False
    return "/" in s or "." in s


def _path_above(lines: list[str], fence_idx: int) -> str | None:
    k = fence_idx - 1
    while k >= 0 and not lines[k].strip():
        k -= 1
    if k < 0:
        return None
    candidate = _clean_path_candidate(lines[k])
    return candidate if _looks_like_path(candidate) else None


def parse_implementation(md: str) -> list[ParsedFile]:
    lines = md.splitlines()
    files: list[ParsedFile] = []
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("```"):
            j = i + 1
            body: list[str] = []
            while j < len(lines) and not lines[j].lstrip().startswith("```"):
                body.append(lines[j])
                j += 1
            path = _path_above(lines, i)
            if path is None and body:
                # Fallback: a leading comment line like "# path/to/file.py".
                first = _clean_path_candidate(body[0])
                if _looks_like_path(first):
                    path = first
                    body = body[1:]
            if path:
                files.append(ParsedFile(path=path, content="\n".join(body)))
            i = j + 1
        else:
            i += 1
    return files


def _safe_relpath(path: str, root: Path) -> Path | None:
    p = Path(path)
    if p.is_absolute():
        return None
    target = (root / p).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return p


def apply_implementation(md: str, root: Path) -> WriteResult:
    """Write every parsed file block into `root`. Returns what was written/skipped."""
    result = WriteResult()
    for parsed in parse_implementation(md):
        rel = _safe_relpath(parsed.path, root)
        if rel is None:
            result.skipped.append(parsed.path)
            continue
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        content = parsed.content
        if not content.endswith("\n"):
            content += "\n"
        target.write_text(content)
        result.written.append(str(rel))
    return result
