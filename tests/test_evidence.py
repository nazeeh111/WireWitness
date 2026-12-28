"""Mutate claims, update all untrusted digests, and demand fresh replay."""

import copy
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from wirewitness import proof
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import Project, manifest, read_files, verify_bundle, write_bundle, write_files
from wirewitness.obligations import Problem, materialize
from wirewitness.spec import load_project
from wirewitness.viewer import archive

TIME = 300
TOOLS = all(shutil.which(x) for x in ("yosys", "iverilog", "vvp", "z3"))


def rewrite(directory, files, binding):
    for name, value in files.items():
        (directory / name).write_bytes(value)
    (directory / "manifest.json").write_bytes(canonical(manifest(binding, files)))


class EvidenceTests(unittest.TestCase):
    def test_replay_size_and_name_limits_apply_before_creating_output(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root) / "nested/path"
            cases = (
                ({"manifest.json": b"{}"}, Error, "name"),
                ({"ok": b"1", "../bad": b"x"}, Error, "name"),
                ({str(i): b"x" for i in range(25)}, Limit, "byte limit"),
                ({"report": b"x" * 513}, Limit, "replay size"),
                ({"a": b"x" * 510, "b": b"x" * 91}, Limit, "byte limit"),
            )
            with patch.multiple("wirewitness.engine", MAX_FILE_BYTES=512, MAX_BUNDLE_BYTES=600):
                for files, kind, why in cases:
                    with self.subTest(why=why), self.assertRaisesRegex(kind, why):
                        write_files(out, {}, files)
                    self.assertFalse(out.parent.exists())
                files = {"a": b"x" * 512, "b": b"x" * 88}
                write_files(out, {}, files)
                self.assertEqual(read_files(out, {}), files)

    def test_missing_machine_does_not_fall_back(self):
        with (
            patch.dict(os.environ, WIREWITNESS_KERNEL="this-checker-does-not-exist"),
            self.assertRaisesRegex(Error, "missing"),
        ):
            proof.check([Problem("deny", ["1"], [1], [], 0)])

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle kernel")
    def test_native_quantifier_and_rejections(self):
        # x & !x requires a split in this abstract domain.
        p = Problem("inconsistent", ["x"], [2], [(0, 0), (0, 1), (2, 2)], 3)
        self.assertEqual(proof.check([p], timeout=TIME), [[1, 0, 0, 0]])
        with self.assertRaises(Error):
            proof.check([p], [[0]], timeout=TIME)
        # A real model x=true cannot be removed by splitting twice on x.
        with self.assertRaises(Error):
            proof.check(
                [Problem("false statement", ["x"], [2], [], 0)], [[1, 0, 0, 1, 0, 0, 0]], timeout=TIME
            )
        with self.assertRaises(Error):
            proof.check([p], timeout=TIME, limit=1)
        for broken in ([0, 1], [1], [1, 0, 0], [1, True, 0, 0], [1, 1, 0, 0], [0.0], ["0"]):
            with self.assertRaises(Error):
                proof.check([p], [broken], timeout=TIME)


