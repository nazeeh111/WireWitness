"""Legal-state certificates are stronger than counting arbitrary probe tapes."""

import copy
import random
import shutil
import unittest
from collections import defaultdict
from itertools import combinations, product
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import access, proof
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.logic import Graph
from wirewitness.residual import Memory
from wirewitness.synthesis import Detector


def fixed(problem):
    values = problem.seeds[:]
    assert 2 not in values
    for x, y in problem.gates:
        values.append(int(not (values[x] and values[y])))
    return values[problem.root]


def plant(moves):
    out = defaultdict(list)
    for i, row in enumerate(moves):
        out[row[0]].append(i)
    return SimpleNamespace(initial=(0,), states=(0, 1), moves=moves, out=out)


def first_split(p, mask, delay, fill, left, right):
    """Try every pair of paths directly, including different hidden inputs."""
    pool = [(left, right)]
    for depth in range(1, fill + 1):
        next_pool = []
        for (a, x), (b, y) in pool:
            for i, j in product(p.out[a], p.out[b]):
                _, u, e, c, _ = p.moves[i]
                _, v, f, d, _ = p.moves[j]
                if (u ^ v) & mask:
                    continue
                xx, yy = (x << 1) + e, (y << 1) + f
                if (xx ^ yy) >> delay:
                    return depth
                next_pool.append(((c, xx), (d, yy)))
        pool = next_pool
    return 0


class PackedPrefixes(unittest.TestCase):
    def test_shortest_split_against_direct_paths(self):
        rng = random.Random(872)
        for _ in range(24):
            p = plant(
                [
                    [a, rng.randrange(4), rng.randrange(2), rng.randrange(2), i]
                    for a in (0, 1)
                    for i in range(rng.randrange(4))
                ]
            )
            mask = rng.randrange(4)
            for d in range(3):
                graph = access._Split(p, mask, d, 3, Budget())
                for a, b in combinations(product(p.states, range(1 << d)), 2):
                    expected = first_split(p, mask, d, 3, a, b)
                    self.assertEqual(graph.length(a, b), expected)
                    if expected:
                        xs, ys = graph.witness(a, b)
                        self.assertEqual(len(xs), expected)
                        (s, u), (t, v) = a, b
                        for i, j in zip(xs, ys, strict=True):
                            self.assertIn(i, p.out[s])
                            self.assertIn(j, p.out[t])
                            _, x, left, s, _ = p.moves[i]
                            _, y, right, t, _ = p.moves[j]
                            self.assertEqual(x & mask, y & mask)
                            u, v = (u << 1) + left, (v << 1) + right
                        self.assertEqual((u ^ v) >> d, 1)

    def test_held_input_cannot_be_separated_by_a_common_next_word(self):
        # Both start states and both values are legal. The current reading
        # already gives the delayed event, unlike a free-input delay register.
        p = plant([[0, 0, 0, 0, 0], [1, 1, 1, 1, 0]])
        p.initial = (0, 1)
        self.assertIsNone(access._discover(p, 1, 1, 1, 2, Budget()))
        with patch.object(access, "MAX_ARCS", 0), self.assertRaises(Limit):
            access._discover(p, 1, 1, 1, 2, Budget())

    def test_legal_merge_removes_a_real_bit(self):
        # Recognize 000. On unrestricted tapes there are three states.
        # If 100 is forbidden, seeing 00 already suffices on a valid sample.
        g = Graph()
        goal = g.all(-g.var(f"d@{j}") for j in range(3))
        pins = [{"index": 0, "net": "d", "oldest": 2}]
        m = Memory(Detector(g, goal, "structural"), pins, 2, Budget())
        self.assertEqual((m.k, m.bits), (3, 2))
        moves = [[i >> 1, i & 1, int(i == 0), i & 3, i & 1] for i in range(8) if i != 4]
        p = plant(moves)
        p.states = range(4)
        masks = access._close(p, [0], m, Budget())
        self.assertEqual(masks, [1, 5, 3, 5])
        table = access._reduce(p, [0], m, masks, (0, 1, 2), 2, Budget())
        self.assertEqual(table, [0, 0, 2])
        claim = access._invariant(p, [0], m, masks, table, [0, 0, 1], 1, Budget())
        self.assertEqual(fixed(claim), 0)
        # Bringing back 100 makes that merge invalid.
        p.moves.append([2, 0, 0, 0, 0])
        self.assertEqual(fixed(access._invariant(p, [0], m, masks, table, [0, 0, 1], 1, Budget())), 1)

    def test_later_cut_and_explicit_limits(self):
        # First sample after reset is forced low. The second is free.
        p = plant([[0, 0, 0, 1, 0], [1, 0, 0, 1, 0], [1, 1, 1, 1, 1]])
        result = access._discover(p, 1, 1, 1, 2, Budget())
        self.assertEqual({tuple(row) for row in result["prefixes"]}, {(0, 1), (0, 2)})
        with patch.object(access, "MAX_PAIRS", 1), self.assertRaises(Limit):
            access._discover(p, 1, 1, 1, 2, Budget())
        with self.assertRaises(Limit):
            access._discover(p, 1, 1, 1, 2, Budget(max_nodes=0))

    def test_distinct_cuts_must_form_one_clique(self):
        # The graph search must not assemble incompatible pair witnesses.
        vertices = range(5)
        pairs = list(combinations(vertices, 2))
        subsets = [v for n in range(2, 6) for v in combinations(vertices, n)]
        for mask in range(1 << len(pairs)):
            edges = {e for i, e in enumerate(pairs) if mask >> i & 1}
            graph = SimpleNamespace(length=lambda a, b, rows=edges: (a, b) in rows)
            expected = max((len(v) for v in subsets if set(combinations(v, 2)) <= edges), default=0)
            got = access._clique(vertices, graph, 5, 1, Budget())
            self.assertEqual(len(got), expected)
            self.assertTrue(set(combinations(sorted(got), 2)) <= edges)


