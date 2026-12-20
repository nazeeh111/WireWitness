"""Exercise a complete sampled capture, including negative claims after rehashing."""

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import proof
from wirewitness.capture import options
from wirewitness.common import Error, Limit, canonical
from wirewitness.engine import Project, read_files, write_files
from wirewitness.hindsight import Sweep
from wirewitness.scan import Scan, binding, sample_words
from wirewitness.scan_transfer import Transfers
from wirewitness.spec import load_project
from wirewitness.tracking import Tracker

ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "integration/axis_scan"
BUNDLE = ROOT / "docs/evidence/axis_scan/refill"
SCOPE = "axis_bench.probe"
TIME = 300


def machine(rows, bits=1):
    states = 1 + max(max(s, d) for s, _, _, d, _ in rows)
    return Transfers(SimpleNamespace(ports=range(bits), states=range(states), moves=rows))


class ReadingTests(unittest.TestCase):
    def test_a_shared_word_rejects_every_reading_at_that_clock(self):
        tables = machine([(0, 0, 0, 0, 0), (0, 0, 1, 0, 1), (0, 1, 1, 0, 2)])
        scan = Sweep(tables, [(0, 0)] * 2048, 1)
        detail = scan.explain(10)
        self.assertNotEqual(detail["clear"], detail["failure"])
        self.assertEqual(detail["single_reads"], 0)
        self.assertFalse(any(" read " in p.label for p in tables.problems))

    def test_a_difference_in_the_pair_is_insufficient(self):
        # The two selected witnesses read 0 and 1, but a third execution
        # with event=1 and pin=0 defeats both orientations.
        tables = machine([(0, 0, 0, 0, 0), (0, 1, 1, 0, 1), (0, 0, 1, 0, 2)])
        detail = Sweep(tables, [(0, 0)], 1).explain(0)
        self.assertEqual((detail["clear"], detail["failure"]), ([0], [1]))
        self.assertEqual(detail["single_reads"], 0)
        self.assertTrue(any(" decisive " in p.label for p in tables.problems))

    def test_wide_counts_are_exact_even_when_the_list_is_short(self):
        tables = machine([(0, 0, 0, 0, 0), (1, 2**128 - 1, 1, 1, 1)], bits=128)
        result = Sweep(tables, [(0, 0)] * 15, 3).explain(5)
        self.assertEqual(result["single_reads"], 1920)
        self.assertEqual(
            result["nearest"], [{"sample": 5, "pin": i, "failure_if": 1} for i in range(32)]
        )

    def test_transfer_budget_exhaustion_is_unknown(self):
        rows = [(0, 0, 0, 0, 0), (0, 1, 1, 0, 1)]
        for which in ("MAX_WORDS", "MAX_TRANSFERS"):
            with patch(f"wirewitness.scan_transfer.{which}", 1), self.assertRaises(Limit):
                Sweep(machine(rows), [(0, 0)], 1)


