from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agentic_sdlc.code_writer import apply_implementation, parse_implementation

IMPL = """# Implementation

Some prose.

src/app.py
```python
def main():
    return 42
```

More notes.

pkg/util.js
```javascript
export const x = 1;
```

Here is an illustrative snippet (no path above):
```bash
echo hi
```
"""


class ParseTests(unittest.TestCase):
    def test_parses_paths_and_bodies(self) -> None:
        files = parse_implementation(IMPL)
        paths = {f.path for f in files}
        self.assertIn("src/app.py", paths)
        self.assertIn("pkg/util.js", paths)
        # the path-less snippet is ignored
        self.assertNotIn("echo hi", "".join(p for p in paths))
        self.assertEqual(len(files), 2)

    def test_body_content(self) -> None:
        files = {f.path: f.content for f in parse_implementation(IMPL)}
        self.assertIn("return 42", files["src/app.py"])


class ApplyTests(unittest.TestCase):
    def test_writes_files_to_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = apply_implementation(IMPL, root)
            self.assertEqual(sorted(result.written), ["pkg/util.js", "src/app.py"])
            self.assertTrue((root / "src" / "app.py").exists())
            self.assertIn("return 42", (root / "src" / "app.py").read_text())

    def test_rejects_unsafe_paths(self) -> None:
        md = "/etc/passwd\n```\nx\n```\n\n../escape.py\n```\ny\n```\n"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = apply_implementation(md, root)
            self.assertEqual(result.written, [])
            self.assertEqual(len(result.skipped), 2)


if __name__ == "__main__":
    unittest.main()
