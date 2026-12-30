"""Check partial Boolean inference independently of graph search and native replay."""

import itertools
import subprocess
import unittest
from dataclasses import replace

from test_trial import PAIR, closes

from wirewitness import proof, replay, trial_cutoff
from wirewitness import trial_inference as inf
from wirewitness import trial_inference_claims as cert
from wirewitness.common import Error
from wirewitness.trial_diagnose import readback
from wirewitness.trial_model import Campaign


def _row(w):
    return {"raw": True, "read": True, "word": w, "drive": w}


def _pair():
    c = Campaign(1, [0], [(0, 0, 0, 1, 0), (1, 1, 1, 1, 1)], "boolean")
    steps = [None, _row(0), _row(1)]
    rows = inf.samples(steps, [[(3, "sticky", 1)]])
    return c, steps, rows, inf.classify(set(c.table), rows)


def _fork():
    # The high branch selector forces a fresh reset per absorbing branch.
    arcs = [(0, 0, 1, 1, 0), (0, 0, 1, 2, 1), (1, 1, 0, 1, 0), (2, 2, 0, 2, 0)]
    return Campaign(2, [0], arcs, "boolean"), inf.Findings({}, {0: 0}, frozenset([1, 2]))


def _mutations():
    c, steps, rows, f = _pair()
    reach, plan = inf.recovery(c, f, None)
    yield "invented zero", cert.consequences(c, steps, rows, inf.Findings({0: 0}, {}, frozenset({1})))
    yield "invented one", cert.consequences(c, steps, rows, inf.Findings({}, {1: 0}, frozenset({0})))
    yield "wrong conflict", cert.consequences(c, steps, rows, inf.Findings({}, {}, frozenset(), 0))
    off = inf.samples(steps, [[(2, "alarm", 0)]])
    yield "false witness", cert.alternatives(c, steps, off, f)
    yield "missed state", cert.isolates(c, f, frozenset(), plan)
    yield "unnecessary raw", cert.isolates(c, f, reach, [replace(plan[0], raw=True), plan[1]])
    yield "masked sticky", cert.isolates(c, f, reach, [plan[0], replace(plan[1], raw=False)])
    g = inf.classify(set(c.table), off)
    _, tests = inf.recovery(c, g, None)
    yield "open cut", cert.isolates(c, g, reach, tests)
    bound = inf.clock_bound(c, g, tests)
    yield "inflated clock", cert.setup_clocks(c, g, tests, replace(bound, lower=bound.lower + 1))
    yield "padded prefix", cert.setup_clocks(c, g, tests, replace(bound, before={1: 2}, lower=4))
    yield "wrong reset rank", cert.setup_clocks(c, g, tests, replace(bound, levels={0: 1, 1: 1}))
    yield "absent successor", cert.setup_clocks(c, g, tests, replace(bound, levels={0: 0}))
    c, g = _fork()
    cut = trial_cutoff.propose(c, g, 2, 6)

    def change(node, depth):
        return trial_cutoff.question(c, g, 2, 6, dict(cut) | {node: depth})

    yield "padded reset", change((0, True, 0, 0), 2)
    yield "missing branch", change((2, False, 0, 0), 3)
    yield "omitted direct", change((1, False, 1, 1), 4)
    yield "restart ignored", change((0, True, 2, 1), 5)
    yield "early goal", change((1, False, 3, 2), 5)
    yield "seven clocks", trial_cutoff.question(c, g, 2, 7, cut)
    cheaper = inf.Findings({0: 0}, {}, g.free)
    yield "quiet credit lost", trial_cutoff.question(c, cheaper, 2, 6, cut)


