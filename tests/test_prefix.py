"""A cut is local to the proof and must preserve even unpurchased ports."""

from __future__ import annotations

import itertools
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_optimum import family

from wirewitness import proof, proposal
from wirewitness.common import Budget, Error
from wirewitness.logic import TRUE, Graph
from wirewitness.obligations import FORMAT, materialize
from wirewitness.optimum import Optimum, partition
from wirewitness.synthesis import Detector
from wirewitness.window import Action, Tap


def simulate(model, pins):
    wires = [0, 1, *pins]
    for a, b in model.gates:
        wires.append(1 - wires[a] * wires[b])
    return (
        wires[model.legal],
        wires[model.event],
        [wires[i] for i in model.observed],
        [[wires[i] for i in group] for group in model.groups],
    )


def paid_run():
    # 26 independent primary inputs in thirteen AND pairs. The event
    # requires that none of those pairs is high, including the paid pair.
    source, observer = Graph(), Graph()
    taps = [
        Tap(f"p{i}", i, 0, source.land(source.var(f"x{i}"), source.var(f"y{i}"))) for i in range(13)
    ]
    w = SimpleNamespace(
        graph=source,
        spec=SimpleNamespace(start="any"),
        legal=TRUE,
        event=source.all(-t.ref for t in taps),
        observed=taps[:-1],
        all_taps=taps,
        actions=[Action(0, "last", 0, 3, [taps[-1]])],
        bought=lambda ids: taps,
    )
    d = Detector(observer, observer.all(-observer.var(t.key) for t in taps), "structural")
    bad = dict.fromkeys(source.names.values(), False)
    clear = {**bad, "x12": True, "y12": True}
    record = {
        "format": FORMAT,
        "full_model": True,
        "selected": [0],
        "samples": {"bad": bad, "clear": clear},
        "pairs": [{"bad": bad, "clear": clear, "different": [0], "tested": []}],
        "detector": d.serialize(),
        "cut": 0,
        "rewrites": [],
        "charges": [[0, 3]],
    }
    return w, record


class PrefixTests(unittest.TestCase):
    def test_permutation_preserves_the_complete_word(self):
        checked = 0
        for problem in family():
            model = problem.model
            ports = [*model.observed]
            for take, group in zip(problem.selected, model.groups, strict=True):
                if take:
                    ports.extend(group)
            moved, _ = partition(model, ports)
            self.assertEqual(len(moved.gates), len(model.gates))
            self.assertEqual((moved.trials, moved.payment), (model.trials, model.payment))
            for pins in itertools.product((0, 1), repeat=2):
                self.assertEqual(simulate(moved, pins), simulate(model, pins))
                checked += 1
        self.assertEqual(checked, 4576)

    @unittest.skipUnless(proof.executable(), "requires the prefix-capable Rattle checker")
    def test_paid_tree_on_the_native_checker(self):
        w, record = paid_run()
        _, _, problems = materialize(w, record, search=Budget(max_leaves=29))
        problem = next(p for p in problems if isinstance(p, Optimum))
        checked = proof.check([problem], timeout=120)
        self.assertEqual(checked, [problem.advice])
        restored = materialize(w, {**record, "prefix_gates": problem.prefix})[2]
        fresh = next(p for p in restored if isinstance(p, Optimum))
        proof.check([fresh], checked, timeout=120)
        trial = fresh.model.trials[0]
        fresh.model.trials[0] = trial[0], trial[0]
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([fresh], checked, timeout=120)
        fresh.model.trials[0] = trial
        fresh.model.payment.claim = 4
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([fresh], checked, timeout=120)

    def test_polarity_budget_and_restore(self):
        w, record = paid_run()
        _, cost, problems = materialize(w, record, search=Budget(max_leaves=29))
        self.assertEqual(cost, 3)
        problem = next(p for p in problems if isinstance(p, Optimum))
        self.assertEqual((problem.prefix, len(problem.order)), (13, 13))
        self.assertEqual(problem.header()[:4], [0, 0, 514, 13])
        self.assertEqual(len(problem.advice), 3 * 14 - 2)
        self.assertTrue(proof.valid_tree(problem, problem.advice))
        legacy = next(p for p in materialize(w, record)[2] if isinstance(p, Optimum))
        self.assertEqual(legacy.header()[2], 513)
        with self.assertRaisesRegex(Error, "Cut index"):
            proof.valid_tree(legacy, problem.advice)
        with patch.object(proposal, "propose", side_effect=AssertionError):
            saved = {**record, "prefix_gates": 13}
            restored = next(p for p in materialize(w, saved)[2] if isinstance(p, Optimum))
            self.assertIsNone(restored.advice)
            self.assertEqual(restored.header(), problem.header())
            self.assertEqual(restored.summary(), problem.summary())
            for value in (None, True, 0, -1, 12, 14, 13.0, "13"):
                with self.subTest(value=value), self.assertRaisesRegex(Error, "prefix"):
                    materialize(w, {**record, "prefix_gates": value})
            del saved["full_model"]
            with self.assertRaisesRegex(Error, "prefix"):
                materialize(w, saved)
