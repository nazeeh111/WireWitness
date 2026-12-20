"""Run real RTL through Yosys and Z3. Use separate exhaustive reference semantics."""

from __future__ import annotations

import itertools
import random
import shutil
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from wirewitness import proof
from wirewitness.cli import EXAMPLES, show
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.logic import bit
from wirewitness.spec import load_project

EDA = all(shutil.which(x) for x in ("yosys", "z3", "iverilog", "vvp"))
TIME = 300


def example(name="mailbox", **changes):
    cfg, inputs = load_project(EXAMPLES / (name + ".json"))
    cfg.update(changes)
    return Project(cfg, inputs, seconds=TIME)


def make(rtl, event="y", **options):
    return Project(
        {"top": "top", "clock": "clk", "sources": ["dut.sv"], "event": event, **options},
        {"dut.sv": rtl},
        seconds=TIME,
    )


def solve(p):
    return p.search(Budget(TIME))


def group(label, cost=1, **fields):
    return {"name": label, "signals": [label], "cost": cost, **fields}


@unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
class CompilerTests(unittest.TestCase):
    def test_mailbox_latency_and_repair(self):
        project = example()
        a = solve(project)
        self.assertEqual(a.cost, 2)
        with redirect_stdout(StringIO()) as log:
            show(a)
        self.assertNotIn("witnesses.vcd", log.getvalue())
        with redirect_stdout(StringIO()) as log:
            show(a, out=Path("my-design"))
        self.assertIn("my-design/witnesses.vcd", log.getvalue())
        self.assertEqual(a.record["selected"], [0, 1])
        self.assertEqual(a.status, "repair")
        self.assertEqual([p["net"] for p in a.report()["pins"]], ["full", "put", "take"])
        r = solve(Project({**project.cfg, "budget": 1}, project.sources, design=project.design))
        self.assertEqual((r.status, r.cost), ("over_budget", 2))
        b = solve(Project({**project.cfg, "delay": 1}, project.sources, design=project.design))
        self.assertEqual(b.cost, 0)
        self.assertEqual(
            b.report()["pins"],
            [{"index": 0, "net": "ack", "oldest": 0}, {"index": 1, "net": "put", "oldest": 1}],
        )
        self.assertTrue(b.validate(TIME)["monitor_replay"])
        self.assertTrue(b.eda["yosys_sat_checks"])

    def test_failure_invisible_after_all_options(self):
        result = solve(example("hidden"))
        self.assertEqual(result.status, "hidden")
        self.assertIsNone(result.detector)
        self.assertIsNone(result.cost)
        self.assertEqual(result.record["pairs"][-1]["different"], [])
        self.assertNotIn("monitor.sv", result.hardware())
        self.assertTrue(result.validate(TIME)["source_replay"])

    def test_memory_pricing_and_temporal_operators(self):
        project = example("stream", candidates=[group("word", 4, storage=1)])
        result = solve(project)
        self.assertEqual(result.cost, 8)
        self.assertEqual(result.record["selected"], [1])
        self.assertTrue(result.validate(TIME)["source_replay"])
        restricted = solve(
            Project(
                {**project.cfg, "candidates": [group("word", 4, max_age=0)]},
                project.sources,
                design=project.design,
            )
        )
        self.assertEqual(restricted.status, "hidden")
        p = example(
            "stream",
            event="rose(ready) && past(fell(valid)) && stable(word)",
            observed=["ready", "word", "valid"],
        )
        r = solve(p)
        self.assertEqual(r.cost, 0)
        self.assertTrue(r.validate(TIME)["source_replay"])

    def test_checked_under_an_assumption_only(self):
        rtl = "module top(input clk,a,b,c,output y); assign y=a ^ b; endmodule"
        p = make(rtl, assume=["c == (a ^ b)"], observed=["c"])
        r = solve(p)
        self.assertIn(r.detector.method, ("on-cover", "off-cover"))
        self.assertEqual(r.cost, 0)
        self.assertTrue(r.validate(TIME)["integration_elaborated"])
        p0 = Project({**p.cfg, "assume": []}, p.sources, design=p.design)
        self.assertEqual(solve(p0).status, "hidden")
        with self.assertRaisesRegex(Error, "No legal"):
            solve(Project({**p.cfg, "assume": ["a", "!a"]}, p.sources, design=p.design))
        for outcome in [False, True]:
            r = solve(
                Project({**p.cfg, "assume": ["y" if outcome else "!y"]}, p.sources, design=p.design)
            )
            self.assertEqual(r.status, "constant")
            self.assertEqual(r.report()["constant"], outcome)
            self.assertTrue(r.validate(TIME)["monitor_replay"])

    def test_bit_order_offsets_polarities_and_parameters(self):
        rtl = """module top #(parameter N=3)
             (input clk,input rn,input [2:4] a,input [N+5:6] b, output reg y);
             always @(posedge clk or negedge rn) if (!rn) y<=0; else y<=a[2] ^ b[6];
             endmodule"""
        p = make(
            rtl,
            "past(y) != y",
            parameters={"N": 5},
            start="reset",
            reset={"signal": "rn", "active": 0},
            history=2,
            observed=["a[2]", "b[6]"],
        )
        self.assertEqual(len(p.circuit.wires("b")), 5)
        self.assertEqual(p.circuit.expand(["a"])[0][0], "a[4]")
        self.assertEqual(p.circuit.expand(["b"])[0][0], "b[6]")
        r = solve(p)
        self.assertEqual(r.cost, 0)
        self.assertEqual(r.report()["metrics"]["history_ff"], 4)
        self.assertTrue(r.validate(TIME)["source_replay"])
        with self.assertRaisesRegex(Error, "reset"):
            Project({**p.cfg, "reset": {"signal": "rn", "active": 1}}, p.sources, design=p.design)

    def test_differential_lookup_tables(self):
        """Compare selected price AND detector on every input of each random LUT network.

        The reference directly partitions the 16 truth-table rows. It does
        not use the miter, the host logic simplifier, or any SAT package.
        """
        rng = random.Random(0x57495245)
        questions = []
        outcomes = set()
        for k in range(12):
            masks = [rng.randrange(65536) for _ in range(4)]
            masks.extend([0xAAAA, 0xCCCC, 0xF0F0, 0xFF00])
            prices = [rng.randrange(1, 9) for _ in masks]
            event = rng.randrange(1, 65535)
            if k % 3 == 1:
                event = masks[0] ^ masks[1]
            if k % 3 == 2:
                masks = masks[:2]
                prices = prices[:2]
            top = "module top(input clk,input [3:0] key,output y);"
            for i, x in enumerate(masks + [event]):
                top += f" wire [15:0] t{i}=16'h{x:04x}; wire f{i}=t{i}[key];"
            top += f" assign y=f{len(masks)};endmodule"
            p = make(top, candidates=[group(f"f{i}", price) for i, price in enumerate(prices)])
            r = solve(p)
            answers = [bool(event >> v & 1) for v in range(16)]

            def functional(trial, answers=answers, masks=masks):
                known = {}
                for v, outcome in enumerate(answers):
                    word = tuple(masks[i] >> v & 1 for i in trial)
                    if known.setdefault(word, outcome) != outcome:
                        return False
                return True

            best = min(
                (
                    sum(prices[j] for j in choice)
                    for n in range(len(prices) + 1)
                    for choice in itertools.combinations(range(len(prices)), n)
                    if functional(choice)
                ),
                default=None,
            )
            self.assertEqual(r.cost, best)
            outcomes.add(r.status)
            if r.detector:
                d = r.detector
                self.assertTrue(functional(r.record["selected"]))
                for v, expected in enumerate(answers):
                    values = {f"f{i}@0": bool(x >> v & 1) for i, x in enumerate(masks)}
                    self.assertEqual(bit(d.graph.evaluate(values), d.root), expected)
            questions.extend(r.problems)
        self.assertEqual(outcomes, {"repair", "hidden"})
        if proof.executable():
            trees = proof.check(questions, timeout=TIME)
            self.assertEqual(proof.check(questions, trees, timeout=TIME), trees)

    def test_initializer_survives_output_alias_and_stays_out_of_sat(self):
        rtl = """module top(input clk,rst,load,input [3:0] x,output [3:0] y);
                  reg [3:0] storage;
                  initial storage=4'ha;
                  always @(posedge clk) if(!rst && load)storage<=x;
                  assign y=storage;
                endmodule"""
        p = make(rtl, "load", observed=["load"], reset={"signal": "rst", "active": 1}, start="reset")
        r = solve(p)
        hw = r.hardware()
        self.assertNotIn('"init":', hw["miter.json"])
        self.assertTrue(r.validate(TIME)["integration_replay"])
        mutated = dict(hw)
        mutated["instrumented.sv"] = mutated["instrumented.sv"].replace(" = 4'ha;", ";")
        self.assertNotEqual(mutated["instrumented.sv"], hw["instrumented.sv"])
        from wirewitness.validation import check_eda

        with self.assertRaisesRegex(Error, "Wrapper changed y"):
            check_eda(mutated, p.sources, TIME)

    def test_no_silent_unsupported_models(self):
        for rtl, opts in [
            ("module top(input clk,other,d,output reg y);always @(posedge other)y<=d;endmodule", {}),
            ("module top(input clk,d,en,output reg y);always @* if(en)y=d;endmodule", {}),
            ("module top(input clk,d,output reg y);always @(negedge clk)y<=d;endmodule", {}),
            ("module top(input clk,output y);assign y=1'bx;endmodule", {}),
            ("module top(input clk,output y);assign y=clk;endmodule", {}),
            ("module top(input clk,input [1:0] y);endmodule", {}),
            ("module top(input clk,input y);endmodule", {"observed": ["clk"]}),
            ("module top(input clk,input y);endmodule", {"assume": ["rose(y)"]}),
            ("module top(input clk,input y);endmodule", {"observed": ["y", "y[0]"]}),
            ('`include "missing.v"', {}),
        ]:
            with self.subTest(rtl=rtl, opts=opts), self.assertRaises(Error):
                make(rtl, **opts)
        p = make("module top(input clk,input y);endmodule")
        with self.assertRaises(Limit):
            p.search(Budget(TIME, max_calls=1))
        for event in ["past(y,2)", "missing_wire", "y == 3'b000", "~clk"]:
            with self.assertRaises(Error):
                Project({**p.cfg, "event": event}, p.sources, design=p.design)


if __name__ == "__main__":
    unittest.main()
