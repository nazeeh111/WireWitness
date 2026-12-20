"""Conformance of unknown-value handling on Boolean and four-state controls."""

import json
import shutil
import tempfile
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.channel import Channel
from wirewitness.common import Budget, Error
from wirewitness.definedness import CheckedInputs, lift
from wirewitness.engine import Netlist, Project, read_files, write_files
from wirewitness.logic import Graph, bit
from wirewitness.rtl import PRIMS, Circuit

TIME = 480
RTL = """module lost(input clk, input s, d, output o);
    (* keep *) wire maybe = s ? 1'bx : d;
    assign o = !s && maybe;
endmodule
"""
SPEC = {"top": "lost", "event": "o", "sources": ["lost.sv"], "clock": "clk", "observed": ["s"]}
FILES = {"lost.sv": RTL}


def concrete(kind, a, b=None, s=None):
    if kind == "$_BUF_":
        return a
    if kind == "$_NOT_":
        return not a
    return {
        "$_AND_": a and b,
        "$_OR_": a or b,
        "$_XOR_": a != b,
        "$_ANDNOT_": a and not b,
        "$_ORNOT_": a or not b,
        "$_NAND_": not (a and b),
        "$_NOR_": not (a or b),
        "$_XNOR_": a == b,
        "$_MUX_": b if s else a,
        "$_NMUX_": not (b if s else a),
    }[kind]


class GateTests(unittest.TestCase):
    def test_all_packed_cells_versus_boolean_completions(self):
        count = 0
        for kind, ports in PRIMS.items():
            g = Graph()
            pins = [(g.var(p), g.var(p + "x")) for p in ports]
            rails = lift(g, kind, *pins)
            for args in product(range(4), repeat=len(pins)):
                assignment = {}
                for p, v in zip(ports, args, strict=True):
                    assignment[p] = bool(v & 1)
                    assignment[p + "x"] = v >= 2
                values = g.evaluate(assignment)
                actual = tuple(bit(values, ref) for ref in rails)
                completions = product(*[(False, True) if v >= 2 else (bool(v),) for v in args])
                possible = {concrete(kind, *c) for c in completions}
                expected = concrete(kind, *(bool(v & 1) for v in args)), len(possible) > 1
                self.assertEqual(actual, expected, (kind, args))
                count += 1
        self.assertEqual(count, 264)

    def test_shared_unknown_reconvergence_is_conservative(self):
        g = Graph()
        value, flag = lift(g, "$_XOR_", (-1, 1), (-1, 1))
        self.assertEqual(value, -1)
        self.assertEqual(flag, 1)


@unittest.skipUnless(shutil.which("yosys") and proof.executable(), "needs Yosys and native checker")
class SourceTests(unittest.TestCase):
    def test_unreachable_unknown_survives_source_replay(self):
        # Old reader stopped at the AND following a mux with an X arm.
        with self.assertRaisesRegex(Error, "Unknown or high-impedance"):
            Project(SPEC, FILES)
        p = Netlist(SPEC, FILES)
        c = Channel(p, ["d"], timeout=TIME)
        self.assertEqual(c.defined, ["o"])
        self.assertEqual(c.rows, [[0, 0, 0], [0, 1, 0], [1, 0, 1], [1, 1, 0]])
        # The native graph still contains the contradictory product.
        self.assertIn("No X", c.problems[0].label)
        self.assertEqual(c.problems[0].seeds.count(2), 1)
        self.assertGreater(len(c.problems[0].gates), 0)
        c.certify(timeout=TIME)
        self.assertEqual(c.report()["x_independent"], ["o"])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            c.save(out)
            with patch("wirewitness.proposal.propose", side_effect=AssertionError("discovery")):
                fresh = Channel.replay(p, ["d"], [], out, eda=False, timeout=TIME)
            self.assertEqual(fresh.problems, c.problems)
            files = read_files(out, c.binding)
            saved = json.loads(files["proof.json"])
            saved["trees"][0] = [0]
            # Digests are untrusted. A false one-leaf proof still fails.
            files["proof.json"] = (
                json.dumps(saved, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
            bad = Path(tmp) / "forged"
            write_files(bad, c.binding, files)
            with self.assertRaisesRegex(Error, "did not close"):
                Channel.replay(p, ["d"], [], bad, eda=False, timeout=TIME)

    def test_relevant_unknown_rejected_even_under_assumptions(self):
        p = Netlist({**SPEC, "event": "maybe", "assume": ["!s"]}, FILES)
        with self.assertRaisesRegex(Error, "Could not rule out X"):
            Channel(p, ["d"], timeout=TIME)
        base = Netlist(SPEC, FILES)
        for send, events in [(["d", "maybe"], []), (["d"], ["maybe"])]:
            with self.assertRaisesRegex(Error, "Could not rule out X"):
                Channel(base, send, events, timeout=TIME)

    def test_high_impedance_and_reset_are_outside_the_fallback(self):
        source = Netlist(SPEC, FILES)
        reader = CheckedInputs(Circuit(source.design, source.spec))
        endpoint = reader.wires("maybe")[0]
        # Inject an explicit Z after lowering to isolate the reader test.
        kind, inputs = reader.gates[endpoint]
        reader.gates[endpoint] = kind, tuple("z" if x == "x" else x for x in inputs)
        with self.assertRaisesRegex(Error, "high-impedance"):
            reader.read(reader.wires("o")[0], 0)
        self.assertEqual(reader.problems(Budget(TIME)), [])
        reset = Netlist(
            {**SPEC, "reset": {"signal": "rst", "active": 1}, "start": "reset"},
            {"lost.sv": RTL.replace("input clk", "input clk, rst")},
        )
        with self.assertRaisesRegex(Error, "high-impedance"):
            Channel(reset, ["d"], timeout=TIME)
