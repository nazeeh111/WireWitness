"""Transfer compression keeps each raw input inside a checked ternary question."""

import copy
import unittest
from itertools import product
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import proof, scan_transfer
from wirewitness.common import Error, Limit
from wirewitness.scan_transfer import Transfers


def tables(rows, size=1):
    return Transfers(SimpleNamespace(ports=range(size), states=range(size), moves=rows))


def compact():
    # All words have a low bit of zero, so both samples admit the same moves.
    t = tables([(0, 0, 0, 0, 0)])
    with patch.object(scan_transfer, "MAX_TRANSFERS", 1):
        t.checked("post", 0, 0, 1)
        t.checked("post", 1, 0, 1)
    return t


def answers(kind, args, moves):
    x, y, z = args
    if kind == "overlap":
        return (int(bool(x & y)), int(bool(x & z)))
    mask = [0, 0]
    for s, w, e, d, _ in moves:
        src, dst = (s, d) if kind == "post" else (d, s)
        if z >> src & 1 and (w ^ y) & x == 0:
            mask[e] |= 1 << dst
    return tuple(mask)


def bits(values, width):
    return [n >> i & 1 for n in values for i in range(width)]


class ScanCubeTests(unittest.TestCase):
    def test_coverage_after_replacing_a_full_budget(self):
        t = compact()
        self.assertEqual(len(t.problems), 1)
        self.assertEqual(t.problems[0].seeds, [0, 1, 2, 0, 1, 1, 0])
        with patch.object(scan_transfer, "MAX_TRANSFERS", 1):
            for _ in range(2):
                with self.assertRaises(Limit):
                    t.checked("post", 1, 1, 1)
        self.assertEqual(t.checked("post", 1, 1, 1), (0, 0))
        self.assertEqual(len(t.problems), 2)

    def test_irreducible_images_still_stop_without_a_verdict(self):
        # Every source admits all one-hot successor words. For a known
        # zero mask m the image is its complement. Different images
        # cannot share a certificate with the output fully pinned.
        n = 14
        t = tables([(q, 1 << d, int(d == 0), d, d) for q, d in product(range(n), repeat=2)], n)
        with self.assertRaisesRegex(Limit, "Too many distinct"):
            for mask in range(scan_transfer.MAX_TRANSFERS + 1):
                a, b = t.checked("post", mask, 0, 1)
                self.assertEqual(a | b, ((1 << n) - 1) ^ mask)
        self.assertTrue(t.compressed)
        self.assertLessEqual(t.words, scan_transfer.MAX_WORDS)
        self.assertLessEqual(len(t.problems), scan_transfer.MAX_TRANSFERS)

    def test_damaged_lookup_cannot_substitute_a_different_input_or_answer(self):
        for seed, bad in ((3, 1), (5, 2), (5, 0)):
            t = compact()
            t.problems[0].seeds[seed] = bad
            t._cache.clear()
            with self.subTest(seed=seed, bad=bad), self.assertRaisesRegex(Error, "does not cover"):
                t.checked("post", 0, 0, 1)
        with self.assertRaisesRegex(Error, "width"):
            compact().checked("post", 2, 0, 1)

    def test_every_completion_and_every_lookup_including_cache_eviction(self):
        rows = [(0, 0, 0, 0, 0), (0, 2, 1, 1, 1), (1, 2, 0, 1, 0), (1, 0, 1, 0, 1)]
        t = tables(rows, 2)
        with patch.object(scan_transfer, "MAX_TRANSFERS", 1):
            t.checked("post", 0, 0, 3)
            t.checked("post", 1, 0, 3)
        self.assertEqual(len(t.problems), 1)
        requests = list(product(("post", "pre", "overlap"), product(range(4), repeat=3)))
        for kind, args in requests:
            self.assertEqual(t.checked(kind, *args), answers(kind, args, rows))
        # Enumerate all raw calls compatible with the seed vector, including
        # deliberately noncanonical values at unmeasured bit positions.
        for kind, args in requests:
            replies = []
            for problem in t.problems:
                if problem.label.split()[1] != kind:
                    continue
                if all(s in (2, v) for s, v in zip(problem.seeds[2:8], bits(args, 2), strict=True)):
                    replies.append(problem.seeds[8:])
            self.assertTrue(replies)
            self.assertTrue(
                all(
                    y == bits(answers(kind, args, rows), 1 if kind == "overlap" else 2)
                    for y in replies
                )
            )
        self.assertLess(len(t.problems), len(requests))
        self.assertEqual(t.words, sum(len(proof.words(q, [0])) for q in t.problems))
        if proof.executable():
            self.assertEqual(proof.check(t.problems, timeout=300), [[0]] * len(t.problems))

    @unittest.skipUnless(proof.executable(), "requires native Rattle")
    def test_native_rejects_a_free_bit_outside_the_cube(self):
        good = compact().problems[0]
        self.assertEqual(proof.check([good], timeout=300), [[0]])
        # Freeing the source mask now permits an empty front, for which
        # the proposed nonempty image is false.
        bad = copy.deepcopy(good)
        bad.seeds[4] = 2
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([bad], [[0]], timeout=300)
