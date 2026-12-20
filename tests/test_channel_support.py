"""Directly enumerate small encoders, then replay the proposed lower bounds."""

import json
import unittest
from copy import deepcopy
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

from wirewitness import channel_graph as cg
from wirewitness import channel_rtl, proof
from wirewitness import channel_support as cs
from wirewitness.common import Budget, Error, Limit, canonical

NATIVE = proof.executable()
ROOT = Path(cg.__file__).resolve().parents[2]


def relation(bits, edges, words=()):
    # Each opposed pair has a private receiver context.
    rows = [[x, len(edges) + i, 0] for i, x in enumerate(words)]
    for y, (a, b) in enumerate(edges):
        rows.extend([[a, y, 0], [b, y, 1]])
    rows.sort()
    return dict(rows=rows, sender=list(range(bits)), **cg.solve(rows, bits, Budget()))


def reference(record):
    """Try every projection and arbitrary labeling, checking answers row by row."""
    rows, bits = record["rows"], len(record["sender"])
    masks = sorted(range(1 << bits), key=int.bit_count)
    for width in range(bits + 1):
        for mask in masks:
            keys = sorted({x & mask for x, _, _ in rows})
            for values in product(range(1 << width), repeat=len(keys)):
                code, table = dict(zip(keys, values)), {}
                if all(table.setdefault((code[x & mask], y), e) == e for x, y, e in rows):
                    return width, mask.bit_count()


def axis():
    return json.loads((ROOT / "docs/evidence/channel/axis/bundle/channel.json").read_text())


