from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load_script(name: str):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


patcher = load_script("patch-generated-runtime.py")


class GeneratedPatchTests(unittest.TestCase):
    old = "prefix this.appendULeb(32768) suffix"
    new = "this.appendULeb(65535)"

    def apply(self, contents: str):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "generated.js"
        path.write_text(contents, encoding="utf-8")
        report = patcher.patch_text(
            path,
            "fixture",
            patcher.re.escape("this.appendULeb(32768)"),
            self.new,
            1,
        )
        return path.read_text(encoding="utf-8"), report

    def test_unpatched_fixture(self):
        contents, report = self.apply(self.old)
        self.assertEqual(contents, f"prefix {self.new} suffix")
        self.assertEqual(report["status"], "patched")

    def test_already_patched_fixture(self):
        contents, report = self.apply(f"prefix {self.new} suffix")
        self.assertEqual(contents, f"prefix {self.new} suffix")
        self.assertEqual(report["status"], "already-patched")

    def test_changed_pattern_fails(self):
        with self.assertRaises(RuntimeError):
            self.apply("prefix this.appendULeb(12345) suffix")

    def test_duplicate_pattern_fails(self):
        with self.assertRaises(RuntimeError):
            self.apply(f"{self.old}\n{self.old}")


if __name__ == "__main__":
    unittest.main()
