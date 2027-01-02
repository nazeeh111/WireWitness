"""Exhaustive three-bit partial predicates and a real queue with a cheaper mean."""

import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from functools import cache
from itertools import product
from pathlib import Path
from unittest.mock import patch

from wirewitness import aggregate, proof, replay
from wirewitness.capture import options
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import Project, write_files
from wirewitness.priority import follow
from wirewitness.spec import load_project
from wirewitness.uniform import UniformResolution, verify

PAIR = proof.executable() and replay.executable(proof.executable())
DATA = Path(__file__).resolve().parents[1] / "integration/event_queue"


@cache
def possibilities(rows):
    """Combine every attainable (maximum, total) pair using explicit lists."""
    if len({v for _, v in rows}) <= 1:
        return {(0, 0)}
    out = set()
    for i in range(3):
        low = tuple((k, v) for k, v in rows if k[i] == "0")
        high = tuple((k, v) for k, v in rows if k[i] == "1")
        if high and low:
            for (a, x), (b, y) in product(possibilities(low), possibilities(high)):
                out.add((1 + max(a, b), x + y + len(rows)))
    return out


class Arithmetic(unittest.TestCase):
    def test_every_three_bit_domain_and_assignment(self):
        cols = aggregate.columns(3)
        self.assertEqual(cols, [0xAA, 0xCC, 0xF0])
        self.addCleanup(possibilities.cache_clear)
        count = 0
        for values in product((-1, 0, 1), repeat=8):
            s = sum((v != -1) << i for i, v in enumerate(values))
            if not s:
                continue
            yes = sum((v == 1) << i for i, v in enumerate(values))
            rows = tuple((f"{i:03b}"[::-1], v) for i, v in enumerate(values) if v != -1)
            cap, cost = min(possibilities(rows))
            tree, nodes = aggregate.learn(s, yes, cols, cap, Budget(30))
            lengths = []
            for key, value in rows:
                path, result = follow(tree, key)
                self.assertEqual(result, bool(value))
                lengths.append(len(path))
            self.assertEqual((max(lengths), sum(lengths)), (cap, cost))
            self.assertEqual(aggregate.measure(tree, s, yes, cols), cost)
            aggregate.verify(s, yes, cols, cap, nodes, cost)
            count += 1
        self.assertEqual(count, 6560)

    def test_proof_checks_each_split_and_range(self):
        # XOR of the first two cells. The last is a distractor.
        cols = aggregate.columns(3)
        tree, nodes = aggregate.learn(255, 102, cols, 2, Budget(30))
        self.assertEqual(aggregate.measure(tree, 255, 102, cols), 16)
        aggregate.verify(255, 102, cols, 2, nodes, 16)
        for wrong in (
            nodes[:-1],
            nodes[::-1],
            nodes[1:],
            nodes + nodes,
            [[0, 0, 1, 1], *nodes],
            [*nodes[:-1], [0, 0, 2, 17]],
        ):
            with self.assertRaises(Error):
                aggregate.verify(255, 102, cols, 2, wrong, wrong[-1][3])
        with self.assertRaises(Limit):
            aggregate.columns(13)
        with patch.object(aggregate, "MAX_NODES", 1), self.assertRaises(Limit):
            aggregate.learn(255, 102, cols, 2, Budget(30))


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class RealTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(*load_project(DATA / "project.json"), seconds=300)
        cls.data = (DATA / "dispatch.vcd").read_bytes()
        cls.options = options(cls.project.spec, "bench.scope", skip=1, reset="bench.scope.rst_n")
        cls.extra = [f"{k}=bench.scope.{k}" for k in ("pulse0", "pulse1")]
        cls.case = UniformResolution(cls.project, cls.data, cls.options, cls.extra, timeout=300)

    def test_prices_and_rejected_bounds(self):
        s = self.case
        r = s.report()["uniform"]
        self.assertEqual(
            (r["total"], r["vectors"], r["worst"], r["original_total"]), (440, 134, 5, 515)
        )
        self.assertEqual(r["event_vectors"], 56)
        self.assertEqual(r["path"][0], [9, 1])
        for field, value in [(0, 1), (1, 1), (2, 0), (3, 441), (3, False)]:
            record = deepcopy(s.uniform)
            record["bounds"][-1][field] = value
            with self.assertRaises(Error):
                verify(s.w, 5, s.record["adaptive"]["tree"], record)

    def test_recorded_values_do_not_choose_the_average_policy(self):
        # Same four primary sequences, but the other outcome, drive 0x6d85.
        pins = ("ready", "valid", "tag", "warning", "pulse0", "pulse1")
        lines = [
            "$scope module bench $end",
            "$scope module scope $end",
            *[f"$var wire 1 p{i} {k} $end" for i, k in enumerate(("clk", "rst_n", *pins))],
            "$upscope $end",
            "$upscope $end",
            "$enddefinitions $end",
            "#0",
            "0p0",
            "0p1",
            "#5",
            "1p0",
        ]
        drive = f"{0x6D85:015b}"
        for t, n in enumerate("0444d"):
            values = f"{int(n, 16):04b}" + drive[3 * t : 3 * t + 2]
            lines.extend(
                [
                    f"#{10 + 10 * t}",
                    "0p0",
                    "1p1",
                    *[f"{v}p{j}" for j, v in enumerate(values, 2)],
                    f"#{15 + 10 * t}",
                    "1p0",
                ]
            )
        other = UniformResolution(
            self.project, "\n".join(lines).encode(), self.options, self.extra, timeout=300
        )
        self.assertEqual(other.report()["status"], "clear")
        self.assertEqual(other.uniform, self.case.uniform)

    @unittest.skipUnless(PAIR, "requires both native Rattle programs")
    def test_native_replay_uses_neither_search_nor_discovery(self):
        s = self.case
        s.certify(timeout=300)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "case"
            s.save(out)
            with (
                patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("discovery")),
                patch("wirewitness.aggregate.learn", side_effect=AssertionError("search")),
            ):
                got = UniformResolution.replay(
                    self.project, self.data, self.options, self.extra[::-1], out, 300
                )
            self.assertEqual(got.report(), s.report())
            files = s.files()
            record = json.loads(files["uniform.json"])
            # A digest alone does not justify pricing the wrong population.
            record["classes"]["clear"]["table"] = "0"
            files["uniform.json"] = canonical(record)
            forgery = Path(td) / "forgery"
            write_files(forgery, s.binding, files)
            with self.assertRaises(Error):
                UniformResolution.replay(
                    self.project, self.data, self.options, self.extra, forgery, 300
                )
