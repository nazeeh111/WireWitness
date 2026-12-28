"""Check the factored invalid-payload conversion against its original semantics."""

from __future__ import annotations

import random
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import patch

import test_trial_reset as fixture
from test_trial_reset import EDA, project

from wirewitness import proof, trial_reset
from wirewitness.common import Budget, Error
from wirewitness.obligations import Network
from wirewitness.plant import live_registers
from wirewitness.trial import Trial


def evaluate(question, inputs):
    v = list(inputs)
    for a, b in question.gates:
        v.append(1 - (v[a] & v[b]))
    return v[question.root]


class ComponentTests(unittest.TestCase):
    def test_all_bit_patterns_and_unused_gates(self):
        # In order: both legality bits followed by four pairs of outputs.
        fixed = {"guard": 0}
        for k in range(10):
            fixed[str(k)] = 2
        graph = Network(fixed)
        z = [graph.wire[str(k)] for k in range(10)]
        left, right = z[::2], z[1::2]
        graph.xor(z[0], z[7])
        base = trial_reset._combined(deepcopy(graph), left, right)
        subset = trial_reset._separate(graph, left, right, 2, None)
        self.assertEqual(len(subset), 5)
        self.assertEqual(
            [x.label.split("preserves ")[1] for x in subset],
            ["legality", "event", "pin 0", "normalized successor 0", "normalized successor 1"],
        )
        self.assertTrue(all(x.seeds == graph.seeds for x in subset))
        self.assertTrue(all(graph.gates[0] not in x.gates for x in subset))
        for assignment in product((0, 1), repeat=10):
            values = [0, 1, 0, *assignment]
            a, b = assignment[::2], assignment[1::2]
            bad = (a[0] != b[0]) or (a[0] and a[1:] != b[1:])
            self.assertEqual(bool(evaluate(base, values)), bool(bad))
            self.assertEqual(any(evaluate(q, values) for q in subset), bool(bad))

    def test_copy_shared_dags_with_cones_and_complements(self):
        rng = random.Random(903)
        for _ in range(64):
            n = Network({"fixed": 0, **{str(i): 2 for i in range(6)}})
            for _ in range(48):
                size = len(n.gates) + len(n.seeds)
                n.nand(rng.randrange(size), rng.randrange(size))
            root = rng.randrange(len(n.gates) + len(n.seeds))
            copy = trial_reset._cone(n, root, "test")
            self.assertEqual(n.inputs, copy.inputs)
            self.assertEqual(n.seeds, copy.seeds)
            self.assertLessEqual(len(copy.gates), len(n.gates))
            for values in product((0, 1), repeat=6):
                bits = [0, 1, 0, *values]
                self.assertEqual(evaluate(n.problem("full", root), bits), evaluate(copy, bits))

    def test_output_selection_is_never_supplied_by_the_record(self):
        doc = {"enable": 0, "active": 1, "payload": [1]}
        for bad in [False, 1, [], [0], None]:
            with self.subTest(bad=bad), self.assertRaises(Error):
                trial_reset.Mask([0, 1], dict(doc, per_output=bad))
        with self.assertRaises(Error):
            trial_reset.Mask([0, 1], dict(doc, per_output=True, omit=[1]))

    @unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
    def test_both_formats_and_no_search_during_replay(self):
        p = project(fixture.TrialResetTests.RTL)
        original = Trial(p)
        doc = deepcopy(original.record)
        self.assertNotIn("per_output", doc["plant"]["normalization"])
        doc["plant"]["normalization"]["per_output"] = True
        with patch("wirewitness.proposal.propose", side_effect=AssertionError("proof search")):
            split = Trial(p, record=doc)
        self.assertEqual(original.bench, split.bench)
        self.assertEqual(original.steps, split.steps)
        self.assertEqual(split.record, doc)

    @unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
    def test_a_fault_in_any_component_is_rejected(self):
        for cause, options in (
            ("pin", {"observed": ("saved", "valid")}),
            ("legality", {"assume": ("!saved",)}),
            ("event", {"event": "saved"}),
            ("normalized successor", {}),
        ):
            design = fixture.TrialResetTests.RTL
            if cause == "normalized successor":
                design = design.replace("if (!rst && take)", "if (!rst && take && !hold)")
            with self.subTest(cause=cause):
                p = project(design, **options)
                w = p.window
                regs = live_registers(w)
                mask = trial_reset.Mask(
                    regs,
                    {
                        "enable": w.circuit.wires("valid")[0],
                        "active": 1,
                        "per_output": True,
                        "payload": [w.circuit.wires("saved")[0]],
                    },
                )
                questions = mask.questions(w, regs, Budget(30))
                faulty = []
                for q in questions:
                    free = [j for j, value in enumerate(q.seeds) if value == 2]
                    for values in product((0, 1), repeat=len(free)):
                        row = q.seeds.copy()
                        for j, val in zip(free, values, strict=True):
                            row[j] = val
                        if evaluate(q, row):
                            faulty.append(q)
                            break
                self.assertTrue(any(cause in q.label for q in faulty))
                if proof.executable():
                    with self.assertRaisesRegex(Error, "did not close"):
                        proof.check(questions)


if __name__ == "__main__":
    unittest.main()
