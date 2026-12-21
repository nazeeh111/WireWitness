"""Price change points, delayed replay and hardware for the same real project."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import horizon_graph, horizon_witness, proof
from wirewitness.capture import options
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import Project, read_files, write_files
from wirewitness.horizon import Horizon
from wirewitness.scan import Scan
from wirewitness.spec import load_project
from wirewitness.tracking import Tracker

TIME = 420
ROOT = Path(__file__).resolve().parents[1]
NATIVE = bool(proof.executable())
EDA = all(shutil.which(k) for k in ("iverilog", "vvp", "yosys"))


def span(result):
    return [(b["start"], b["end"], b["cost"]) for b in result.intervals()]


def eval_fixed(problem):
    slots = list(problem.seeds)
    assert 2 not in slots
    for a, b in problem.gates:
        slots.append(int(not (slots[a] and slots[b])))
    return slots[problem.root]


class EarlierViewer(unittest.TestCase):
    def test_only_exact_payload_and_known_code(self):
        from wirewitness import horizon_viewer as viewer
        from wirewitness.common import digest

        head = b'<script id="experiment">'
        tail = b"</script><script>trusted()</script>"
        page = head + b'{"price":2}' + tail
        rebuilt = page.replace(b"trusted()", b"updated()")
        self.assertFalse(viewer.earlier_view(page, rebuilt))
        with patch.object(viewer, "EARLIER_SHELLS", {digest(head + tail)}):
            self.assertTrue(viewer.earlier_view(page, rebuilt))
            self.assertFalse(viewer.earlier_view(page.replace(b"2", b"1"), rebuilt))
            self.assertFalse(viewer.earlier_view(page + b"<script>extra()</script>", rebuilt))
            with self.assertRaises(Error):
                viewer.earlier_view(b"truncated", rebuilt)


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class HorizonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg, src = load_project(EXAMPLES / "dispatch.json")
        cls.project = Project({**cfg, "budget": 2}, src, seconds=TIME)
        cls.h = Horizon(cls.project, implement=4, compact=True, timeout=TIME)
        if NATIVE:
            cls.h.certify(timeout=TIME)

    def test_single_history_pair_prices_four_intervals(self):
        h = self.h
        self.assertEqual(span(h), [(0, 0, 8), (1, 1, 5), (2, 3, 2), (4, None, 0)])
        r = h.report()
        self.assertEqual(r["earliest_in_budget"], 2)
        self.assertEqual(len(r["witnesses"]), 1)
        witness = r["witnesses"][0]
        self.assertEqual((witness["target"], witness["last_delay"]), (0, 3))
        self.assertEqual(witness["first_difference"], [0, 1, 2, 0])
        self.assertTrue(all(b["proof_pairs"] == [0] for b in r["bands"][:3]))
        self.assertEqual(r["bands"][0]["separators"], [[0, 3]])
        self.assertEqual(r["bands"][2]["separators"], [[0, 1, 2, 3]])
        self.assertEqual(r["monitor"]["pins"], [{"net": "status", "oldest": 1, "index": 0}])
        self.assertEqual(r["monitor"]["state_bits"], 5)
        self.assertTrue(r["compact"]["joint_certificate"])
        self.assertEqual(h.waves["pair-1.vcd"].count(b"1xf"), 1)
        self.assertTrue(all(not eval_fixed(p) for p in h.problems if "ambiguity ranks" in p.label))

    def test_unavailable_menu_then_free(self):
        p = self.project
        hidden = Horizon(
            Project({**p.cfg, "candidates": []}, p.sources, design=p.design), implement=3, timeout=TIME
        )
        self.assertEqual(span(hidden), [(0, 3, None), (4, None, 0)])
        self.assertIsNone(hidden.monitor)
        self.assertEqual(hidden.hardware(), {})
        self.assertEqual(hidden.report()["earliest_in_budget"], 4)
        if NATIVE:
            hidden.certify(timeout=TIME)

    def test_input_limits_and_evidence_shape(self):
        with patch("wirewitness.horizon_graph.MAX_ARCS", 0), self.assertRaises(Limit):
            horizon_graph.discover(self.h.plant, Budget())
        for v in (True, "0", 1.5, -1):
            with self.subTest(delay=v), self.assertRaises(Error):
                Horizon(self.project, {**self.h.record, "implement": v}, timeout=TIME)
        for key, value in (
            ("mark", True),
            ("mark", 1),
            ("loop", 0),
            ("loop", 3),
            ("bad", [0]),
            ("clear", None),
        ):
            with self.subTest(field=key), self.assertRaises(Error):
                horizon_witness.validate(self.h.plant, {**self.h.frontier["witnesses"][0], key: value})
        with self.assertRaisesRegex(Error, "expires"):
            horizon_witness.truncate(self.h.plant, self.h.frontier["witnesses"][0], 4)

    def test_native_upper_bound_does_not_trust_the_peeling_order(self):
        from wirewitness.horizon_claims import rank_claim

        h = self.h
        data = h.frontier["bands"][-1]
        fake = [[a, b, 0] for a, b, r in data["ranks"]]
        false = [
            rank_claim(h.plant, [], 4, fake, Budget(TIME)),
            rank_claim(h.plant, [], 0, "direct", Budget(TIME)),
            rank_claim(h.plant, [], 4, data["ranks"][1:], Budget(TIME)),
        ]
        for goal in false:
            self.assertEqual(eval_fixed(goal), 1)
            if NATIVE:
                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([goal], [[0]], timeout=TIME)

    @unittest.skipUnless(NATIVE, "needs Rattle checker")
    def test_native_rejects_wrong_target_and_insufficient_payment(self):
        h = self.h
        row = h.frontier["witnesses"][0]
        pair = horizon_witness.truncate(h.plant, row, 3)
        for prices, mark in (([[0, 1]], 0), ([[0, 2]], 1)):
            bad = horizon_witness.price_claims(h.plant, [{**pair, "mark": mark}], 3, 2, prices)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check(bad, [[0]], timeout=TIME)

    @unittest.skipUnless(NATIVE, "needs Rattle checker")
    def test_saved_frontier_and_generated_window_replay_without_search(self):
        h = self.h
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "four"
            h.save(out)
            with (
                patch("wirewitness.horizon_graph.discover", side_effect=AssertionError),
                patch("wirewitness.solver.Oracle.sat", side_effect=AssertionError),
            ):
                checked = Horizon.replay(self.project, out, eda=False, timeout=TIME)
                self.assertEqual(checked.report(), h.report())
                two = Horizon(self.project, source=out, implement=2, timeout=TIME)
                two.certify(timeout=TIME)
                self.assertEqual(two.costs, h.costs)
                self.assertEqual(two.report()["monitor"]["delay"], 2)
                self.assertEqual(two.trees[: len(two.prefix)], two.prefix)
            original = read_files(out, self.project.binding)
            record = json.loads(original["horizon.json"])
            record["frontier"]["bands"][-1]["start"] = 3
            for i, edit in enumerate(
                (
                    {"horizon.json": canonical(record)},
                    {"monitor.sv": original["monitor.sv"] + b"//wrong\n"},
                )
            ):
                bad = Path(tmp) / str(i)
                write_files(bad, self.project.binding, {**original, **edit})
                with self.assertRaises(Error):
                    Horizon.replay(self.project, bad, eda=False, timeout=TIME)

    def test_no_vacuous_bargain_when_every_path_stops(self):
        cfg = {
            "top": "once_only",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "sources": ["once_only.sv"],
            "event": "a",
            "assume": ["!seen"],
            "candidates": [{"name": "a", "cost": 5, "signals": ["a"]}],
        }
        src = {
            "once_only.sv": "module once_only(input clk,rst,a,output reg seen); always @(posedge clk) seen <= !rst; endmodule"
        }
        once = Horizon(Project(cfg, src, seconds=TIME), implement=1, timeout=TIME)
        self.assertEqual(once.last, 0)
        self.assertEqual(span(once), [(0, 0, 5)])
        self.assertIsNone(once.monitor)
        if NATIVE:
            once.certify(timeout=TIME)

    @unittest.skipUnless(NATIVE, "needs Rattle checker")
    def test_track_to_horizon_to_real_capture_without_z3(self):
        axis = ROOT / "integration/axis_scan"
        cfg, src = load_project(axis / "project.json")
        p = Project({**cfg, "observed": ["m_axis_tready", "m_axis_tvalid"]}, src, seconds=TIME)
        with tempfile.TemporaryDirectory() as tmp:
            track, out = [Path(tmp) / s for s in ("track", "horizon")]
            t = Tracker(p, timeout=TIME)
            t.certify(timeout=TIME)
            t.save(track)
            with patch("wirewitness.solver.Oracle.sat", side_effect=AssertionError):
                h = Horizon(p, track=track, timeout=TIME)
                h.certify(timeout=TIME)
                self.assertEqual(span(h), [(0, None, None)])
                self.assertIsNotNone(h.traces[0]["loop"])
                h.save(out)
                scope = "axis_bench.probe"
                opts = options(p.spec, scope, skip=1, reset=scope + ".rst")
                s = Scan(
                    p,
                    (axis / "refill.vcd").read_bytes(),
                    opts,
                    anchor="reset",
                    target=2,
                    horizon=out,
                    timeout=TIME,
                )
                s.certify(timeout=TIME)
                self.assertEqual(s.plant.record, h.plant.record)
                self.assertEqual(
                    s.trees[: len(h.plant.problems)], list(h.trees[: len(h.plant.problems)])
                )
