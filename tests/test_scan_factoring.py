"""Check a factored transfer against independent products and the original circuit."""

import unittest
from itertools import combinations
from unittest.mock import patch

from wirewitness.scan_transfer import _product_plan, template


def trees(indices):
    """All full binary trees modulo swapping the children at any node."""
    if len(indices) == 1:
        yield indices[0]
        return
    for size in range(1, len(indices)):
        for left in combinations(indices[1:], size):
            right = tuple(i for i in indices if i not in left)
            for a in trees(left):
                for b in trees(right):
                    yield a, b


def products(plan, rows):
    """Count distinct labelled subterms by building them explicitly."""
    nodes = set()

    def visit(t, row):
        if isinstance(t, int):
            return t, row[t]
        pair = visit(t[0], row), visit(t[1], row)
        nodes.add(pair)
        return pair

    for row in rows:
        visit(plan, row)
    return len(nodes)


def rails(problem):
    """One bit position per assignment of 0, 1 or free to every nonconstant seed."""
    n = len(problem.seeds) - 2
    all_bits = (1 << (3**n)) - 1
    wires = [(all_bits, 0), (0, all_bits)]
    for j in range(n):
        run = 3**j
        first = ((1 << run) - 1) * (all_bits // ((1 << (3 * run)) - 1))
        free = first << (2 * run)
        wires.append((first | free, (first << run) | free))
    for i, (a, b) in enumerate(problem.gates, len(wires)):
        assert 0 <= a < i and 0 <= b < i
        x, y = wires[a], wires[b]
        wires.append((x[1] & y[1], x[0] | y[0]))
    return wires[problem.root]


class TransferFactoring(unittest.TestCase):
    def test_minimum_distinct_products_for_common_tree(self):
        # Distinct active states can have the same low bit.
        for data in (
            [(0, 0), (2, 0)],
            [(0, 0), (1, 3), (2, 0), (4, 4), (5, 8), (8, 12)],
            [(q, w) for q in (0, 2, 4, 6) for w in range(4)],
        ):
            rows = [tuple(w >> j & 1 for j in range(4)) + (q,) for q, w in data]
            chosen = _product_plan(data, 4)
            self.assertEqual(
                products(chosen, rows), min(products(t, rows) for t in trees((0, 1, 2, 3, 4)))
            )

    def test_all_ternary_seeds_including_unreachable_outputs(self):
        rows = [(0, 0, 0, 1, 0), (0, 1, 0, 1, 1), (1, 0, 1, 1, 0), (1, 2, 1, 0, 1), (1, 3, 1, 0, 2)]
        for kind in ("pre", "post"):
            for moves in ([], rows[:1], rows, rows[::-1]):
                direct, layout = template(moves, 2, 2, kind)
                compact, other = template(moves, 2, 2, kind, compact=True)
                self.assertEqual((compact.inputs, other), (direct.inputs, layout))
                self.assertLess(len(compact.gates), len(direct.gates))
                self.assertEqual(rails(compact), rails(direct))

    def test_large_menus_skip_the_subset_search_and_still_check_zeros(self):
        with patch("wirewitness.scan_transfer._product_plan", side_effect=AssertionError):
            q, layout = template([(0, 1024, 0, 1, 0)], 2, 11, "post", compact=True)
        # A single matching edge from state 0 to 1 with a clear label.
        for failure, expected in ((0, 0), (1, 1)):
            seed = [0, 1]
            for word, n in zip((2047, 1024, 1, 2, failure), layout, strict=True):
                seed.extend(word >> j & 1 for j in range(n))
            for a, b in q.gates:
                seed.append(1 - (seed[a] & seed[b]))
            self.assertEqual(seed[q.root], expected)
