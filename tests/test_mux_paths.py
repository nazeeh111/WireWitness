"""Contradictory mux paths, including paths Yosys left in a round-robin arbiter."""

import unittest
from itertools import product
from types import SimpleNamespace

from wirewitness.common import Error
from wirewitness.logic import bit
from wirewitness.rtl import Circuit


def fixture(unknown, negate):
    ports = {
        name: {"direction": "input", "bits": [i]}
        for i, name in enumerate(("clk", "select", "other", "data"), start=2)
    }

    def mux(a, b, select, out):
        return {
            "type": "$_NMUX_" if negate else "$_MUX_",
            "connections": {"A": [a], "B": [b], "S": [select], "Y": [out]},
        }

    cells = {
        "unreachable": mux(5, unknown, 3, 6),
        "intervening": mux("0", 6, 4, 7),
        "safe": mux(7, "1", 3, 8),
        "unsafe": mux("1", 7, 3, 9),
        "state": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [7], "Q": [10]}},
        "next_cycle": mux(10, "1", 3, 11),
    }
    spec = SimpleNamespace(top="dut", clock="clk", reset=None, start="any")
    module = {"ports": ports, "netnames": ports, "cells": cells}
    return Circuit({"modules": {"dut": module}}, spec)


class MuxTests(unittest.TestCase):
    def test_only_contradictory_paths_are_pruned(self):
        for unknown, negate in product(("x", "z"), (False, True)):
            c = fixture(unknown, negate)
            root = c.read(8, 0)
            for s, other, data in product((False, True), repeat=3):
                model = {"in:0:select": s, "in:0:other": other, "in:0:data": data}
                inner = data ^ negate
                middle = (inner if other else False) ^ negate
                expected = (True if s else middle) ^ negate
                self.assertEqual(bit(c.graph.evaluate(model), root), expected)
            # A simplified sub-expression has meaning only under its guards.
            # Reusing it from the opposite path or another edge would be unsound.
            for wire, time in ((6, 0), (7, 0), (9, 0), (11, 1)):
                with self.assertRaisesRegex(Error, "Unknown or high-impedance"):
                    c.read(wire, time)
