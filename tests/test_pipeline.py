"""Independent checks of delayed event prices, measurements and replay."""

import shutil
import tempfile
import unittest
from copy import deepcopy
from functools import cache
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.allocation import Allocation
from wirewitness.allocation_cli import decision
from wirewitness.common import Error, Limit, canonical
from wirewitness.engine import Project, manifest
from wirewitness.pipeline import Pipeline, frontier
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "src/wirewitness/examples/denied.json"
CAN_RUN = shutil.which("yosys") and shutil.which("z3")


@cache
def lower(delay, ages):
    """Distinguish pending words at the cut by feeding identical future inputs.

    The reference constructs complete concrete readings, including ages
    beyond the deadline. It does not use the compiler's age thresholds.
    """
    h = 2
    start = h + delay
    pad = max(ages, default=0)

    def read(word, t):
        return tuple(word[pad + t - a] for a in ages)

    a = (0,) * (pad + start + 1)
    b = (*a[: pad + h], 1, *a[pad + h + 1 :])
    if all(read(a, t) == read(b, t) for t in range(start + 1)):
        return None
    rows = [(0,) * (pad + h) + p + (0,) * delay for p in product(range(2), repeat=delay)]
    # At each step an opposed report on identical observations forbids
    # sharing a data code before the first valid output.
    graph = [0] * len(rows)
    for i, j in combinations(range(len(rows)), 2):
        for t in range(start, start + delay):
            if read(rows[i], t) != read(rows[j], t):
                break
            if rows[i][pad + t - delay] != rows[j][pad + t - delay]:
                graph[i] |= 1 << j
                graph[j] |= 1 << i
                break

    @cache
    def clique(mask):
        if not mask:
            return 0
        k = mask.bit_length() - 1
        omit = mask ^ (1 << k)
        return max(clique(omit), 1 + clique(omit & graph[k]))

    return clique((1 << len(rows)) - 1)


class PipelineBounds(unittest.TestCase):
    def test_observation_words_against_price_bands(self):
        ages = tuple(range(6))
        groups = [(1, 2), (0, 1), (3,), (1, 3, 4), (5,)]
        costs = [7, 4, 11, 13, 1]
        for free in ((), (0,), (2,), (0, 1, 5)):
            for delay in range(5):
                rows = frontier(delay, ages, free, groups, costs)
                choices = []
                for buy in product(range(2), repeat=len(groups)):
                    pins = set(free).union(*(g for g, b in zip(groups, buy) if b))
                    floor = lower(delay, tuple(sorted(pins)))
                    price = sum(p * b for p, b in zip(costs, buy))
                    if floor is not None:
                        choices.append((floor, price))
                for capacity in range(1, 19):
                    expect = min((p for n, p in choices if n <= capacity), default=None)
                    actual = min((p for b, p, _, _ in rows if 1 << b <= capacity), default=None)
                    self.assertEqual(actual, expect, (free, delay, capacity))