@unittest.skipUnless(shutil.which("yosys"), "needs Yosys")
class ScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(*load_project(RTL / "project.json"), seconds=TIME)
        cls.raw = (RTL / "refill.vcd").read_bytes()
        cls.settings = options(cls.project.spec, SCOPE, skip=1, reset=SCOPE + ".rst")
        cls.config = {"anchor": "reset", "target": 2, "timeout": TIME}
        cls.bound = binding(cls.project, cls.raw, cls.settings, "reset", 2)
        cls.files = read_files(BUNDLE, cls.bound)

    @unittest.skipUnless(proof.executable(), "requires the Rattle checker")
    def test_historical_and_factored_frames_replay_and_cannot_be_swapped(self):
        record = json.loads(self.files["scan.json"])
        direct = Scan(self.project, self.raw, self.settings, record=record, **self.config)
        prefix = json.loads(self.files["proof.json"])["trees"][: len(direct.plant.problems)]
        sizes = []
        # Trigger substitution on a small real capture, keeping the legal
        # paths, observer alphabet and native transition evidence unchanged.
        with patch("wirewitness.scan_transfer.MAX_WORDS", direct.tables.words - 1):
            for source in (record, {**record, "products": "shared/1"}):
                s = Scan(self.project, self.raw, self.settings, record=source, **self.config)
                self.assertTrue(s.tables.compressed)
                sizes.append(s.tables.words)
                self.assertEqual(s.timeline(), direct.timeline())
                s.certify(trees=[*prefix, *([0] for _ in s.tables.problems)], timeout=TIME)
                with tempfile.TemporaryDirectory() as td:
                    out = Path(td) / "scan"
                    s.save(out)
                    fresh = Scan.replay(self.project, self.raw, self.settings, out, **self.config)
                    self.assertEqual(fresh.record, source)
                    data = read_files(out, self.bound)
                    data["scan.json"] = canonical(
                        record if "products" in source else {**record, "products": "shared/1"}
                    )
                    bad = Path(td) / "bad"
                    write_files(bad, self.bound, data)
                    with self.assertRaisesRegex(Error, "Proof obligations differ"):
                        Scan.replay(self.project, self.raw, self.settings, bad, **self.config)
        self.assertLess(sizes[1], sizes[0])
        with self.assertRaisesRegex(Error, "transition evidence changed"):
            Scan(self.project, self.raw, self.settings, record=source, **self.config)

    def test_sample_before_the_timestamp_and_missing_bits(self):
        def word(data):
            times, readings, width = sample_words(self.project.window, data, self.settings, "reset")
            self.assertEqual((times[6], width), (22000, 4))
            self.assertEqual(readings[2:4], [(7, 6), (11, 2)])
            return readings[6]

        self.assertEqual(word(self.raw), (15, 7))
        self.assertEqual(word(self.raw.replace(b"#22000\n0#", b"#22000\n0#\n#22000")), (15, 7))
        for val, expected in [(b"0", (15, 5)), (b"1", (15, 7)), (b"x", (13, 5)), (b"z", (13, 5))]:
            self.assertEqual(
                word(self.raw.replace(b"#22000\n0#", b"#21999\n" + val + b"#\n#22000")), expected
            )
        with patch("wirewitness.scan.MAX_SAMPLES", 7), self.assertRaises(Limit):
            word(self.raw)

    def test_reset_anchors_and_reachable_entry(self):
        def sample(cfg, data=self.raw):
            return sample_words(self.project.window, data, cfg, "reset")

        with self.assertRaisesRegex(Error, "measured reset"):
            sample({**self.settings, "reset": None})
        with self.assertRaisesRegex(Error, "first sample"):
            sample({**self.settings, "skip": 2})
        for level in (b"1", b"x"):
            with self.assertRaisesRegex(Error, "active or unknown"):
                sample(self.settings, self.raw.replace(b"#9000", b"#9000\n" + level + b"$"))
        if shutil.which("z3"):
            scan = Scan(self.project, self.raw, {**self.settings, "reset": None}, timeout=TIME)
            self.assertEqual(scan.report()["reset_assumption"], {"signal": "rst", "inactive": 0})
            self.assertEqual(scan.record["initial"], 15)

    def test_changed_binding_or_plausible_wrong_advice_fails_without_discovery(self):
        for raw, cfg, anchor, at in (
            (self.raw + b"\n", self.settings, "reset", 2),
            (self.raw, self.settings, "reachable", 2),
            (self.raw, self.settings, "reset", None),
            (self.raw, {**self.settings, "skip": 0}, "reset", 2),
        ):
            with self.assertRaisesRegex(Error, "changed"):
                read_files(BUNDLE, binding(self.project, raw, cfg, anchor, at))
        record = json.loads(self.files["scan.json"])
        record["detail"]["nearest"][0]["failure_if"] ^= 1
        for edit, why in (
            ({"scan.json": b"null"}, "Expected an object"),
            ({"scan.json": canonical(record)}, "histories"),
            (
                {"proof.json": canonical({**json.loads(self.files["proof.json"]), "questions": []})},
                "differ",
            ),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "rehashed"
                write_files(out, self.bound, {**self.files, **edit})
                with (
                    patch("wirewitness.plant.Plant.enumerate", side_effect=AssertionError),
                    patch("wirewitness.proof.check", side_effect=AssertionError),
                    self.assertRaisesRegex(Error, why),
                ):
                    Scan.replay(self.project, self.raw, self.settings, out, **self.config)

    @unittest.skipUnless(proof.executable(), "needs native Rattle kernel")
    def test_native_rejects_changed_outputs_of_each_transfer(self):
        recorded = json.loads(self.files["scan.json"])
        scan = Scan(self.project, self.raw, self.settings, record=recorded, **self.config)
        selected = {p.label.split()[1]: p for p in scan.tables.problems}
        self.assertEqual(set(selected), {"post", "pre", "overlap", "read", "decisive"})
        self.assertEqual(proof.check(list(selected.values()), timeout=TIME), [[0]] * 5)
        for kind, problem in selected.items():
            bad = copy.deepcopy(problem)
            bad.seeds[-1] ^= 1
            with self.subTest(kind=kind), self.assertRaisesRegex(Error, "did not close"):
                proof.check([bad], [[0]], timeout=TIME)

    @unittest.skipUnless(proof.executable() and shutil.which("z3"), "needs native checker and Z3")
    def test_reuse_then_replay_and_rehash_a_false_timeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            track, out, bad = [Path(tmp) / p for p in ("track", "fresh", "false")]
            plan = Tracker(self.project, timeout=TIME)
            plan.certify(timeout=TIME)
            plan.save(track)
            with patch(
                "wirewitness.solver.Oracle.sat", side_effect=AssertionError("search on replay")
            ):
                result = Scan(self.project, self.raw, self.settings, track=track, **self.config)
                self.assertEqual(result.sweep.focus(), 2)
                self.assertEqual(result.sweep.ends[2], (6, 8))
                with self.assertRaisesRegex(Error, "native verification"):
                    result.save(out)
                result.certify(timeout=TIME)
                result.save(out)
                reread = Scan.replay(self.project, self.raw, self.settings, out, **self.config)
                self.assertEqual(reread.report(), result.report())
                files = read_files(out, self.bound)
                self.assertEqual(files["timeline.csv"], self.files["timeline.csv"])
                false = files["timeline.csv"].replace(
                    b"ambiguous,failure,6,4", b"ambiguous,failure,5,3"
                )
                self.assertNotEqual(false, files["timeline.csv"])
                write_files(bad, self.bound, {**files, "timeline.csv": false})
                with self.assertRaisesRegex(Error, "Regenerated timeline"):
                    Scan.replay(self.project, self.raw, self.settings, bad, **self.config)
