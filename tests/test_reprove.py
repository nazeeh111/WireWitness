"""Controls for the full dependency rebuild. No compiler or network required."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_evidence
import reprove


def fixture():
    """Only the Bazel fields used by the audit are present."""

    def action(step, label=""):
        return {"runner": "processwrapper-sandbox", "mnemonic": "Rattle" + step, "targetLabel": label}

    actions = [action("Logic", f"@@rattle+//bazel:checked_{os}logic") for os in ("", "linux_")]
    for name in reprove.LIBS:
        label = f"@@rattle+//library/{name}:{name}"
        actions.extend(
            action(kind, label) for kind in ("Contracts", "Bodies", "Typing", "Interface", "Theorem")
        )
        actions.append(action("Theorem", label + ".tests"))
    for package in ("kernel", "build/standalone"):
        label = f"//{package}:witness"
        actions.extend(action(kind, label) for kind in ("Bodies", "Theorem", "Verdict", "Publish"))
        actions.append(action("Theorem", label + ".tests"))
    return actions


def check(rows):
    data = "\n".join(json.dumps(row, indent=2) for row in rows)
    return reprove.check_actions(SimpleNamespace(read_text=lambda: data))


class ReproveTests(unittest.TestCase):
    def test_execution_log_rejections(self):
        rows = fixture()
        self.assertEqual(check(rows)["RattleTheorem"], 18)
        self.assertEqual(check(rows[::-1]), check(rows))
        for change in (
            [],
            rows[1:],
            rows[:-1],
            [rows[0], *rows[:1], *rows[2:]],
            [{**rows[0], "cacheHit": True}, *rows[1:]],
            [{**rows[0], "runner": "remote cache hit"}, *rows[1:]],
            [{**rows[0], "mnemonic": "RattleTake"}, *rows[1:]],
            [*rows[:-3], {**rows[-3], "targetLabel": "//kernel:witness"}, *rows[-2:]],
        ):
            with self.assertRaises(SystemExit):
                check(change)

    def test_actions_need_all_proof_targets(self):
        for kind in ("Contracts", "Theorem", "Typing", "Bodies", "Publish", "Interface"):
            rows = fixture()
            first, second, *_ = [r for r in rows if r["mnemonic"] == "Rattle" + kind]
            second["targetLabel"] = first["targetLabel"]
            with self.subTest(kind=kind), self.assertRaises(SystemExit):
                check(rows)
        rows = fixture()
        for row in rows:
            if row["targetLabel"].endswith("/std:std"):
                row["targetLabel"] = row["targetLabel"].split(":")[0]
        self.assertEqual(check(rows), check(fixture()))

    def test_fresh_comparison_requires_all_inputs_and_both_programs(self):
        evidence = ROOT / "docs/evidence"

        def read(name):
            return json.loads((evidence / (name + ".json")).read_bytes())

        record = read("reprove")
        pair = read("rattle"), read("replay")
        check_evidence.check_reproved(record, *pair)
        for field, key in (
            ("inputs", "kernel/src/main.rt"),
            ("replay_units", "specs/Lib.antt"),
            ("bazel_theorems", "kernel"),
            ("executables", "replay"),
            ("bazel_files", "MODULE.bazel"),
            ("library_theorems", "core"),
            ("bazel_executables", "kernel"),
            ("actions", "RattleTheorem"),
        ):
            bad = deepcopy(record)
            del bad[field][key]
            with self.subTest(field=field), self.assertRaises(SystemExit):
                check_evidence.check_reproved(bad, *pair)
        for field, bad_value in (
            ("upstream", "0" * 40),
            ("compiler", "0" * 64),
            ("release_comparison", 1),
            ("compiler_source", "local"),
        ):
            with self.subTest(field=field), self.assertRaises(SystemExit):
                check_evidence.check_reproved({**record, field: bad_value}, *pair)
        bad = deepcopy(record)
        bad["executables"]["kernel"] = bad["bazel_executables"]["kernel"]
        self.assertNotEqual(bad["executables"]["kernel"], record["executables"]["kernel"])
        with self.assertRaises(SystemExit):
            check_evidence.check_reproved(bad, *pair)

    def test_keep_existing_pair_before_fetch(self):
        with (
            patch.object(reprove.sys, "platform", "linux"),
            patch.object(reprove.platform, "machine", return_value="x86_64"),
            patch.object(reprove.deps, "checkout", side_effect=AssertionError("attempted fetch")),
            patch.object(reprove.sys, "argv", ["reprove", "--out", str(ROOT)]),
            patch("sys.stderr"),
            self.assertRaises(SystemExit) as failure,
        ):
            reprove.main()
        self.assertEqual(failure.exception.code, 2)

    def test_abbreviated_trust_flags_rejected_before_checkout(self):
        for module, args in (
            (reprove, ["--a", "--c"]),
            (reprove, ["--accept-community-compiler", "--c"]),
            (reprove.deps, ["--a"]),
        ):
            with (
                self.subTest(args=args),
                patch.object(reprove.sys, "platform", "linux"),
                patch.object(reprove.platform, "machine", return_value="x86_64"),
                patch.object(reprove.deps, "checkout", side_effect=AssertionError("attempted fetch")),
                patch.object(reprove.sys, "argv", ["driver", *args]),
                patch("sys.stderr"),
                self.assertRaises(SystemExit) as failure,
            ):
                module.main()
            self.assertEqual(failure.exception.code, 2)

    def test_install_examples_stop_on_failed_rebuild(self):
        guide = (ROOT / "docs/install.md").read_text()
        blocks = [block.split("```", 1)[0] for block in guide.split("```sh\n")[1:]]
        for command in ("make reprove JOBS=2", "make reprove-release JOBS=2"):
            [example] = [b for b in blocks if command in b]
            with self.subTest(command=command), TemporaryDirectory() as tmp:
                # Simulate a previous working installation and a failed rebuild.
                stale = Path(tmp) / "ww"
                stale.write_text("#!/bin/sh\necho ran >> used-old-pair\n")
                stale.chmod(0o755)
                stub = 'make() { if [ "$1" = "' + command.split()[1] + '" ]; then return 9; fi; }\n'
                result = subprocess.run(["/bin/sh", "-c", stub + example], cwd=tmp, check=False)
                self.assertEqual(result.returncode, 9)
                self.assertFalse((Path(tmp) / "used-old-pair").exists())

    def test_release_needs_an_explicit_compiler_choice(self):
        with (
            patch.object(reprove.sys, "platform", "linux"),
            patch.object(reprove.platform, "machine", return_value="x86_64"),
            patch.object(reprove.deps, "checkout", side_effect=AssertionError("attempted fetch")),
            patch.object(reprove.sys, "argv", ["reprove", "--compare-release"]),
            patch("sys.stderr"),
            self.assertRaises(SystemExit) as failure,
        ):
            reprove.main()
        self.assertEqual(failure.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
