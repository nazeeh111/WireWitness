"""Check the certificate boundary without trusting minimization or state labels."""

import copy
import shutil
import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.common import Budget, Error, Limit, ProcessFailure, execute, tool
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.expression import parse
from wirewitness.logic import Graph
from wirewitness.residual import Memory
from wirewitness.residual_rtl import relation
from wirewitness.synthesis import Detector


def run_length(n=4):
    g = Graph()
    root = g.all(g.var(f"data@{i}") for i in range(n))
    return Detector(g, root, "structural"), [{"index": 0, "net": "data", "oldest": n - 1}], n - 1


def walk(rows, ref, bits):
    while ref >= 0:
        i, zero, one = rows[ref]
        ref = one if bits[i] else zero
    return ~ref


def truth_table(mask):
    # One arbitrary 3-bit window output. Include constant functions and cases
    # in which the greatest possible age drops out of the detector.
    g = Graph()
    words = list(product([0, 1], repeat=3))
    terms = [g.var(f"data@{j}") for j in reversed(range(3))]
    f = g.any(
        g.all(k if v else -k for k, v in zip(terms, row, strict=True))
        for i, row in enumerate(words)
        if mask >> i & 1
    )
    return Detector(g, f, "structural")


class FunctionTests(unittest.TestCase):
    def test_all_three_sample_boolean_functions(self):
        # The reference compares current truth tables AND those one step later.
        for mask in range(256):

            def expected(seq, mask=mask):
                return mask >> (4 * seq[-3] + 2 * seq[-2] + seq[-1]) & 1

            def signature(hist):
                return tuple(
                    expected(hist + suffix) for k in (1, 2) for suffix in product((0, 1), repeat=k)
                )

            m = Memory(truth_table(mask), [{"index": 0, "net": "data", "oldest": 2}], 2, Budget())
            r = m.record
            ids = {}

            def state(hist, r=r):
                return walk(r["encoder"], len(r["encoder"]) - 1, hist[::-1])

            for hist in product((0, 1), repeat=2):
                q = state(hist)
                self.assertEqual(ids.setdefault(signature(hist), q), q)
                for x in (0, 1):
                    a = hist + (x,)
                    edge = walk(r["step"], r["roots"][q], (x,))
                    self.assertEqual((edge & 1, edge >> 1), (expected(a), state(a[1:])))
            self.assertEqual(set(ids.values()), set(range(len(ids))))
            self.assertEqual(len(ids), m.k)

    def test_sparse_strobe_does_not_force_irrelevant_ages(self):
        # A reply pulse qualifies a 29-cycle run on the other line.
        g = Graph()
        data = g.all(g.var(f"data@{i}") for i in range(1, 30))
        d = Detector(g, g.land(g.var("strobe@0"), data), "structural")
        pins = [{"index": 0, "net": "data", "oldest": 29}, {"index": 1, "net": "strobe", "oldest": 0}]
        m = Memory(d, pins, 29, Budget())
        identity = m.problems[0]
        self.assertEqual((m.k, m.bits, identity.seeds.count(2)), (30, 5, 60))
        self.assertIsNotNone(identity.advice)
        self.assertLessEqual((len(identity.advice) + 2) // 3, 64)
        with patch("wirewitness.proposal.propose", side_effect=AssertionError):
            replay = Memory(d, pins, 29, Budget(), m.record)
        self.assertEqual(replay.problems[0].header(), identity.header())
        self.assertIsNone(replay.problems[0].advice)
        if proof.executable():
            saved = proof.check([identity], timeout=120)
            proof.check([replay.problems[0]], list(saved), timeout=120)

    def test_checked_dimension_limits_and_empty_history(self):
        instant = Memory(*run_length(1), Budget())
        self.assertEqual((instant.k, instant.bits), (1, 0))
        self.assertEqual(instant.record["tests"], [])
        self.assertEqual(instant.record["encoder"], [])
        with patch("wirewitness.residual_search.MAX_STATES", 2), self.assertRaises(Limit):
            Memory(*run_length(4), Budget())
        d, pins, _ = run_length()
        with self.assertRaisesRegex(Error, "Fill shorter"):
            Memory(d, pins, 2, Budget())

    def test_replay_uses_no_discovery_and_requires_a_binary_classification_tree(self):
        args = run_length()
        r = Memory(*args, Budget()).record
        with patch("wirewitness.residual.discover", side_effect=AssertionError):
            self.assertEqual(Memory(*args, Budget(), r).record, r)
            for field, value in (
                ("initial", False),
                ("representatives", [[0, 1, True]] * 4),
                ("step", [[0, 0, 1]]),
                ("tests", [[[0], -1, -1]] * 3),
                ("roots", [-9] * 4),
                ("encoder", [[1, -1, -2], [1, 0, -1]]),
            ):
                with self.subTest(field=field), self.assertRaises(Error):
                    Memory(*args, Budget(), {**r, field: value})

    @unittest.skipUnless(proof.executable(), "requires Rattle")
    def test_rank_representative_test_output_and_step_are_real_obligations(self):
        args = run_length()
        m = Memory(*args, Budget())
        self.assertEqual(m.k, 4)
        checked = proof.check(m.problems, timeout=420)
        for key, idx in (
            ("initial", 1),
            ("reached", 1),
            ("test", 1),
            ("answer", 0),
            ("next", 0),
            ("encode", 0),
        ):
            r = copy.deepcopy(m.record)
            if key == "initial":
                r["initial"] = 1
            elif key == "reached":
                r["representatives"][3][-1] = 0
            elif key == "test":
                r["tests"][-1][0][0] = 0
            elif key == "answer":
                r["step"][3][-1] = ~6
            elif key == "next":
                r["step"][0][-1] = ~4
            else:
                r["encoder"][0][1] = ~0
            bad = Memory(*args, Budget(), r)
            with self.subTest(key=key), self.assertRaisesRegex(Error, "did not close"):
                proof.check([bad.problems[idx]], [checked[idx]], timeout=420)

    def test_temporal_expansion_is_bounded(self):
        parse("held(ok,65)")
        for expr in ("held(ok)", "held(ok,0)", "held(ok,66)", "held(ok,1'b1)"):
            with self.assertRaises(Error):
                parse(expr)
        with self.assertRaises(Limit):
            parse("held(held(held(ok,64),64),64)")


@unittest.skipUnless(
    all(shutil.which(x) for x in ("yosys", "iverilog", "vvp", "z3")) and proof.executable(),
    "requires native and EDA toolchains",
)
class InstalledWindow(unittest.TestCase):
    def test_held_through_reset_delayed_capture_and_replay(self):
        source = """module flag(input clk,rst,stalled,input [1:0] data,output reg q);
            always @(posedge clk) q <= rst ? 0 : stalled;
        endmodule"""
        cfg = {
            "top": "flag",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "any",
            "sources": ["flag.sv"],
            "observed": ["stalled"],
            "event": "held(stalled,4)",
            "history": 3,
            "delay": 1,
        }
        p = Project(cfg, {"flag.sv": source}, seconds=420)
        for event in ("held(data,4)", "held(stalled,5)"):
            with self.assertRaises(Error):
                Project({**cfg, "event": event}, p.sources, design=p.design)
        z = p.search(Budget(420), min_data=True, full_model=True)
        self.assertEqual((z.memory.k, z.memory.bits), (5, 3))
        z.certify(timeout=420)
        z.validate(timeout=420)
        self.assertEqual(z.eda["state_relation"], "all_binary_transitions")
        self.assertIn("relation.sv", z.hardware())
        self.assertIn("reference.sv", z.hardware())

        # The state space has three spare codes. The reset proof alone
        # cannot catch a wrong update restricted to precisely those states.
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            original = z.hardware()["monitor.sv"]
            old = "default: update ="
            self.assertEqual(original.count(old), 1)
            bad = original.replace(old, "default: update = 4'd15; //")
            (job / "monitor.sv").write_text(bad)
            miter, script = relation(z.memory, z.w.spec.last)
            (job / "relation.sv").write_text(miter)
            (job / "check.ys").write_text(script)
            with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                execute([tool("yosys"), "-Q", "-s", "check.ys"], cwd=job, timeout=420)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "cert"
            write_bundle(d, z)
            with patch("wirewitness.residual.discover", side_effect=AssertionError):
                readback = verify_bundle(p.fresh(), d, timeout=420)
                self.assertEqual(readback.record, z.record)
        with self.assertRaises(Error):
            p.fresh().reconstruct({**z.record, "memory": None})
