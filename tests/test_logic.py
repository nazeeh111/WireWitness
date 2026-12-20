"""Small-domain differential tests. No solver or native kernel required."""

import itertools
import random
import unittest

from wirewitness.common import Budget, Error, Limit, parse_json
from wirewitness.cuts import expand, suggest
from wirewitness.expression import parse
from wirewitness.logic import Graph, bit
from wirewitness.obligations import Network
from wirewitness.resolution import parse_menu
from wirewitness.search import weighted_cover
from wirewitness.spec import Spec
from wirewitness.synthesis import Detector


def assignments(n):
    return itertools.product((False, True), repeat=n)


def score(trial, prices):
    return sum(prices[i] for i in trial)


class LogicTests(unittest.TestCase):
    def test_graph_rewrite_identities(self):
        rng = random.Random(15078)
        g = Graph()
        pool = [(1, 0xFFFF)] + [
            (g.var(str(i)), sum(1 << j for j in range(16) if j >> i & 1)) for i in range(4)
        ]

        def take():
            lit, v = rng.choice(pool)
            return (lit, v) if rng.randrange(2) else (-lit, v ^ 0xFFFF)

        for _ in range(1200):
            a, av = take()
            b, bv = take()
            s, sv = take()
            op = rng.randrange(4)
            if op == 0:
                item = g.land(a, b), av & bv
            elif op == 1:
                item = g.lor(a, b), av | bv
            elif op == 2:
                item = g.xor(a, b), av ^ bv
            else:
                item = g.mux(s, a, b), sv & av | (~sv & bv)
            pool.append(item)
        for j in range(16):
            output = g.evaluate({str(i): bool(j >> i & 1) for i in range(4)})
            for lit, value in pool:
                self.assertEqual(bit(output, lit), bool(value >> j & 1))

    def test_weighted_cover_differential(self):
        rng = random.Random(477)
        for _ in range(600):
            n = rng.randrange(10)
            prices = [rng.randrange(1, 21) for i in range(n)]
            edges = [rng.randrange(1 << n) for _ in range(rng.randrange(15))]
            best = min(
                (
                    sum(prices[i] for i in range(n) if plan >> i & 1)
                    for plan in range(1 << n)
                    if all(plan & e for e in edges)
                ),
                default=None,
            )
            result = weighted_cover(edges, prices, Budget())
            if result is None:
                self.assertIsNone(best)
            else:
                self.assertTrue(all(sum(1 << i for i in result) & e for e in edges))
                self.assertEqual(score(result, prices), best)

    def test_threshold_including_large_integer_prices(self):
        for prices in [[], [1], [2, 13, 1, 2], [10**12, 10**9, 3, 5, 5, 11]]:
            costs = {
                word: sum(p for p, b in zip(prices, word) if b) for word in assignments(len(prices))
            }
            for bound in {k + d for k in costs.values() for d in [-1, 0, 1]}:
                g = Graph()
                roots = [g.var(str(i)) for i in range(len(prices))]
                output = g.cheaper(roots, prices, bound)
                for word, cost in costs.items():
                    self.assertEqual(
                        bit(g.evaluate({str(i): v for i, v in enumerate(word)}), output), cost < bound
                    )

    def test_cut_translation_cannot_drop_external_inputs_or_use_future_wires(self):
        g = Network({"q": 2, "r": 2, "unused": 2})
        root = g.xor(g.inv(g.inv(2)), 2)
        problem = g.problem("alias", root)
        advice = suggest(problem)
        self.assertTrue(advice)
        self.assertGreater(len(expand(problem, advice, Network)), 1)
        for rewrite in (
            [[5, 0, []]],
            [[5, 5, [2]]],
            [[5, 3, [2, 5]]],
            [[6, 2, [3, 2]]],
            [[5, 3, [True]]],
        ):
            with self.assertRaises(Error):
                expand(problem, rewrite, Network)

    def test_detector_must_be_closed_over_available_samples(self):
        for nodes, root in [
            (["hidden@0"], 2),
            (["f@0", [2, 3]], 3),
            (["f@0"], 1),
            (["f@0", "f@0"], 3),
            ([], True),
            ([[1, 0]], 2),
            ([[1, False]], 2),
        ]:
            with self.assertRaises(Error):
                Detector.restore({"method": "structural", "nodes": nodes, "root": root}, {"f@0"})

    def test_generated_scope_syntax(self):
        bit = "tile[12].channel[0].data[3]"
        base = {"top": "unit", "clock": "clk", "event": bit, "sources": ["unit.sv"]}
        self.assertEqual(list(parse(f"rose({bit})").names()), [bit])
        self.assertEqual(Spec.parse({**base, "observed": [bit]}).observed, (bit,))
        self.assertEqual(parse_menu([f"{bit}@2=7"]), [(bit, 2, 7)])
        for name in ("g[i].x", "g[-1].x", "g[1:0].x", "g[0]..x", "g[0].x[1][2]", "g[1].x;"):
            with self.subTest(name=name):
                with self.assertRaises(Error):
                    parse(name)
                with self.assertRaises(Error):
                    Spec.parse({**base, "observed": [name]})

    def test_strict_inputs_and_limits(self):
        base = {"top": "unit", "clock": "clk", "event": "e", "sources": ["sub/rtl.sv"]}
        for fields in [
            {"top": "dut; shell x"},
            {"history": True},
            {"delay": -1},
            {"start": "reset"},
            {"sources": ["../rtl.sv"]},
            {"sources": ["/design.sv"]},
            {"sources": ["a.sv", "a.sv"]},
            {"candidates": [{"name": "f", "signals": ["f"], "cost": 0}]},
            {"observed": ["a", "a"]},
            {"reset": {"signal": "clk", "active": 1}},
            {"prefer": {"x": "10x"}},
            {"foo": "ignored?"},
            {"parameters": {"F": -3}},
        ]:
            with self.subTest(fields=fields), self.assertRaises(Error):
                Spec.parse({**base, **fields})
        for expr in (
            "$fatal",
            "0; end",
            "past(x,0)",
            "8",
            "2'b111",
            "2'b2",
            "1+",
            "!",
            "foo()",
            "a == b == ",
        ):
            with self.subTest(expr=expr), self.assertRaises(Error):
                parse(expr)
        for payload in ('{"a":1,"a":2}', "[NaN]", '{"x":-Infinity}', "{}{}"):
            with self.assertRaises(Error):
                parse_json(payload)
        with self.assertRaises(Limit):
            Budget(max_calls=0).call()
        with self.assertRaises(Limit):
            Budget(seconds=-1).remaining()
        with self.assertRaises(Limit):
            Graph(2).var("x")


if __name__ == "__main__":
    unittest.main()
