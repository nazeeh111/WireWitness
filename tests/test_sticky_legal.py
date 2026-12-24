"""Legal lower bounds at a common observed prefix and sticky value."""

import copy
import random
import shutil
import unittest
from itertools import combinations, product
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import access, proof
from wirewitness.common import Budget, Error
from wirewitness.engine import Project
from wirewitness.horizon import Horizon


def brute(plant, delay, fill, limit):
    """Index all legal paths by their actual prefix and continuation readings."""
    rows = {}
    frontier = [(0, (), ())]
    for time in range(1, limit + fill + 1):
        later = []
        for q, words, events in frontier:
            for index in plant.out[q]:
                _, word, event, b, _ = plant.moves[index]
                seen, hits = (*words, word), (*events, event)
                later.append((b, seen, hits))
                for cut in range(max(fill, time - fill), min(limit + 1, time)):
                    sticky = any(hits[fill - delay : cut - delay])
                    group = rows.setdefault((cut, sticky), {})
                    replies = group.setdefault(seen[:cut], {})
                    bit = hits[-1 - delay]
                    assert replies.setdefault(seen[cut:], bit) == bit
        frontier = later
    lower = 1
    for group in rows.values():
        for n in range(len(group), lower, -1):
            if any(
                all(any(u[w] != v[w] for w in u.keys() & v.keys()) for u, v in combinations(c, 2))
                for c in combinations(group.values(), n)
            ):
                lower = n
                break
    return lower


class Observations(unittest.TestCase):
    def test_against_enumerated_executions(self):
        # The observed phase specifies the source. A pair of adjacent
        # readings determines the event, even at the end of a prefix.
        rng = random.Random(6121)
        for _ in range(20):
            moves = [
                [a, a, rng.randrange(2), b, b]
                for a, b in product(range(2), repeat=2)
                if rng.randrange(6)
            ]
            out = [[i for i, row in enumerate(moves) if row[0] == q] for q in range(2)]
            p = SimpleNamespace(states=range(2), initial=(0,), moves=moves, out=out)
            for delay, fill in ((1, 1), (1, 2), (2, 2)):
                with patch.object(access, "MAX_CUT", 4):
                    r = access._refine(p, 1, delay, fill, 16, 1, Budget())
                self.assertEqual(len(r["prefixes"]) if r else 1, brute(p, delay, fill, 4))


RTL = """module sample(input clk, rst, turn, busy, output reg phase);
    always @(posedge clk) phase <= rst ? 1'b0 : phase ^ turn;
endmodule"""


def phase(event):
    p = Project(
        {
            "top": "sample",
            "sources": ["sample.sv"],
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "event": event,
            "observed": ["phase", "busy"] if "busy" in event else ["phase"],
            "candidates": [{"name": "direct", "signals": ["turn"], "cost": 1}],
        },
        {"sample.sv": RTL},
    )
    return Horizon(p, lookback="finite", implement=2, legal_data=True)


def value(problem):
    values = problem.seeds[:]
    assert 2 not in values
    for x, y in problem.gates:
        values.append(int(not (values[x] and values[y])))
    return values[problem.root]


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "needs Yosys and Z3")
class StickyReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.advance = phase("turn")
        cls.stray = phase("turn && !busy")
        # When a busy sample always reports true, any clear history
        # before the pending targets holds phase zero. Reach the other
        # phase after an alarm and allow two paths for one history.
        cls.latched = phase("turn || busy")

    def rejected(self, q):
        self.assertEqual(value(q), 1)
        if proof.executable():
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([q], [[0]])

    def test_bounds_and_reconstruction(self):
        for h, expected, sticky, scope in (
            (self.advance, 4, True, True),
            (self.stray, 6, False, False),
            (self.latched, 6, True, False),
        ):
            p, tail, a = h.plant, h.tail, h.tail.access
            stats = a.stats()
            self.assertEqual(stats["data_states_lower"], expected)
            self.assertEqual(stats["data_states_upper"], expected)
            self.assertIs(stats["all_menu"], scope)
            self.assertIs(stats["sticky"], sticky)
            self.assertEqual(stats["prefix_paths"] > expected, not scope)
            with patch.object(access, "_refine", side_effect=AssertionError):
                copy_a = access.Packing(p, tail, Budget(), a.record)
            self.assertEqual(proof.frame(copy_a.problems), proof.frame(a.problems))
            self.assertEqual(value(a.problems[0]), 0)
            if proof.executable():
                self.assertEqual(proof.check(a.problems), [[0], [0]])
            bus = list(range(len(p.ports))) if a.all_menu else access._pins(p, tail)
            prefixes, pairs = a.record["prefixes"], a.record["pairs"]
            with self.assertRaisesRegex(Error, "sticky"):
                access.Packing(p, tail, Budget(), {**a.record, "sticky": not sticky})
            # Bypass host validation to exercise the actual sticky gate.
            self.rejected(access._packing(p, tail, prefixes, pairs, not sticky, bus, Budget()))

    def test_hidden_realizations_cannot_change_visible_words(self):
        h = self.stray
        p, tail, a = h.plant, h.tail, h.tail.access
        data = copy.deepcopy(a.record)
        bus = access._pins(p, tail)
        prefixes, pairs = data["prefixes"], data["pairs"]
        # Offering 'turn' would distinguish hidden prefixes. This
        # stronger scope must fail even if host scope checks are bypassed.
        self.rejected(access._packing(p, tail, prefixes, pairs, False, range(len(p.ports)), Budget()))
        # Change one visible busy bit on a hold move. The state path
        # and every event, including all compared answers, are unchanged.
        path, j, other = next(
            (path, j, k)
            for group in prefixes
            if len(group) > 1
            for path in group
            for j, i in enumerate(path)
            for k in p.out[p.moves[i][0]]
            if p.moves[i][2:4] == p.moves[k][2:4]
            and any((p.moves[i][1] ^ p.moves[k][1]) >> bit & 1 for bit in bus)
        )
        path[j] = other
        with self.assertRaisesRegex(Error, "observations differ"):
            access.Packing(p, tail, Budget(), data)
        self.rejected(access._packing(p, tail, prefixes, pairs, False, bus, Budget()))

    def test_structure_is_strict(self):
        h = self.stray
        p, tail, a = h.plant, h.tail, h.tail.access
        for sticky in (0, None, [], "true"):
            with self.assertRaises(Error):
                access.Packing(p, tail, Budget(), {**a.record, "sticky": sticky})
        for bad in ([False, [0]], [-1, [0]], [99, [0]], [], 0):
            forged = copy.deepcopy(a.record)
            forged["pairs"][0][0] = bad
            with self.assertRaises(Error):
                access.Packing(p, tail, Budget(), forged)
        unused = copy.deepcopy(a.record)
        unused["prefixes"][0].append(unused["prefixes"][0][0])
        with self.assertRaisesRegex(Error, "Unused"):
            access.Packing(p, tail, Budget(), unused)
