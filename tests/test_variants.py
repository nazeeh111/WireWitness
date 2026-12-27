"""Check the residual cover circuit, concrete optima, and replay of a tied comparison."""

import itertools
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import proof, variants
from wirewitness.cli import EXAMPLES, main
from wirewitness.common import Budget, Error, canonical, digest
from wirewitness.engine import Project, manifest, read_files, verify_bundle
from wirewitness.spec import load_project
from wirewitness.viewer import offline

TIME = 300
EDA = all(shutil.which(name) for name in ("yosys", "z3", "iverilog", "vvp"))


class CoverageTests(unittest.TestCase):
    def test_nand_question_against_every_subset(self):
        # Include a redundant offer, equivalent rows, and an unused action.
        for prices in ([1, 1, 2, 1, 1], [8, 2, 5, 5, 3], [10**9] * 5):
            w = SimpleNamespace(actions=[SimpleNamespace(cost=c) for c in prices])
            pairs = [{"different": ids} for ids in ([0, 2, 3], [1, 2, 3], [0, 2, 3])]
            offers = range(len(prices))
            for bound in (0, 2, 9, 10**9, sum(prices)):
                residual = variants.Covers(w, pairs, bound)
                residual.exclude([0, 1])
                residual.exclude([3])
                q = residual.question()
                for bits in itertools.product((0, 1), repeat=len(prices)):
                    selected = {i for i in offers if bits[i]}
                    expected = (
                        sum(prices[i] for i in selected) <= bound
                        and all(selected.intersection(p["different"]) for p in pairs)
                        and selected not in ({0, 1}, {3})
                    )
                    values = [0, 1] + [bits[int(k.split(":")[1])] for k in q.inputs[2:]]
                    for a, b in q.gates:
                        values.append(not (values[a] and values[b]))
                    self.assertEqual(values[q.root], expected, (prices, bound, bits))

    def test_frontier_keeps_equal_counts_and_tradeoffs(self):
        plans = [
            {"bundle": i, "mapping": dict(zip(variants.RESOURCES, row))}
            for i, row in enumerate([(1, 3, 0, 0), (2, 2, 0, 0), (1, 3, 0, 0), (1, 3, 1, 0)])
        ]
        self.assertEqual(variants.area_frontier(plans), [0, 1, 2])


@unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
class EnumerationTests(unittest.TestCase):
    def test_refine_an_apparent_tie_and_reject_incomplete_proof(self):
        # The first collision differs on exactly one of the two inputs.
        # Buying that input alone fails. Either output alias suffices.
        project = Project(
            {
                "top": "t",
                "clock": "clk",
                "sources": ["t.sv"],
                "event": "y",
                "candidates": [{"name": k, "signals": [k], "cost": 1} for k in "yabz"],
            },
            {"t.sv": "module t(input clk,a,b,output y,z); assign y=a^b; assign z=y; endmodule"},
            seconds=TIME,
        )
        w = project.window
        plan, choices, complete = variants.enumerate_plans(w, Budget(TIME), 3)
        self.assertEqual((plan["cost"], choices, complete), (1, [[0], [3]], True))
        self.assertEqual(sorted(p["different"] for p in plan["pairs"]), [[0, 1, 3], [0, 2, 3]])
        self.assertIn(plan["pairs"][1]["tested"], ([1], [2]))
        capped = variants.enumerate_plans(w, Budget(TIME), 1)
        self.assertEqual(capped[1:], ([[0]], False))
        if proof.executable():
            covers = variants.Covers(w, plan["pairs"], 1)
            covers.exclude([0])
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([covers.question()], timeout=TIME)
            covers.exclude([3])
            proof.check([covers.question()], timeout=TIME)

    def test_constant_hidden_and_observed(self):
        cfg, src = load_project(EXAMPLES / "router.json")
        base = Project(cfg, src, seconds=TIME)
        for changes, expected in [
            ({"candidates": []}, None),
            ({"assume": ["!lost"]}, []),
            ({"observed": ["lost"]}, []),
        ]:
            w = Project({**cfg, **changes}, src, design=base.design).window
            _, choices, complete = variants.enumerate_plans(w, Budget(TIME), 1)
            self.assertEqual((choices, complete), ([expected], True))