@unittest.skipUnless(CAN_RUN, "needs Yosys and Z3")
class PipelineProjects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(*load_project(PROJECT))
        cls.a = Pipeline(cls.project, delay=5, history=2)

    def test_grouped_equations_and_nonpower_capacities(self):
        a = self.a
        self.assertEqual(a.plant.reset, (1, 0, 1))
        self.assertEqual(a.plant.ages, (0, 1, 2, 3))
        self.assertEqual(
            [(q.bits, q.cost, q.offers) for q in a.points], [(2, 11, (1,)), (3, 7, (0,)), (5, 0, ())]
        )
        self.assertEqual([a.high(i) for i in range(len(a.points))], [7, 31, None])
        for states, price in ((3, None), (4, 11), (7, 11), (8, 7), (31, 7), (32, 0)):
            offer = decision(a.report(), states=states)
            self.assertEqual(offer.get("required_price"), price)
        self.assertEqual(decision(a.report(), states=7, budget=10)["status"], "over_budget")
        for p in a.points:
            self.assertEqual(p.bits + p.tail.age, 5)
            self.assertEqual(len(p.tail.pins), 1)

    def test_ages_after_deadline_and_empty_menu(self):
        for observed in ([], ["stages[2]"]):
            cfg = {**self.project.cfg, "observed": observed, "candidates": []}
            p = Project(cfg, self.project.sources, design=self.project.design)
            a = Pipeline(p, delay=2, history=5)
            self.assertEqual(a.report()["status"], "hidden")
            self.assertFalse(a.points)
        b = Pipeline(self.project, delay=0)
        self.assertEqual([(x.bits, x.cost) for x in b.points], [(0, 0)])
        self.assertEqual(b.points[0].tail.stats()["state_bits"], 1)

    def test_512_bits_do_not_get_rounded(self):
        p = Pipeline(self.project, delay=512, history=512)
        r = p.report()
        self.assertEqual(decision(r, states=(1 << 509) - 1)["status"], "infeasible")
        self.assertEqual(decision(r, states=1 << 509)["name"], "b509")
        self.assertEqual(decision(r, states=(1 << 512) - 1)["name"], "b510")
        self.assertEqual(decision(r, states=1 << 512)["name"], "b512")
        with self.assertRaises(Error):
            Pipeline(self.project, delay=513)

    def test_refuse_stalls_and_unavailable_drives(self):
        cfg, files = load_project(PROJECT)
        text = files["denied.sv"]
        for src in (
            text.replace("else stages", "else if (accept) stages"),
            text.replace("else stages", "else if (accept) stages <= 0; else stages"),
        ):
            with self.assertRaises(Limit):
                Pipeline(Project(cfg, {"denied.sv": src}), delay=127)
        for pred in ("accept", "stages[0]"):
            with self.assertRaises(Limit):
                Pipeline(
                    Project({**cfg, "assume": [pred]}, files, design=self.project.design), delay=3
                )

    def test_synchronous_copy_of_an_asynchronously_cleared_stage(self):
        # The synchronous stage samples the already asserted asynchronous
        # Q, not the arbitrary old contents of another synchronous stage.
        batches = []
        for active, value in ((1, 0), (0, 1)):
            cfg = {
                "top": "mixed",
                "sources": ["mixed.sv"],
                "clock": "clk",
                "reset": {"signal": "reset", "active": active},
                "start": "reachable",
                "event": "launch",
                "observed": ["q", "copy"],
            }
            edge = "posedge" if active else "negedge"
            rst = "reset" if active else "!reset"
            text = f"""module mixed(input clk, reset, launch, output reg q, copy);
                always @(posedge clk or {edge} reset)
                    if ({rst}) q <= 1'b{value}; else q <= launch;
                always @(posedge clk) copy <= q;
            endmodule"""
            p = Project(cfg, {"mixed.sv": text})
            for e in (0, 1):
                curve = Pipeline(p, delay=3, erasures=e)
                self.assertEqual(curve.plant.reset, (value, value))
                self.assertEqual(curve.points[0].bits, 1 + e)
                batches.extend(curve.problems)
            both_sync = text.replace(f" or {edge} reset", "")
            with self.assertRaisesRegex(Limit, "no fixed sampled reset"):
                Pipeline(Project(cfg, {"mixed.sv": both_sync}), delay=3)
        if proof.executable():
            proof.check(batches, timeout=420)

    def test_record_cannot_change_ages_prices_or_reset(self):
        for key in ("registers", "inputs", "reset", "gates", "next", "ports", "ages", "equations"):
            obj = deepcopy(self.a.record)
            obj["line"][key].pop()
            with self.assertRaisesRegex(Error, "wiring changed"):
                Pipeline(self.project, obj)
        for key in ("bits", "pin", "selected", "charges"):
            obj = deepcopy(self.a.record)
            obj["plans"][0][key] = False
            with self.assertRaisesRegex(Error, "allocation evidence"):
                Pipeline(self.project, obj)
        with patch("wirewitness.pipeline_graph.Oracle", side_effect=AssertionError):
            b = Pipeline(self.project, deepcopy(self.a.record))
            self.assertEqual(b.report(), self.a.report())
        b.plant.model["reset"][0] = 0
        with self.assertRaisesRegex(Error, "proof subject"):
            b.report()

    @unittest.skipUnless(proof.executable(), "needs Rattle")
    def test_native_rejection_and_replay_without_search(self):
        a = Pipeline(self.project, self.a.record)
        a.certify(timeout=420)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "verified"
            a.save(path)
            with patch("wirewitness.pipeline_graph.Oracle", side_effect=AssertionError):
                again = Allocation.replay(self.project, path, eda=False, timeout=420)
                self.assertEqual(again.report(), a.report())
            data = {p.name: p.read_bytes() for p in path.iterdir() if p.name != "manifest.json"}
            data["b2-monitor.sv"] = data["b5-monitor.sv"]
            (path / "b2-monitor.sv").write_bytes(data["b2-monitor.sv"])
            (path / "manifest.json").write_bytes(canonical(manifest(self.project.binding, data)))
            with self.assertRaises(Error):
                Allocation.replay(self.project, path, eda=False, timeout=420)
        altered = deepcopy(a.record)
        drives = altered["line"]["drive"]
        drives[1] = drives[0]
        with self.assertRaisesRegex(Error, "did not close"):
            Pipeline(self.project, altered).certify(timeout=420)


if __name__ == "__main__":
    unittest.main()
