"""Compare the delayed observer to all matching paths, including dead ends."""

import shutil
import tempfile
import unittest
from collections import defaultdict
from itertools import product
from pathlib import Path
from types import SimpleNamespace

from wirewitness.common import Budget, Error, Limit, execute, tool
from wirewitness.engine import Project
from wirewitness.horizon_rtl import HIT, LEGAL, DelayedMonitor, cubes, predicate_problem
from wirewitness.plant import Plant
from wirewitness.spec import load_project

ROOT = Path(__file__).resolve().parents[1]
TIME = 420


def instance(rows, initial, pins, delay):
    out = defaultdict(list)
    for i, (q, *_) in enumerate(rows):
        out[q].append(i)
    symbols = [w for _, w, *_ in rows]
    chosen = list(range(pins))
    p = SimpleNamespace(
        states=[0, 1],
        initial=initial,
        moves=rows,
        out=out,
        w=SimpleNamespace(all_taps=[SimpleNamespace(label=f"p{i}", age=0) for i in chosen]),
        project=lambda mask: (chosen, symbols),
    )
    return DelayedMonitor(p, chosen, symbols, delay)


def all_mismatches(problem):
    """Bit parallel evaluation under every valuation of the small free wire sets."""
    width = len(problem.seeds) - 2
    mask = (1 << (1 << width)) - 1
    values = [0, mask]
    for i in range(width):
        run = 1 << i
        values.append((mask // ((1 << (run * 2)) - 1)) * (((1 << run) - 1) << run))
    for a, b in problem.gates:
        values.append(mask ^ (values[a] & values[b]))
    return values[problem.root]


def step(m, state, word):
    enabled = [any((word & mask) == value for mask, value in terms) for terms in m.terms]

    def active(q):
        return any(enabled[j] and (state >> s) & 1 for s, j in m.actions[q])

    return active(LEGAL), active(HIT), sum(int(active(j)) << j for j in range(m.bits))


class DelayedSupportTests(unittest.TestCase):
    def test_small_multivalued_relations_and_terminated_histories(self):
        # A row can be absent. Two initial states permit ambiguity. Compare
        # existential positive support even where separation is unavailable.
        tested = 0
        for table in product(range(5), repeat=4):
            rows = [(i // 2, i % 2, (v - 1) // 2, (v - 1) % 2, i) for i, v in enumerate(table) if v]
            if not rows:
                continue
            for delay in (0, 1, 2):
                m = instance(rows, [0, 1], 1, delay)
                self.assertTrue(m.full_support)
                self.assertFalse(any(all_mismatches(p) for p in m.problems))
                stack = [(m.initial, {(0, ()), (1, ())}, 0)]
                while stack:
                    state, paths, n = stack.pop()
                    for bit in (0, 1):
                        later = {
                            (r, events + (e,))
                            for q, events in paths
                            for s, w, e, r, _ in rows
                            if q == s and bit == w
                        }
                        legal, hit, future = step(m, state, bit)
                        self.assertEqual(legal, bool(later))
                        self.assertEqual(hit, n >= delay and any(h[n - delay] for _, h in later))
                        tested += 1
                        if n < 4:
                            stack.append((future, later, n + 1))
        self.assertEqual(tested, 624 * 3 * 62)

    def test_dead_end_can_complete_a_report_but_never_extends_it(self):
        m = instance([(0, 1, 0, 0, 0), (0, 1, 1, 1, 1)], [0], 1, 1)
        # The only event terminates immediately, so it cannot be reported
        # at delay one. No positive register is required.
        self.assertEqual(m.bits, 1)
        self.assertEqual(step(m, m.initial, 1), (True, False, m.initial))
        m = instance([(0, 1, 1, 0, 0), (0, 0, 0, 1, 0)], [0], 1, 1)
        _, _, second = step(m, m.initial, 1)
        self.assertEqual(step(m, second, 0), (True, True, 0))
        self.assertEqual(step(m, 0, 1), (False, False, 0))

    def test_no_data_pins_and_bounded_resources(self):
        m = instance([(0, 0, 1, 1, 0), (1, 0, 0, 0, 0)], [0], 0, 20)
        self.assertFalse(m.pins)
        self.assertFalse(m.full_support)
        self.assertEqual(m.width, 1)
        self.assertTrue(m.problems)
        with self.assertRaises(Limit):
            instance([(0, 0, 1, 0, 0)], [0], 0, 513)
        with self.assertRaisesRegex(Error, "integer"):
            instance([(0, 0, 1, 0, 0)], [0], 0, True)

    def test_predicates_cover_absent_letters_and_changed_wildcards(self):
        for mask in range(256):
            words = tuple(w for w in range(8) if mask >> w & 1)
            terms = cubes(words, 3)
            self.assertFalse(all_mismatches(predicate_problem(words, terms, 3, 0)))
        self.assertTrue(all_mismatches(predicate_problem((0, 2), [(0, 0)], 3, 0)))

    def test_coefficient_checks_still_apply_when_the_full_miter_is_large(self):
        m = instance([(0, 1, 1, 1, 0), (1, 0, 0, 0, 0)], [0], 1, 17)
        self.assertFalse(m.full_support)
        self.assertTrue(m.equations)
        self.assertTrue(m.actions[HIT])
        m.actions[HIT] = []
        with self.assertRaisesRegex(Error, "coefficient"):
            m.coefficients()
        m.initial ^= 1
        with self.assertRaisesRegex(Error, "reset"):
            m.coefficients()

    def test_wrong_pending_update_is_not_a_local_law(self):
        m = instance([(0, 1, 1, 1, 0), (1, 0, 0, 0, 0)], [0], 1, 1)
        self.assertFalse(all_mismatches(m.support_problem()))
        m.actions[HIT] = []
        self.assertTrue(all_mismatches(m.support_problem()))


@unittest.skipUnless(
    all(shutil.which(t) for t in ("yosys", "z3", "iverilog", "vvp")), "needs EDA tools"
)
class DelayedHardwareTests(unittest.TestCase):
    def test_pipeline_response_recovers_request_two_clocks_late(self):
        cfg, src = load_project(ROOT / "src/wirewitness/examples/pipeline.json")
        cfg.update(event="request", observed=["response"], candidates=[])
        p = Project(cfg, src, seconds=TIME)
        a = Plant(p, budget=Budget(TIME))
        m = DelayedMonitor(a, *a.project(a.free), 2)
        self.assertLess(m.bits, len(a.states))
        self.assertFalse(any(all_mismatches(z) for z in m.problems))
        files = m.files(p)
        checked = m.validate(p, files, TIME)
        self.assertEqual(checked["yosys_step_checks"], 2)
        self.assertEqual(checked["attachment"]["pin_bits"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            for k in ("step.sv", "step.ys"):
                (wd / k).write_text(files[k])
            # The sequential miter must independently reject an update that
            # freezes all bits, even when it starts at an arbitrary code.
            bad = files["monitor.sv"].replace("if (clear) ww_memory <=", "if (1'b1) ww_memory <=")
            self.assertNotEqual(files["monitor.sv"], bad)
            (wd / "monitor.sv").write_text(bad)
            with self.assertRaisesRegex(Error, "proof did fail"):
                execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=wd, timeout=TIME)