class InferenceTests(unittest.TestCase):
    def test_exhaustive_records_with_repetition_clear_and_unknowns(self):
        # Generate observations directly by stepping eight literal tables.
        # Independent of the production support construction.
        words = [None, 1, 1, 0, None, 2]
        sites = [
            (i, pin) for i, w in enumerate(words, 1) if w is not None for pin in ("alarm", "sticky")
        ]
        steps = [None if w is None else _row(w) for w in words]
        histories = []
        for t in range(8):
            trace = []
            for word in words:
                if word is None:
                    sticky = 0
                else:
                    bit = t >> word & 1
                    sticky |= bit
                    trace.extend((bit, sticky))
            histories.append(trace)
        consistent = 0
        for values in itertools.product((0, 1, None), repeat=8):
            known = [(j, x) for j, x in enumerate(values) if x is not None]
            tables = [t for t, h in enumerate(histories) if all(h[j] == x for j, x in known)]
            rows = inf.samples(steps, [[(*sites[j], x) for j, x in known]])
            f = inf.classify({0, 1, 2}, rows)
            total, low = inf.count(rows, f)
            self.assertEqual(total, len(tables))
            self.assertEqual(f.conflict is None, bool(tables))
            if not tables:
                reasons = f.reasons(rows)["conflict"]
                negative = [rows[k - 1] for k in reasons["negative"]]
                self.assertTrue(all(r.value == 0 for r in negative))
                high = rows[reasons["positive"] - 1]
                self.assertTrue(
                    high.value and high.support <= set().union(*(r.support for r in negative))
                )
                continue
            consistent += 1
            maximum = sum(1 << w for w in f.maximum)
            self.assertIn(maximum, tables)
            for w in range(3):
                zeros = sum(1 for t in tables if not (t >> w & 1))
                self.assertEqual(w in f.zero, zeros == total)
                self.assertEqual(w in f.one, zeros == 0)
                self.assertEqual(w in f.free, 0 < zeros < total)
                if w in f.free:
                    self.assertEqual(low[w], zeros)
                    self.assertIn(maximum ^ (1 << w), tables)
        self.assertEqual(consistent, 1421)

    def test_disjoint_counts_and_connected_limit(self):
        def positive(a, b):
            return inf.Sample(1, 2, "sticky", 1, frozenset([a, b]))

        rows = [positive(2 * j, 2 * j + 1) for j in range(64)]
        f = inf.classify(set(range(256)), rows)
        total, low = inf.count(rows * 2, f)
        self.assertEqual(total, 3**64 * 2**128)
        self.assertEqual(low[0], total // 3)
        self.assertEqual(low[255], total // 2)
        connected = [positive(0, j) for j in range(1, 14)]
        f = inf.classify(set(range(14)), connected)
        self.assertEqual(inf.count(connected, f), (None, None))
        self.assertEqual(len(f.free), 14)
        # Eliminating one high bit satisfies all thirteen clauses.
        connected.append(positive(0, 0))
        f = inf.classify(set(range(14)), connected)
        self.assertEqual(inf.count(connected, f)[0], 2**13)

    def test_reading_choice_depends_on_forced_zeros(self):
        c, steps, rows, f = _pair()
        total, low = inf.count(rows, f)
        self.assertEqual((total, low), (3, {0: 1, 1: 1}))
        reach, plan = inf.recovery(c, f, low)
        self.assertEqual(reach, {0})
        self.assertEqual([(q.word, q.signal) for q in plan], [(0, "sticky"), (1, "alarm")])
        for q in cert.claims(c, steps, rows, f, reach, plan):
            self.assertTrue(closes(q))
        for bit in (0, 1):
            seen = inf.samples(steps, [[(2, "alarm", bit)]])
            f = inf.classify(set(c.table), seen)
            reach, plan = inf.recovery(c, f, None)
            self.assertEqual(len(plan), 1)
            self.assertEqual(plan[0].raw, bool(bit))
            self.assertTrue(closes(cert.isolates(c, f, reach, plan)))
        with self.assertRaisesRegex(Error, "Boolean"):
            inf.recovery(Campaign(1, [0], c.moves, "cube"), f, None)
        with self.assertRaisesRegex(Error, "support"):
            cert.consequences(c, steps, [replace(rows[0], support=frozenset([1]))], f)

    def test_bad_bounds_and_classifications(self):
        for name, q in _mutations():
            with self.subTest(name=name):
                self.assertFalse(closes(q))

    def test_setup_bounds_and_shared_drive(self):
        c, steps, _, _ = _pair()
        for past, expected in [
            ([], (3, 3, 2, 1)),
            ([(2, "sticky", 0)], (3, 3, 1, 0)),
            ([(2, "sticky", 1)], (3, 3, 1, 1)),
        ]:
            rows = inf.samples(steps, [past])
            f = inf.classify(set(c.table), rows)
            reachable, plan = inf.recovery(c, f, None)
            cost = inf.clock_bound(c, f, plan)
            self.assertEqual(
                (len(inf.commands(c, plan)), cost.lower, len(plan), sum(q.raw for q in plan)), expected
            )
            self.assertTrue(all(closes(q) for q in cert.claims(c, steps, rows, f, reachable, plan)))
        # Two disjoint branches lead to blocked words. A restart is
        # essential, so the initial-prefix bound of four need not be tight.
        c, f = _fork()
        _, plan = inf.recovery(c, f, None)
        self.assertEqual((inf.clock_bound(c, f, plan).lower, len(inf.commands(c, plan))), (4, 6))
        self.assertEqual(sum(q.reset for q in plan), 2)
        claim, doc = trial_cutoff.refine(c, f, 2, 6)
        self.assertEqual(len(doc["ranks"]), 9)
        self.assertTrue(closes(claim))
        self.assertIsNone(trial_cutoff.refine(c, f, 2, 7))
        for missing in trial_cutoff.propose(c, f, 2, 6):
            cut = trial_cutoff.propose(c, f, 2, 6)
            del cut[missing]
            self.assertFalse(closes(trial_cutoff.question(c, f, 2, 6, cut)))
        # Same first word, different successors. Preserve the prefix
        # that also leads to the following direct sample.
        c = Campaign(
            2, [0], [(0, 0, 0, 1, 0), (0, 0, 0, 2, 1), (1, 0, 0, 1, 2), (2, 1, 1, 2, 0)], "boolean"
        )
        f = inf.classify(set(c.table), [])
        _, old = inf.recovery(c, f, None, separate=True)
        reach, plan = inf.recovery(c, f, None)
        self.assertEqual((len(inf.commands(c, old)), len(inf.commands(c, plan))), (5, 3))
        self.assertEqual(plan[0].path, (1,))
        self.assertFalse(plan[1].reset)
        self.assertTrue(closes(cert.isolates(c, f, reach, plan)))
        with self.assertRaisesRegex(Error, "path"):
            cert.isolates(c, f, reach, [old[0], plan[1]])

    def test_extra_direct_read_and_first_split(self):
        # The perfectly balanced first split asks for word 2. At the
        # minimum direct budget that order costs seven clocks, not five.
        moves = [(0, 0, 0), (0, 1, 1), (1, 2, 0), (1, 0, 0)]
        c = Campaign(2, [0], [(s, w, 0, t, i) for i, (s, w, t) in enumerate(moves)], "boolean")
        steps = c.play([[-1, 0], [0, 0], [1, 0], [-1, 0], [1, 0], [2, 0]])
        rows = inf.samples(steps, [[(3, "sticky", 1)]])
        f = inf.classify(set(c.table), rows)
        total, low = inf.count(rows, f)
        self.assertEqual((total, low), (6, {0: 2, 1: 2, 2: 3}))
        reach, base = inf.recovery(c, f, low)
        for cap, clocks in [(1, 5), (2, 4), (3, 4)]:
            proposal = inf.with_access(c, f, base, cap)
            self.assertEqual(len(inf.commands(c, proposal)), clocks)
            self.assertLessEqual(sum(q.raw for q in proposal), cap)
            self.assertEqual(inf.clock_bound(c, f, base, cap).lower, clocks)
            for q in cert.tradeoff(c, f, reach, base, proposal, cap):
                self.assertTrue(closes(q))

    def test_nonuniform_prefix_prices_and_all_direct_case(self):
        # A short target at reset and two reachable only after a low 0.
        c = Campaign(
            2, [0], [(0, 1, 0, 0, 1), (0, 0, 0, 1, 0), (1, 2, 1, 1, 2), (1, 3, 0, 0, 3)], "boolean"
        )
        f = inf.Findings({0: 0}, {}, frozenset([1, 2, 3]))
        reach, base = inf.recovery(c, f, None)
        for cap, price in enumerate([8, 6, 4, 4]):
            bound = inf.clock_bound(c, f, base, cap)
            self.assertEqual(bound.lower, price)
            self.assertTrue(closes(cert.setup_clocks(c, f, base, bound, cap)))
            fake = replace(bound, lower=price + 1)
            self.assertFalse(closes(cert.setup_clocks(c, f, base, fake, cap)))
            plan = inf.with_access(c, f, base, cap)
            self.assertGreaterEqual(len(inf.commands(c, plan)), price)
            self.assertTrue(all(closes(q) for q in cert.tradeoff(c, f, reach, base, plan, cap)))
        forged = replace(inf.clock_bound(c, f, base, 1), before={1: 1, 2: 1, 3: 1}, lower=7)
        self.assertFalse(closes(cert.setup_clocks(c, f, base, forged, 1)))

    def test_price_before_irreversible_exit(self):
        # The only way to cover 3 before leaving its loop is to defer 2.
        arcs = [(0, 0, 2), (1, 1, 1), (2, 2, 1), (2, 3, 2)]
        c = Campaign(2, [0], [(s, w, 0, t, i) for i, (s, w, t) in enumerate(arcs)], "boolean")
        # Abstract prior pool constraints on two legal prefixes, as in clocks.py.
        steps = [None, _row(0), _row(2), None, _row(0), _row(3)]
        rows = inf.samples(steps, [[(3, "sticky", 1), (6, "sticky", 1)]])
        f = inf.classify(set(c.table), rows)
        total, low = inf.count(rows, f)
        self.assertEqual(total, 10)
        reach, base = inf.recovery(c, f, low)
        _, ordered = inf.recovery(c, f, low, work=0)
        old = inf.with_access(c, f, ordered, 3, work=0)
        self.assertEqual(len(inf.commands(c, old)), 10)
        self.assertEqual(sum(q.raw for q in base), 3)
        self.assertEqual(inf.recovery(c, f, low, work=1)[1], old)
        plan = inf.with_access(c, f, base, 3)
        self.assertEqual([q.word for q in plan], [0, 3, 2, 1])
        self.assertEqual([q.raw for q in plan], [False, True, True, True])
        self.assertEqual(len(inf.commands(c, plan)), 5)
        for q in cert.tradeoff(c, f, reach, base, plan, 3):
            self.assertTrue(closes(q))

    def test_readback_binding(self):
        c, _, _, f = _pair()
        steps = inf.commands(c, inf.recovery(c, f, None)[1])
        text = b"WW_BEGIN run\nWW_READ 2 sticky 0 1\nWW_READ 3 alarm 1 0\nWW_END run\n"
        self.assertEqual(readback(text, "run", 1, steps), [(2, "sticky", 1), (3, "alarm", 0)])
        for bad in [
            text[:-4],
            text * 2,
            text.replace(b"run", b"other"),
            text.replace(b" 1 0", b" 1 x"),
            text.replace(b" 2 ", b" 3 "),
            text.replace(b"sticky", b"alarm"),
            text.replace(b"alarm 1", b"alarm 0"),
        ]:
            with self.subTest(bad=bad), self.assertRaises(Error):
                readback(bad, "run", 1, steps)

    @unittest.skipUnless(PAIR, "requires both native Rattle programs")
    def test_native_rejection(self):
        binary = replay.executable(proof.executable())
        for name, q in _mutations():
            with self.subTest(name=name):
                # Supply a complete enumeration to the replay process, so
                # a rejection cannot be explained by unfinished search.
                tree = [0]
                for i in reversed(range(len(q.seeds))):
                    if q.seeds[i] == 2:
                        tree = [1, i, *tree, *tree]

                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([q])
                r = subprocess.run(
                    [binary],
                    input=proof.frame([q], [tree]),
                    capture_output=True,
                    timeout=90,
                    check=False,
                )
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b""))
