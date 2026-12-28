"""Tool wrappers and synthesis must tolerate spaces and leave the caller's files alone."""

import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wirewitness.cli import doctor
from wirewitness.validation import ice40


@unittest.skipUnless(os.name == "posix", "uses a POSIX tool wrapper")
class DoctorTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("yosys"), "requires Yosys with synth_ice40")
    def test_abc_temporary_files_in_a_spaced_directory(self):
        root = Path(__file__).resolve().parents[1]
        monitor = (root / "docs/evidence/stream_fifo/bundle/monitor.sv").read_text()
        with tempfile.TemporaryDirectory(prefix="ww synthesis jobs ") as name:
            with patch.object(tempfile, "tempdir", name), patch.dict(os.environ, TMPDIR=name):
                result = ice40(monitor, timeout=300)
                self.assertEqual(os.environ["TMPDIR"], name)
            self.assertGreater(result["lut4"], 0)
            self.assertGreater(result["ff"], 0)
            self.assertEqual(list(Path(name).iterdir()), [])

    def test_kernel_without_confined_reader_is_incomplete(self):
        tools = unittest.mock.Mock(returncode=0, stdout="tool version", stderr="")

        class Legacy(list):
            replay_hash = None

        answers = Legacy([[1, 0, 0, 0], [0], [0], [1, 2, 0, 0], [1, 3, 0, 0], [0]])
        out = io.StringIO()
        with (
            patch("wirewitness.cli.shutil.which", return_value="/example/tool"),
            patch("wirewitness.cli.subprocess.run", return_value=tools),
            patch("wirewitness.cli.proof.executable", return_value=Path("/example/kernel")),
            patch("wirewitness.cli.replay.executable", return_value=None),
            patch("wirewitness.cli.proof.check", return_value=answers),
            redirect_stdout(out),
        ):
            self.assertEqual(doctor(), 1)
        self.assertIn("Install wirewitness-replay", out.getvalue())
        self.assertNotIn("Confined replay passed", out.getvalue())

    def test_local_wrapper_does_not_use_callers_home_or_workspace(self):
        with tempfile.TemporaryDirectory(prefix="ww user files ") as name:
            root = Path(name)
            work = root / "work"
            work.mkdir()
            wrapper = work / "local version"
            wrapper.write_text(
                "#!/bin/sh\n"
                'test "$HOME" = . || exit 3\n'
                'test "$PWD" != "$CALLER" || exit 4\n'
                'mkdir -p "$HOME/cache" || exit 5\n'
                'if [ "$1" = "--version" ]; then echo diagnostic >&2; exit 7; fi\n'
                'echo "tool version 1"\n'
            )
            wrapper.chmod(0o755)
            output = io.StringIO()
            caller = Path.cwd()
            try:
                os.chdir(work)
                with (
                    patch.object(tempfile, "tempdir", str(root)),
                    patch.dict(os.environ, CALLER=str(work.resolve())),
                    patch("wirewitness.cli.shutil.which", return_value="./local version"),
                    patch("wirewitness.cli.proof.executable", return_value=None),
                    redirect_stdout(output),
                ):
                    doctor()
            finally:
                os.chdir(caller)
            self.assertEqual(list(work.iterdir()), [wrapper])
            self.assertEqual(list(root.iterdir()), [work])
            self.assertEqual(output.getvalue().count("tool version 1"), 4)
            self.assertIn("version check exited 7 (optional)", output.getvalue())
            self.assertNotIn("diagnostic", output.getvalue())
