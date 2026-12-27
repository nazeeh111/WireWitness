"""Require fail-closed pairing, exact transcript bytes and truthful provenance."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wirewitness import cli, proof, replay
from wirewitness.common import Budget, Error, Limit, canonical, digest
from wirewitness.engine import verify_artifacts
from wirewitness.obligations import Problem

ROOT = Path(__file__).resolve().parents[1]
MAILBOX = ROOT / "docs/evidence/mailbox/closed.ww"
CONTROL = b"771 1\n1 0 0 0 1 1\n"
TREE = [1, 0, 0, 0]
REPLY = "1 0\n0\n0\nCLOSED\n"


class Transport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ww replay tests ")
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.kernel = folder / "wirewitness-kernel"
        self.kernel.write_bytes(b"primary")
        self.reader = folder / replay.NAME
        self.reader.write_bytes(b"companion")
        self.reader.chmod(0o755)
        self.problem = Problem("contradiction", ["x"], [2], [(0, 0), (0, 1), (2, 2)], 3)
        for context in (
            patch.dict(os.environ),
            patch.object(proof, "executable", return_value=self.kernel),
            patch.object(proof, "execute", return_value=REPLY),
        ):
            context.start()
            self.addCleanup(context.stop)
        os.environ.pop("WIREWITNESS_REPLAY", None)
        os.environ.pop("WIREWITNESS_RUNNER", None)

    def process(self, code=0, stdout=b"", stderr=b""):
        return subprocess.CompletedProcess([str(self.reader)], code, stdout, stderr)

    def test_discovery_and_reverification_send_same_final_bytes(self):
        for prior in (None, [TREE]):
            with (
                self.subTest(prior=prior),
                patch("subprocess.run", side_effect=[self.process(1), self.process()]) as calls,
            ):
                checked = proof.check([self.problem], prior)
                files = proof.artifacts([self.problem], checked)
                control, replayed = calls.call_args_list
                self.assertEqual(control.kwargs["input"], CONTROL)
                self.assertEqual(replayed.args[0], [str(self.reader)])
                self.assertEqual(replayed.kwargs["input"], files["closed.ww"])
                self.assertNotEqual(replayed.kwargs["input"], proof.frame([self.problem]))
                self.assertGreaterEqual(control.kwargs["timeout"], replayed.kwargs["timeout"])
                receipt = json.loads(files["proof.json"])
                self.assertEqual(receipt["kernel_sha256"], digest(b"primary"))
                self.assertEqual(receipt["replay_sha256"], digest(b"companion"))
                self.assertEqual(receipt["transcript_sha256"], digest(files["closed.ww"]))

    def test_absent_legacy_pair_and_explicit_misconfiguration(self):
        self.reader.unlink()
        with patch("shutil.which", side_effect=AssertionError("do not search PATH")):
            trees = proof.check([self.problem])
            self.assertNotIn("replay_sha256", proof.receipt([self.problem], trees))
        for override in ("", str(self.reader)):
            with patch.dict(os.environ, WIREWITNESS_REPLAY=override), self.assertRaises(Error):
                proof.check([self.problem])
        self.reader.symlink_to(self.reader.parent / "missing")
        with self.assertRaisesRegex(Error, "non-executable"):
            proof.check([self.problem])

    def test_exit_status_output_and_timeout_matter(self):
        for control, response, issue in (
            (self.process(), None, "accepted a discovery"),
            (self.process(2), None, "expected rejection"),
            (self.process(1, b"ignored"), None, "Unexpected output"),
            (self.process(1), self.process(1), "rejected the transcript"),
            (self.process(1), self.process(2), "input error"),
            (self.process(1), self.process(-9), "status -9"),
            (self.process(1), self.process(stdout=b"CLOSED\n"), "Unexpected output"),
            (self.process(1), self.process(stderr=b"\xff"), "Unexpected output"),
        ):
            with (
                self.subTest(issue=issue),
                patch("subprocess.run", side_effect=[control, response]),
                self.assertRaisesRegex(Error, issue),
            ):
                proof.check([self.problem])
        with (
            patch("subprocess.run", side_effect=[self.process(1), subprocess.TimeoutExpired("x", 1)]),
            self.assertRaises(Limit),
        ):
            proof.check([self.problem])

    def test_replacement_during_replay(self):
        def replace(*args, **kwargs):
            if kwargs["input"] == CONTROL:
                return self.process(1)
            self.reader.write_bytes(b"different")
            return self.process()

        with patch("subprocess.run", side_effect=replace), self.assertRaisesRegex(Error, "changed"):
            proof.check([self.problem])

    def test_standalone_needs_only_the_replay_binary(self):
        output = io.StringIO()
        with (
            patch.object(proof, "executable", return_value=None),
            patch.dict(os.environ, WIREWITNESS_REPLAY=str(self.reader)),
            patch("subprocess.run", side_effect=[self.process(1), self.process()]) as calls,
            redirect_stdout(output),
        ):
            self.assertEqual(cli.main(["replay", str(MAILBOX), "--json"]), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["scope"], "transcript")
        self.assertEqual(report["transcript_sha256"], digest(MAILBOX.read_bytes()))
        self.assertEqual(report["replay_sha256"], digest(b"companion"))
        self.assertEqual(calls.call_args.kwargs["input"], MAILBOX.read_bytes())
        with self.assertRaises(Limit):
            replay.transcript(MAILBOX, self.kernel, 60, MAILBOX.stat().st_size - 1)

    def test_standalone_path_lookup_does_not_pair_unrelated_installations(self):
        other = self.reader.parent / "separate bin"
        other.mkdir()
        reader = self.reader.rename(other / replay.NAME)
        with (
            patch.dict(os.environ, PATH=str(other)),
            patch("subprocess.run", side_effect=[self.process(1), self.process()]) as calls,
            redirect_stdout(io.StringIO()),
        ):
            self.assertIsNone(proof.check([self.problem]).replay_hash)
            calls.assert_not_called()
            self.assertEqual(cli.main(["replay", str(MAILBOX)]), 0)
            self.assertEqual(calls.call_args.args[0], [str(reader)])
            with patch.dict(os.environ, WIREWITNESS_REPLAY=str(self.reader)), self.assertRaises(Error):
                replay.transcript(MAILBOX, self.kernel, 60, 4096)

    def test_receipt_metadata_never_replaces_the_actual_replay(self):
        class Experiment:
            problems = (self.problem,)

            def certify(result, trees, timeout):
                result.answers = proof.check(result.problems, trees, timeout)

            def files(result):
                return {**proof.artifacts(result.problems, result.answers), "report.json": b"{}"}

        result = Experiment()
        legacy = proof.Checked([TREE], "c" * 64, digest(proof.frame(result.problems, [TREE])))
        old = {**proof.artifacts(result.problems, legacy), "report.json": b"{}"}
        record = json.loads(old["proof.json"])
        new = {**old, "proof.json": canonical({**record, "replay_sha256": "a" * 64})}
        for bundle in (old, new):
            with patch("subprocess.run", side_effect=[self.process(1), self.process()]) as calls:
                verify_artifacts(result, bundle, 90)
            self.assertEqual(calls.call_args.kwargs["input"], old["closed.ww"])
        for bad in (None, 0, {}, "g" * 64, "f" * 63):
            broken = canonical({**record, "replay_sha256": bad})
            with self.subTest(bad=bad), self.assertRaisesRegex(Error, "Invalid replay digest"):
                verify_artifacts(result, {**old, "proof.json": broken}, 90)
        self.reader.unlink()
        verify_artifacts(result, old, 90)
        with self.assertRaisesRegex(Error, "also requires"):
            verify_artifacts(result, new, 90)


@unittest.skipUnless(replay.executable(proof.executable()), "requires the native replay checker")
class Native(unittest.TestCase):
    def test_mailbox_and_late_garbage(self):
        reader = replay.executable(proof.executable())
        frame = MAILBOX.read_bytes()
        self.assertEqual(replay.check(reader, frame, Budget(120)), digest(reader.read_bytes()))
        with tempfile.TemporaryDirectory() as td, redirect_stderr(io.StringIO()) as status:
            path = Path(td) / "closed.ww"
            path.write_bytes(frame + b"0\n")
            self.assertEqual(cli.main(["replay", str(path)]), 2)
            self.assertIn("rejected the transcript", status.getvalue())
