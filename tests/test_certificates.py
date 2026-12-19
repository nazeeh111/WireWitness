"""Countermodels for guards and numeric certificates."""

from __future__ import annotations

import copy
import itertools
import random
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import images, proof
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error
from wirewitness.engine import Project
from wirewitness.guard import Guard
from wirewitness.logic import bit
from wirewitness.packing import Payment, suggest
from wirewitness.spec import load_project

TIME = 300


class PaymentTests(unittest.TestCase):
    def test_odd_cycle_has_integrality_gap(self):
        # Three pairwise intersections cannot fund an integral dual of 2.
        # Certification must fall back to the full Boolean cost query.
        self.assertIsNone(suggest([1] * 3, [[0, 1], [1, 2], [0, 2]], 2))

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle checker")
    def test_batch_and_largest_action_domain(self):
        rng = random.Random(328)
        payments = []
        for n in (1, 2, 3, 6, 8, 64, 128, 512):
            prices = [rng.randrange(1, 10**12) for _ in range(n)]
            rows = [(i, p, {i}) for i, p in enumerate(prices)]
            payments.append(Payment(prices, sum(prices), rows))
        trees = proof.check(payments, timeout=TIME)
        self.assertEqual(trees, [[0]] * len(payments))
        self.assertEqual(proof.check(payments, trees, timeout=TIME), trees)

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle checker")
    def test_unfunded_claim_and_double_spending(self):
        valid = Payment([1, 1, 4], 2, [(0, 1, {0, 2}), (1, 1, {1, 2})])
        self.assertEqual(proof.check([valid], timeout=TIME), [[0]])
        for forged in (
            Payment([1, 1, 1], 2, valid.rows),
            Payment([1, 1, 4], 3, valid.rows),
            Payment([1, 1, 4], 1, valid.rows),
        ):
            with self.subTest(case=forged), self.assertRaisesRegex(Error, "did not close"):
                proof.check([forged], timeout=TIME)


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class GuardTests(unittest.TestCase):
    def test_all_observation_words_and_recovered_witnesses(self):
        # The reference enumerates the DUT truth table, including impossible
        # histories. Both Boolean classes and each inverse circuit must agree.
        rtl = """module dut(input clk,a,b,c,output u,v,w);
                assign u=a & b;assign v=a^b;assign w=c^a;endmodule"""
        base = {"top": "dut", "clock": "clk", "sources": ["unit.sv"], "event": "w"}
        src = {"unit.sv": rtl}
        p = Project(base, src, seconds=TIME)
        batch = []
        for event, fn in (
            ("w", lambda a, b, c: c ^ a),
            ("a && c", lambda a, b, c: a and c),
            ("u || v", lambda a, b, c: a or b),
            ("c", lambda a, b, c: c),
            ("1", lambda *a: True),
        ):
            for names in [[], ["a", "u"], ["u", "v"], ["v", "w", "b"], ["a", "b", "c"]]:
                cfg = {**base, "observed": names, "event": event, "assume": ["!c || b"]}
                project = Project(cfg, src, design=p.design)
                result = Guard(project, timeout=TIME)
                w = project.window
                languages = {}
                for a, b, c in itertools.product([False, True], repeat=3):
                    if c and not b:
                        continue
                    signals = {"a": a, "b": b, "c": c, "u": a and b, "v": a ^ b, "w": c ^ a}
                    word = tuple(signals[k] for k in names)
                    languages.setdefault(word, set()).add(bool(fn(a, b, c)))
                for word in itertools.product([False, True], repeat=len(names)):
                    values = {k + "@0": v for k, v in zip(names, word)}
                    target = languages.get(word, set())
                    for side in ("bad", "clear"):
                        outcome = side == "bad"
                        d = result.record["classes"][side]["image"]
                        im = images.Image.restore(d, values, w.graph.names.values())
                        y = im.graph.evaluate(values)
                        self.assertEqual(bit(y, im.root), outcome in target)
                        if outcome in target:
                            model = {key: bit(y, ref) for key, ref in im.choose.items()}
                            a, b, c = [model.get("in:0:" + k, False) for k in "abc"]
                            self.assertTrue(not c or b)
                            self.assertEqual(fn(a, b, c), outcome)
                            signals = {"a": a, "b": b, "c": c, "u": a and b, "v": a ^ b, "w": c ^ a}
                            self.assertEqual(tuple(signals[k] for k in names), word)
                batch.extend(result.problems)
        if proof.executable():
            proof.check(batch, timeout=TIME)

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle kernel")
    def test_wrong_inverse_witness_does_not_pass(self):
        cfg = {"top": "dut", "clock": "clk", "sources": ["t.v"], "event": "b", "observed": ["a"]}
        p = Project(cfg, {"t.v": "module dut(input clk,a,b); endmodule"}, seconds=TIME)
        result = Guard(p, timeout=TIME)
        forged = copy.deepcopy(result.record)
        forged["classes"]["bad"]["image"]["choose"]["in:0:b"] = -1
        _, cases = images.reconstruct(p.window, forged)
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check(cases, timeout=TIME)

    @unittest.skipUnless(
        proof.executable() and shutil.which("iverilog") and shutil.which("vvp"),
        "requires Rattle and Icarus",
    )
    def test_guard_round_trip_and_budget(self):
        cfg, src = load_project(EXAMPLES / "stream.json")
        p = Project(cfg, src, seconds=TIME)
        with self.assertRaisesRegex(Error, "budget"):
            Guard(p, [0], TIME)
        guard = Guard(p, timeout=TIME)
        guard.certify(TIME)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "replay"
            guard.save(path)
            with patch(
                "wirewitness.solver.Oracle.sat", side_effect=AssertionError("search on replay")
            ):
                checked = Guard.replay(Project(cfg, src, seconds=TIME), path, TIME)
            self.assertTrue(checked.eda["guard_replay"])
            self.assertGreater(checked.eda["yosys_sat_checks"], 1)
            self.assertEqual(checked.report()["metrics"]["history_ff"], 2)

    def test_fallback_proves_nonintegral_dual_case(self):
        # Failure iff any input. Pricing each pair of input bits at 1
        # yields three minimal collisions and minimum cover price 2.
        cfg = {
            "top": "dut",
            "clock": "clk",
            "sources": ["dut.sv"],
            "event": "a || b || c",
            "candidates": [
                {"name": pair, "signals": list(pair), "cost": 1} for pair in ("ab", "bc", "ac")
            ],
        }
        project = Project(cfg, {"dut.sv": "module dut(input clk,a,b,c);endmodule"}, seconds=TIME)
        r = project.search(Budget(TIME))
        self.assertEqual(r.cost, 2)
        self.assertNotIn("charges", r.record)
        self.assertTrue(any("No cover below" in p.label for p in r.problems))
        if proof.executable():
            r.certify(timeout=TIME)


if __name__ == "__main__":
    unittest.main()
