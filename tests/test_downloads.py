"""Regression tests for partial writes and pinned development dependencies."""

import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import deps
import dom_fixture


class DownloadTests(unittest.TestCase):
    def test_failed_transfer_does_not_poison_cache(self):
        payload = b"pinned bytes"
        calls = []

        def transfer(args, *, stdout, check):
            calls.append(args)
            if len(calls) == 1:
                stdout.write(b"truncated")
                raise subprocess.CalledProcessError(22, args)
            stdout.write(payload)
            stdout.flush()

        with (
            tempfile.TemporaryDirectory() as root,
            patch.object(deps.subprocess, "run", transfer),
            patch.object(dom_fixture, "SHA", sha256(payload).hexdigest()),
        ):
            path = Path(root) / "file"
            dom_fixture.install(path)
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual([path], list(Path(root).iterdir()))
            dom_fixture.install(path)
            self.assertEqual(len(calls), 2)
            self.assertIn(dom_fixture.REF, calls[1][-1])
            self.assertIn("application/vnd.github.raw+json", calls[1][-2])

    def test_wrong_digest_is_terminal_and_existing_files_survive(self):
        with tempfile.TemporaryDirectory() as root, patch.object(deps.subprocess, "run") as fetch:
            path = Path(root) / "file"
            with self.assertRaisesRegex(SystemExit, "Digest mismatch"):
                dom_fixture.install(path)
            self.assertFalse(path.exists())
            path.write_bytes(b"local")
            with self.assertRaisesRegex(SystemExit, "Digest mismatch"):
                dom_fixture.install(path)
            self.assertEqual(path.read_bytes(), b"local")
            self.assertEqual(fetch.call_count, 1)