class SupportTests(unittest.TestCase):
    def check_optimum(self, record):
        original = canonical(record)
        result = cs.solve(record, Budget())
        self.assertEqual(original, canonical(record))
        pins = result["support"]["pins"]
        self.assertEqual((result["width"], len(pins)), reference(record))
        enc = dict(cs.projected_encoder(result))
        dec = {(c, y): e for c, y, e in result["decoder"]}
        for x, y, e in record["rows"]:
            key = 0
            for i in pins:
                key = 2 * key + ((x >> (len(record["sender"]) - i - 1)) & 1)
            self.assertEqual(dict(result["encoder"])[x], enc[key])
            self.assertEqual(dec[enc[key], y], e)
        return result

    def test_all_graphs_on_five_words(self):
        pairs = list(combinations(range(5), 2))
        problems = []
        for pattern in range(1 << len(pairs)):
            edges = [p for i, p in enumerate(pairs) if pattern >> i & 1]
            r = self.check_optimum(relation(3, edges, range(5)))
            problems.extend(cs.check(r))
        if NATIVE:
            proofs = proof.check(problems, timeout=240)
            self.assertEqual(proof.check(problems, proofs, timeout=240), proofs)

    def test_axis_and_search_free_replay(self):
        stored = axis()
        original = {k: v for k, v in stored.items() if k != "support"}
        self.assertEqual(cs.check(original), cg.check(original["rows"], 3, original))
        r = self.check_optimum(original)
        self.assertEqual(r, stored)
        self.assertEqual((r["width"], len(r["raw"]), r["support"]["pins"]), (1, 2, [0, 1, 2]))
        self.assertEqual(r["support"]["cuts"], [{"groups": [[0], [2, 3], [6]], "fixed": 2}])
        problems = cs.check(r)
        trees = proof.check(problems) if NATIVE else None
        with (
            patch.object(cg, "color", side_effect=AssertionError("color search")),
            patch.object(cg, "clique", side_effect=AssertionError("clique search")),
            patch.object(cs, "_trial", side_effect=AssertionError("projection search")),
            patch.object(cs, "weighted_cover", side_effect=AssertionError("cover search")),
        ):
            replay = cs.check(json.loads(canonical(r)))
            self.assertEqual(replay, problems)
            if NATIVE:
                self.assertEqual(proof.check(replay, trees), trees)

    def test_recolor_and_restrict(self):
        r = relation(3, [(0, 1), (3, 4)], range(5))
        result = self.check_optimum(r)
        self.assertNotEqual(result["encoder"], r["encoder"])
        self.assertEqual(result["support"]["pins"], [2])
        self.assertEqual(cs.projected_encoder(result), [[0, 0], [1, 1]])
        with self.assertRaisesRegex(Error, "unselected"):
            cs.check({**r, "support": result["support"]})
        with self.assertRaisesRegex(Error, "Decoder"):
            cs.check({**result, "decoder": []})
        msb = self.check_optimum(relation(3, [(0, 4)], range(5)))
        self.assertEqual(msb["support"]["pins"], [0])
        self.assertEqual(cs.projected_encoder(msb, packed=False), [[0, 0], [4, 1]])

    def test_correlated_omitted_input_and_odd_cycle(self):
        # Two equivalent wires on the legal rows. Use only the declared one in RTL.
        r = self.check_optimum(relation(3, [(0, 3)]))
        self.assertEqual(r["support"]["pins"], [2])
        table = cs.projected_encoder(r, packed=False)
        rtl = channel_rtl._module("ww_sender", [("x", 3)], "code", 1, table)
        self.assertIn("assign code[0] = x[0];", rtl)
        # The path becomes a five-cycle on identifying its endpoints 0 and 8.
        edges = [(0, 1), (1, 3), (3, 7), (7, 2), (2, 8)]
        path = self.check_optimum(relation(4, edges))
        (cut,) = path["support"]["cuts"]
        self.assertEqual(len(cut["groups"]), 5)
        self.assertEqual(cs._mask(cut["groups"]), 8)
        problems = cs.check(path)
        if NATIVE:
            proof.check(problems)

    def test_union_and_multiple_cuts(self):
        either = self.check_optimum(relation(4, [(0, 1), (0, 2), (5, 10)]))
        self.assertEqual(cs._mask(either["support"]["cuts"][0]["groups"]), 12)
        edges = [(0, 1), (0, 2), (1, 10), (0, 4), (4, 5), (4, 6), (5, 22)]
        both = self.check_optimum(relation(5, edges))
        self.assertEqual(len(both["support"]["cuts"]), 2)
        problems = cs.check(either) + cs.check(both)
        if NATIVE:
            proof.check(problems)
        with patch.object(cs, "MAX_CUTS", 1), self.assertRaises(Limit):
            cs.solve(both, Budget())

    def test_two_bit_obstructions_with_and_without_a_five_clique(self):
        # Splitting 0 into 0 and 8 breaks K5 or the join of an edge and a five-cycle.
        clique = list(combinations(range(5), 2))
        join = [(0, 1), *product(range(2), range(2, 7))]
        join.extend([(2, 3), (3, 4), (4, 5), (5, 6), (2, 6)])
        problems = []
        for graph in (clique, join):
            graph.remove((0, 3))
            result = self.check_optimum(relation(4, [*graph, (8, 3)]))
            (cut,) = result["support"]["cuts"]
            self.assertEqual(len(cut["groups"]), 5 if graph is clique else 7)
            self.assertEqual((result["width"], len(result["raw"])), (2, 3))
            problems.extend(cs.check(result))
        if NATIVE:
            proof.check(problems)

    def test_hidden_zero_and_malformed(self):
        hidden = relation(1, [(0, 0)])
        self.assertEqual(cs.check(hidden), [])
        with self.assertRaisesRegex(Error, "hidden"):
            cs.solve(hidden, Budget())
        free = self.check_optimum(relation(1, [], range(2)))
        self.assertEqual(free["support"], {"pins": [], "cuts": []})
        self.assertEqual(cs.check(free), [])
        r = cs.solve(axis(), Budget())
        for key, value in (
            ("groups", [[0], [2, 3], [3]]),
            ("groups", [[0], [2, 3], [True]]),
            ("groups", [[0, 6], [2, 3]]),
            ("fixed", False),
        ):
            bad = deepcopy(r)
            bad["support"]["cuts"][0][key] = value
            with self.assertRaises(Error):
                cs.check(bad)

    @unittest.skipUnless(NATIVE, "needs Rattle")
    def test_forged_cuts_and_overpriced_support_fail_natively(self):
        r = cs.solve(axis(), Budget())
        for groups in (None, [[0], [2, 3], [4]]):
            bad = deepcopy(r)
            if groups is None:
                bad["support"]["cuts"].clear()
            else:
                # Real edges from 0 and 4 to the group, yet no odd cycle.
                bad["support"]["cuts"][0]["groups"] = groups
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check(cs.check(bad))
        over = cs.solve(relation(3, [(0, 1)]), Budget())
        over["support"]["pins"] = [0, 2]
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check(cs.check(over))