RTL = """module sample(input clk, rst, d, output reg old);
    always @(posedge clk) old <= rst ? 1'b0 : d;
endmodule"""


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class LegalReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        project = Project(
            {
                "top": "sample",
                "sources": ["sample.sv"],
                "clock": "clk",
                "reset": {"signal": "rst", "active": 1},
                "start": "reachable",
                "event": "d",
                "observed": ["d"],
                "candidates": [{"name": "earlier", "signals": ["old"], "cost": 1}],
            },
            {"sample.sv": RTL},
        )
        h = Horizon(project, lookback="finite", implement=1, min_data=True)
        cls.project = project
        cls.p, cls.tail = h.plant, h.tail
        cls.a = access.find(h.plant, h.tail, Budget())

    def test_lower_applies_to_implemented_bus_only(self):
        a = self.a
        # The unbought old pin reports the delayed bit for free in data bits.
        self.assertFalse(a.stats()["all_menu"])
        self.assertEqual(a.stats()["data_states_lower"], 2)
        self.assertEqual(a.stats()["data_states_upper"], 2)
        self.assertEqual([fixed(q) for q in a.problems], [0, 0])
        with (
            patch.object(access, "_discover", side_effect=AssertionError),
            patch.object(access, "_close", side_effect=AssertionError),
            patch.object(access, "_reduce", side_effect=AssertionError),
        ):
            replay = access.Packing(self.p, self.tail, Budget(), a.record)
        self.assertEqual(proof.frame(replay.problems), proof.frame(a.problems))

    def test_replay_resource_limits(self):
        for cap in ("MAX_CODES", "MAX_STEPS", "MAX_GATES", "MAX_SEEDS"):
            with self.subTest(cap=cap), patch.object(access, cap, 0), self.assertRaises(Limit):
                access.Packing(self.p, self.tail, Budget(), self.a.record)

    def test_corrupt_histories_and_wrong_sticky(self):
        p, tail, a = self.p, self.tail, self.a
        i = next(j for j in p.out[p.initial[0]] if p.moves[j][2])
        q = p.moves[i][3]
        hi = next(j for j in p.out[q] if p.moves[j][2])
        lo = next(j for j in p.out[q] if not p.moves[j][2])
        for changes in (
            {"prefixes": [[True], [0]]},
            {"prefixes": [[hi], [i]]},
            {"prefixes": [[i], [i]]},
            {"prefixes": [[i, lo], [i, hi]]},
            {"pairs": []},
            {"pairs": [[[], []]]},
            {"pairs": [[[hi], [lo]]]},
            {"invariant": [True, 3]},
            {"invariant": [1, 1]},
            {"reduce": [0, True]},
            {"reduce": [1, 0]},
            {"reduce": [0, 0]},
            {"reduce": [0]},
            {"unknown": []},
        ):
            with self.subTest(changes=changes), self.assertRaises(Error):
                access.Packing(p, tail, Budget(), {**a.record, **changes})

    def test_native_rejects_forged_control_and_missing_successor(self):
        p, tail, a = self.p, self.tail, self.a
        fake = copy.copy(p)
        fake.moves = copy.deepcopy(p.moves)
        # Change only the driving input. Host path indices, labels and
        # continuity still agree. Actual RTL now disagrees on the next state.
        fake.moves[a.record["prefixes"][0][0]][4] ^= 1
        forged = access.Packing(fake, tail, Budget(), a.record).problems[0]
        # Keep both code numbers in the union, omit one mandatory pair.
        masks = [1] * len(p.states)
        masks[p.initial[0]] = 3
        escaped = access.Packing(p, tail, Budget(), {**a.record, "invariant": masks}).problems[1]
        # Restore all legal successors, but exclude a fresh monitor clear
        # at the noninitial, reachable DUT state.
        other = next(i for i in range(len(p.states)) if i not in p.initial)
        masks[other] = 2
        restart = access.Packing(p, tail, Budget(), {**a.record, "invariant": masks}).problems[1]
        self.assertEqual([fixed(forged), fixed(escaped), fixed(restart)], [1, 1, 1])
        if proof.executable():
            self.assertEqual(proof.check(a.problems), [[0], [0]])
            for q in (forged, escaped, restart):
                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([q], [[0]])

    def test_bad_representative_alarm_and_successor(self):
        h = Horizon(self.project, lookback="finite", implement=2, min_data=True)
        a = access.find(h.plant, h.tail, Budget())
        self.assertEqual(a.stats()["data_states_lower"], 4)
        self.assertEqual(a.live_codes, (0, 1, 2, 3))
        self.assertEqual(a.representatives, a.live_codes)
        self.assertEqual(a.initial, a.encode[h.tail.memory.initial])
        self.assertEqual(a.bits, 2)
        histories = h.tail.memory.record["representatives"]
        # Keep only a lower pair. A cardinality check alone now permits
        # both false merges. One changes only the packed successor and
        # the other changes only the immediate answer.
        smaller = {
            **a.record,
            "prefixes": a.record["prefixes"][:2],
            "pairs": a.record["pairs"][:1],
        }
        for row in ([0, 1], [1, 0]):
            mapping = list(range(4))
            mapping[histories.index(row)] = histories.index([0, 0])
            bad = access.Packing(h.plant, h.tail, Budget(), {**smaller, "reduce": mapping})
            self.assertEqual([fixed(q) for q in bad.problems], [0, 1])
            if proof.executable():
                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([bad.problems[1]], [[0]])
