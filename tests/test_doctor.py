"""A tool version probe must leave a caller's workspace untouched."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from wirewitness.cli import doctor


@unittest.skipUnless(os.name == "posix", "uses a POSIX tool wrapper")
class DoctorTests(unittest.TestCase):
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
