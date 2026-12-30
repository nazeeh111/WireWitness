"""Check the compressed entry price against separate shortest paths per word."""

import itertools
import random
import subprocess
import unittest
from dataclasses import replace
from unittest.mock import patch

from test_trial import PAIR, closes

from wirewitness import proof, replay
from wirewitness import trial_entry as entry
from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as obligations
from wirewitness.common import Error
from wirewitness.trial_claims import QuestionLimit
from wirewitness.trial_model import Campaign


def plant(arcs):
    return Campaign(
        max(x for _, x, _ in arcs).bit_length(),
        [0],
        [(s, x, 0, t, i) for i, (s, x, t) in enumerate(arcs)],
        "boolean",
    )


def branch(n):
    return plant(
        [(0, j, j + 1) for j in range(n)]
        + [(j + 1, 2 * n, n + 1 + j) for j in range(n)]
        + [(n + 1 + j, n + j, n + 1 + j) for j in range(n)]
    )


def explicit(c, f, limit):
    """One relaxation per target and enumeration of all allowed purchases."""
    fee = {}
    for word in f.free:
        for raw in (False, True):
            d = {c.start // 2: 1}
            if raw:
                for _, w, _, t, _ in c.moves:
                    if w in f.free and w != word:
                        d[t] = 0
            changed = True
            while changed:
                changed = False
                for s, w, _, t, _ in c.moves:
                    if s in d and (raw or w in f.zero) and d[s] + 1 < d.get(t, 999):
                        d[t] = d[s] + 1
                        changed = True
            fee[word, raw] = min(
                (d[s] + 1 for s, w, _, _, _ in c.moves if w == word and s in d), default=999
            )
    return min(
        sum(fee[w, w in buy] for w in f.free)
        for count in range(limit + 1)
        for buy in itertools.combinations(f.free, count)
    )


def controls():
    c = branch(2)
    f = infer.Findings({}, {4: 0}, frozenset(range(4)))
    p = entry.propose(c, f, 2)
    yield "unpaid clock", entry.question(c, f, 2, replace(p, lower=9))
    yield "inflated fee", entry.question(c, f, 2, replace(p, lower=9, fees=p.fees | {3: 3}))

    def rank(s, **change):
        edited = p.ranks | {s: replace(p.ranks[s], **change)}
        return entry.question(c, f, 2, replace(p, ranks=edited))

    yield "reset above one", rank(0, quiet=2)
    yield "shared credit", rank(1, base=1)
    yield "wrong exception", rank(1, key=3)
    yield "unfunded growth", rank(3, peak=3, quiet=3)
    yield "ordinary exceeds peak", rank(2, peak=0, base=1)
    c = plant([(0, 0, 1), (1, 1, 1), (1, 2, 1), (1, 3, 1)])
    f = infer.Findings({0: 0}, {}, frozenset([1, 2, 3]))
    p = entry.propose(c, f, 1)
    yield "overdrawn budget", entry.question(c, f, 2, p)
    yield (
        "forgiven direct token",
        entry.question(c, f, 1, replace(p, surcharge=0, lower=sum(p.fees.values()))),
    )
    high = p.ranks | {1: replace(p.ranks[1], quiet=3)}
    yield "unreachable quiet price", entry.question(c, f, 1, replace(p, ranks=high))
    # Only the destination key's source rank prevents this overclaim.
    # Comparing peak to peak would be unsound when the key changes.
    c = plant([(0, 0, 1), (1, 2, 2), (2, 1, 2)])
    f = infer.Findings({}, {2: 0}, frozenset([0, 1]))
    data = [(1, 0, 1, 1), (0, 0, 2, 2), (0, 1, 2, 3)]
    p = entry.Prices({s: entry.Rank(*r) for s, r in enumerate(data)}, {0: 2, 1: 3}, 0, 5)
    yield "exception switches targets", entry.question(c, f, 2, p)
    # On a distinct incoming word, checking only zero base is insufficient.
    c = plant([(0, 0, 1), (1, 1, 1)])
    f = infer.Findings({}, {}, frozenset([0, 1]))
    p = entry.Prices({0: entry.Rank(1, 0, 1, 1), 1: entry.Rank(0, 1, 1, 1)}, {0: 2, 1: 2}, 0, 4)
    yield "carry over distinct peak", entry.question(c, f, 2, p)
    c = plant([(0, 0, 1), (1, 1, 2), (2, 2, 1), (2, 3, 1)])
    f = infer.Findings({}, {}, frozenset(range(4)))
    p = entry.propose(c, f, 4, strengthen=True)
    yield "unpaid residual", entry.question(c, f, 4, replace(p, carry=None))
    bad = replace(p, lower=p.lower + 1, fees=p.fees | {1: p.fees[1] + 1})
    yield "charged repeated entry twice", entry.question(c, f, 4, bad)


class EntryTests(unittest.TestCase):
    def test_nearest_distinct_arrivals_match_labeled_shortest_paths(self):
        randomizer = random.Random(313)
        for _ in range(42):
            n = randomizer.randint(2, 6)
            edges = [(i, randomizer.randrange(n), i + 1) for i in range(n - 1)]
            edges.extend((randomizer.randrange(n), w, randomizer.randrange(n)) for w in range(n))
            edges.extend(
                (randomizer.randrange(n), randomizer.randrange(n), randomizer.randrange(n))
                for _ in range(n)
            )
            c = plant(edges)
            modes = [randomizer.randrange(3) for w in range(n - 1)] + [2]
            f = infer.Findings(
                {w: 0 for w in range(n) if modes[w] == 0},
                {w: 1 for w in range(n) if modes[w] == 1},
                frozenset(w for w in range(n) if modes[w] == 2),
            )
            reached, base = infer.recovery(c, f, None)
            for cap in range(sum(q.raw for q in base), len(f.free) + 1):
                trial = entry.chain(c, f, None, cap)
                price = entry.propose(c, f, cap)
                self.assertEqual(price.lower, explicit(c, f, cap))
                raised = entry.propose(c, f, cap, strengthen=True)
                self.assertTrue(closes(entry.question(c, f, cap, raised)))
                self.assertLessEqual(price.lower, raised.lower)
                self.assertLessEqual(raised.lower, len(infer.commands(c, trial)))
                self.assertLessEqual(price.lower, len(infer.commands(c, trial)))
                self.assertTrue(closes(entry.question(c, f, cap, price)))
                self.assertTrue(
                    all(closes(q) for q in obligations.tradeoff(c, f, reached, base, trial, cap))
                )

    def test_mixed_price_and_competing_origins(self):
        c = plant([(0, 0, 1), (1, 1, 1), (1, 2, 1), (1, 3, 1)])
        f = infer.Findings({0: 0}, {}, frozenset([1, 2, 3]))
        for cap, expected in enumerate([9, 7, 5, 3]):
            p = entry.propose(c, f, cap)
            self.assertEqual(p.lower, expected)
            self.assertEqual(p.surcharge, 2 if cap < 3 else 0)
            self.assertTrue(closes(entry.question(c, f, cap, p)))
        # The cheapest incoming edge can be a cycle with no first move.
        self.assertEqual(len(infer.commands(c, entry.chain(c, f, None, 3))), 5)
        self.assertEqual(infer.clock_bound(c, f, infer.recovery(c, f, None)[1], 3).lower, 5)

    def test_repeat_is_a_paid_clock_even_with_unlimited_direct_access(self):
        # Word 1 must precede each of 2 and 3. It can count as a new
        # target only once. The best drive is reset, 0, 1, 2, 1, 3.
        c = plant([(0, 0, 1), (1, 1, 2), (2, 2, 1), (2, 3, 1)])
        f = infer.Findings({}, {}, frozenset(range(4)))
        for cap in (3, 4):
            plain = entry.propose(c, f, cap)
            p = entry.propose(c, f, cap, strengthen=True)
            self.assertEqual((plain.lower, p.lower, p.carry), (5, 6, 2))
            self.assertEqual(p.fees[1], 0)
            self.assertTrue(closes(entry.question(c, f, cap, p)))
            self.assertEqual(len(infer.commands(c, entry.chain(c, f, None, cap))), p.lower)
            with self.assertRaisesRegex(Error, "carry state"):
                entry.question(c, f, cap, replace(p, carry=7))

    def test_large_branch_and_optional_proof_limit(self):
        for n in (7, 15, 60):
            c = branch(n)
            f = infer.Findings({}, {2 * n: 0}, frozenset(range(2 * n)))
            _, separate = infer.recovery(c, f, None, separate=True)
            best, evidence = entry.refine(c, f, None, separate, n, 3 * n)
            self.assertEqual(len(infer.commands(c, best)), 4 * n)
            self.assertTrue(closes(evidence[0]))
            self.assertEqual(evidence[1]["lower"], 4 * n)
            self.assertEqual(len(evidence[1]["ranks"]), 2 * n + 1)
        with patch.object(entry, "question", side_effect=QuestionLimit("too many")):
            self.assertEqual(entry.refine(c, f, None, separate, n, 3 * n), (best, None))
        with self.assertRaises(Error):
            entry.propose(c, f, n - 1)

    def test_rejections(self):
        for name, q in controls():
            with self.subTest(name=name):
                self.assertFalse(closes(q))

    @unittest.skipUnless(PAIR, "requires both native Rattle programs")
    def test_native_rejections(self):
        binary = replay.executable(proof.executable())
        for name, q in controls():
            with self.subTest(name=name):
                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([q], [[0]])
                result = subprocess.run(
                    [binary],
                    input=proof.frame([q], [[0]]),
                    timeout=90,
                    check=False,
                    capture_output=True,
                )
                self.assertEqual((result.returncode, result.stdout, result.stderr), (1, b"", b""))
