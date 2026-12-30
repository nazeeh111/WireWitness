"""A sibling output is safe. A new child would invalidate existing evidence."""

import tempfile
import unittest
from pathlib import Path

from wirewitness.common import Error, canonical
from wirewitness.engine import read_files, write_files


class OutputPaths(unittest.TestCase):
    def test_sibling_and_nested(self):
        with tempfile.TemporaryDirectory(prefix="ww bundle ") as root:
            base = Path(root)
            original = base / "evidence"
            files = {"example": b"preserve"}
            write_files(original, {}, files)
            link = base / "alias"
            link.symlink_to(original, target_is_directory=True)
            for path in [original / "next", link / "runs/next", original / "missing/../../other"]:
                with self.subTest(path=path), self.assertRaises(Error):
                    write_files(path, {}, files)
                self.assertEqual(read_files(original, {}), files)
            self.assertFalse((base / "other").exists())
            for marker in [b"unrelated", canonical({"format": "other"})]:
                (base / "manifest.json").write_bytes(marker)
                sibling = base / str(len(marker)) / "ok"
                write_files(sibling, {}, files)
                self.assertEqual(read_files(sibling, {}), files)
                self.assertEqual((base / "manifest.json").read_bytes(), marker)

    def test_comparison_index(self):
        with tempfile.TemporaryDirectory(prefix="ww index ") as root:
            parent = Path(root)
            files = {"report.json": canonical({"format": "wirewitness.variants/1"})}
            write_files(parent / "index", {}, files)
            with self.assertRaisesRegex(Error, "outside"):
                write_files(parent / "next", {}, files)
            self.assertEqual(read_files(parent / "index", {}), files)
            self.assertFalse((parent / "next").exists())