@unittest.skipUnless(TOOLS and proof.executable(), "requires native kernel, Yosys, Z3 and Icarus")
class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.cfg, cls.src = load_project(EXAMPLES / "mailbox.json")
        cls.project = Project(cls.cfg, cls.src, seconds=TIME)
        result = cls.project.search(Budget(TIME))
        result.certify(timeout=TIME)
        cls.result = result
        cls.out = cls.root / "good"
        write_bundle(cls.out, result)
        cls.files = {f.name: f.read_bytes() for f in cls.out.iterdir() if f.name != "manifest.json"}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_fresh_replay_without_search(self):
        project = Project(self.cfg, self.src, seconds=TIME)
        with patch("wirewitness.solver.Oracle.sat", side_effect=AssertionError("unexpected solver")):
            check = verify_bundle(project, self.out, eda=True, timeout=TIME)
        self.assertEqual(check.cost, 2)
        self.assertTrue(check.eda["monitor_replay"])
        with self.assertRaisesRegex(Error, "exists"):
            write_bundle(self.out, check)
        self.assertEqual((self.out / "closed.ww").read_bytes(), self.files["closed.ww"])

    def test_archived_browser_bundle_is_replayable(self):
        payload = archive(self.files)
        self.assertEqual(payload, archive(dict(reversed(list(self.files.items())))))
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            with ZipFile(io.BytesIO(payload)) as z:
                self.assertNotIn("report.html", z.namelist())
                for f in z.namelist():
                    (tmp / f).write_bytes(z.read(f))
            self.assertEqual(verify_bundle(self.project, tmp, eda=False, timeout=TIME).cost, 2)

    def test_replay_historical_report_still_requires_the_same_price(self):
        for version, cost, accept in (
            ("0.1.0", 2, True),
            ("0.1.1", 2, True),
            ("0.2.0", 2, True),
            ("0.3.0", 2, True),
            ("0.4.0.dev0", 2, True),
            ("0.4.0", 2, True),
            ("0.5.0.dev0", 2, True),
            ("0.5.0", 2, True),
            ("0.6.0.dev0", 2, True),
            ("0.6.0", 2, True),
            ("0.7.0.dev0", 2, True),
            ("0.7.0", 2, True),
            ("0.8.0", 2, True),
            ("0.9.0", 2, True),
            ("0.10.0", 2, True),
            ("0.1.0", 0, False),
            ("0.1.1", 0, False),
            ("0.2.0", 0, False),
            ("0.3.0", 0, False),
            ("0.4.0.dev0", 0, False),
            ("0.4.0", 0, False),
            ("0.5.0.dev0", 0, False),
            ("0.5.0", 0, False),
            ("0.6.0.dev0", 0, False),
            ("0.6.0", 0, False),
            ("0.7.0.dev0", 0, False),
            ("0.7.0", 0, False),
            ("0.8.0", 0, False),
            ("0.9.0", 0, False),
            ("0.10.0", 0, False),
            ("other", 2, False),
        ):
            with self.subTest(version=version, cost=cost), tempfile.TemporaryDirectory() as tmp:
                files = dict(self.files)
                report = json.loads(files["report.json"])
                files["report.json"] = canonical({**report, "version": version, "cost": cost})
                files["report.html"] = self.result.render(files)
                path = Path(tmp)
                rewrite(path, files, self.project.binding)
                if accept:
                    result = verify_bundle(self.project, path, eda=False, timeout=TIME)
                    self.assertEqual(result.cost, 2)
                else:
                    with self.assertRaisesRegex(Error, "Regenerated report"):
                        verify_bundle(self.project, path, eda=False, timeout=TIME)

    def test_rehashing_does_not_authenticate_code_or_price(self):
        for name in (
            "monitor.sv",
            "instrumented.sv",
            "check.ys",
            "report.html",
            "closed.ww",
            "report.json",
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory)
                files = dict(self.files)
                if name == "report.json":
                    doc = json.loads(files[name])
                    doc["cost"] = 0
                    files[name] = canonical(doc)
                elif name == "monitor.sv":
                    files[name] = files[name].replace(b"valid &&", b"valid ||")
                    self.assertNotEqual(self.files[name], files[name])
                else:
                    files[name] += b"\n// stale or forged\n"
                rewrite(path, files, self.project.binding)
                with self.assertRaisesRegex(Error, "Regenerated|viewer differs"):
                    verify_bundle(self.project, path, eda=False, timeout=TIME)

    def test_edited_witness_and_wrong_detector_are_refused_by_native_code(self):
        r = copy.deepcopy(self.result.record)
        r["pairs"][0]["bad"] = r["pairs"][0]["clear"]
        _, _, problems = materialize(self.project.window, r)
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check(problems, timeout=TIME)
        r = copy.deepcopy(self.result.record)
        r["detector"]["root"] *= -1
        _, _, problems = materialize(self.project.window, r)
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check(problems, timeout=TIME)

    def test_forged_cut_and_forced_conclusion(self):
        for target, value in [
            ("selected", []),
            ("selected", None),
            ("selected", [False, 1]),
            ("samples", {}),
            ("rewrites", [[4, 4, []]]),
            ("pairs", []),
            ("cut", True),
        ]:
            r = copy.deepcopy(self.result.record)
            r[target] = value
            with self.subTest(target=target), self.assertRaises(Error):
                materialize(self.project.window, r)

    def test_source_and_artifact_identity(self):
        modified = Project({**self.cfg, "budget": 4}, self.src, design=self.project.design)
        with self.assertRaisesRegex(Error, "changed"):
            verify_bundle(modified, self.out, timeout=TIME)
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            rewrite(tmp, self.files, self.project.binding)
            (tmp / "extra").symlink_to(self.out / "proof.json")
            with self.assertRaisesRegex(Error, "linked"):
                verify_bundle(self.project, tmp, timeout=TIME)
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            rewrite(
                tmp, {k: v for k, v in self.files.items() if k != "proof.json"}, self.project.binding
            )
            with self.assertRaisesRegex(Error, "complete native"):
                verify_bundle(self.project, tmp, timeout=TIME)


if __name__ == "__main__":
    unittest.main()