@unittest.skipUnless(EDA and proof.executable(), "requires native checker and EDA tools")
class ComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cfg, src = load_project(EXAMPLES / "router.json")
        cfg["candidates"].append({"name": "Loss", "signals": ["lost"], "cost": 6, "max_age": 0})
        cls.project = Project(cfg, src, seconds=TIME)
        cls.file = cls.root / "router.wwproj"
        cls.file.write_bytes(
            canonical({"format": "wirewitness.project/1", "config": cfg, "sources": src})
        )
        cls.out = cls.root / "comparison"
        cls.report = variants.build(cls.project, cls.out, limit=2, timeout=TIME)

    def test_original_project_and_search_free_replay(self):
        self.assertEqual((self.report["cost"], self.report["coverage"]), (6, "complete"))
        self.assertEqual([p["selected"] for p in self.report["plans"]], [[2], [0, 1]])
        for p in self.report["plans"]:
            check = verify_bundle(
                self.project.fresh(), self.out / p["bundle"], eda=False, timeout=TIME
            )
            self.assertEqual(check.record["selected"], p["selected"])
        with (
            patch(
                "wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search on replay")
            ),
            redirect_stdout(StringIO()) as stdout,
        ):
            args = [
                "variants",
                str(self.file),
                "--replay",
                str(self.out),
                "--json",
                "--timeout",
                str(TIME),
            ]
            self.assertEqual(main(args), 0)
            self.assertEqual(json.loads(stdout.getvalue()), self.report)
        with self.assertRaisesRegex(Error, "fresh"):
            variants.build(self.project, self.out, timeout=TIME)

    def historical_comparison(self, name, extra_luts=0):
        out = self.root / name
        shutil.copytree(self.out, out)
        # Restore the pre-companion producer and rebuild the viewer and
        # cross-links. Any forged measurement must still fail fresh mapping.
        child = out / "plan-001"
        data = read_files(child, self.project.binding)
        summary = json.loads(data["report.json"])
        summary["version"] = "0.8.0"
        receipt = json.loads(data["proof.json"])
        receipt.pop("replay_sha256", None)
        data["proof.json"] = canonical(receipt)
        summary["mapping"]["lut4"] += extra_luts
        data["report.json"] = canonical(summary)
        data["report.html"] = offline(self.project.cfg, data)
        for file in ("proof.json", "report.json", "report.html"):
            (child / file).write_bytes(data[file])
        document = canonical(manifest(self.project.binding, data))
        (child / "manifest.json").write_bytes(document)
        index = out / "index"
        files = read_files(index, self.project.binding)
        report = json.loads(files["report.json"])
        report["bundle_manifests"]["plan-001"] = digest(document)
        report["plans"][0]["mapping"] = summary["mapping"]
        report["area_frontier"] = variants.area_frontier(report["plans"])
        files["report.json"] = canonical(report)
        (index / "report.json").write_bytes(files["report.json"])
        (index / "manifest.json").write_bytes(canonical(manifest(self.project.binding, files)))
        return out, report

    def test_earlier_producer_with_identical_mapping(self):
        out, report = self.historical_comparison("previous")
        self.assertEqual(variants.replay(self.project, out, timeout=TIME), report)

    def test_rehashed_area_claim(self):
        out, _ = self.historical_comparison("forged", extra_luts=100)
        with self.assertRaisesRegex(Error, "iCE40 measurements"):
            variants.replay(self.project, out, timeout=TIME)

    def test_partial_and_forged_completeness(self):
        out = self.root / "partial"
        report = variants.build(self.project, out, limit=1, timeout=TIME)
        self.assertEqual(report["coverage"], "partial")
        self.assertEqual(len(report["plans"]), 1)
        self.assertEqual(variants.replay(self.project, out, timeout=TIME), report)
        index = out / "index"
        files = read_files(index, self.project.binding)
        report["coverage"] = "complete"
        files["report.json"] = canonical(report)
        (index / "report.json").write_bytes(files["report.json"])
        (index / "manifest.json").write_bytes(canonical(manifest(self.project.binding, files)))
        with self.assertRaisesRegex(Error, "obligations"):
            variants.replay(self.project, out, timeout=TIME)
