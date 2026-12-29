"""Regression tests for partial writes and pinned development dependencies."""

import json
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "benchmarks")]
import deps
import dom_fixture
from run import obtain

from wirewitness.common import Error


class RTLSourceTests(unittest.TestCase):
    meta = json.loads((ROOT / "benchmarks/sources.json").read_bytes())["ibex_counter"]

    def test_unavailable_raw_host_uses_same_revision_and_verifies_cache(self):
        rtl = b"module ibex_counter; endmodule\n"
        meta = dict(self.meta, sha256=sha256(rtl).hexdigest())
        unavailable = subprocess.CalledProcessError(22, ["curl"], stderr=b"HTTP 503")
        with (
            tempfile.TemporaryDirectory() as root,
            patch("subprocess.check_output", side_effect=[unavailable, rtl]) as fetch,
        ):
            cache = Path(root)
            self.assertEqual(obtain(meta, cache), rtl.decode())
            primary, fallback = [call.args[0] for call in fetch.call_args_list]
            self.assertEqual(
                primary[-1],
                f"https://raw.githubusercontent.com/{meta['repo']}/{meta['rev']}/{meta['file']}",
            )
            self.assertEqual(fallback[:-3], primary[:-1])
            self.assertEqual(int(primary[primary.index("--max-filesize") + 1]), 1 << 20)
            self.assertEqual(
                fallback[-3:],
                [
                    "--header",
                    "Accept: application/vnd.github.raw+json",
                    f"https://api.github.com/repos/{meta['repo']}/contents/{meta['file']}?ref={meta['rev']}",
                ],
            )
            path = cache / "ibex_counter.sv"
            self.assertEqual(path.read_bytes(), rtl)
            self.assertEqual(obtain(meta, cache), rtl.decode())
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(Error, "Source hash mismatch"):
                obtain(meta, cache)
            self.assertEqual(path.read_bytes(), b"changed")
            self.assertEqual(fetch.call_count, 2)

    def test_bad_source_is_terminal_on_either_host(self):
        for responses in ([b"wrong"], [subprocess.CalledProcessError(22, ["curl"]), b"wrong"]):
            with (
                self.subTest(transfers=len(responses)),
                tempfile.TemporaryDirectory() as root,
                patch("subprocess.check_output", side_effect=responses) as fetch,
            ):
                with self.assertRaisesRegex(Error, "Source hash mismatch"):
                    obtain(self.meta, Path(root))
                self.assertEqual(fetch.call_count, len(responses))
                self.assertEqual(list(Path(root).iterdir()), [])

    def test_partial_oversize_or_certificate_error_cannot_trigger_fallback(self):
        for code, body in ((18, b""), (28, b"partial"), (63, b""), (60, b"")):
            failure = subprocess.CalledProcessError(code, ["curl"], output=body)
            with (
                self.subTest(code=code),
                tempfile.TemporaryDirectory() as root,
                patch("subprocess.check_output", side_effect=failure) as fetch,
            ):
                with self.assertRaises(subprocess.CalledProcessError):
                    obtain(self.meta, Path(root))
                self.assertEqual(fetch.call_count, 1)
                self.assertEqual(list(Path(root).iterdir()), [])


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
