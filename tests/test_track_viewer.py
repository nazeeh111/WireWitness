"""Numeric state names in a tracking report must follow packed RTL bit order."""

import json
import shutil
import unittest

from wirewitness.engine import Project
from wirewitness.track_viewer import state_buses
from wirewitness.tracking import Tracker


def project(bus, event="level == 2'd1"):
    return Project(
        {
            "top": "phase",
            "sources": ["phase.sv"],
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "observed": ["inc"],
            "start": "reachable",
            "event": event,
        },
        {
            "phase.sv": f"""module phase(input clk,rst,inc,output reg {bus} level);
            always @(posedge clk or posedge rst)
                if (rst) level <= 0; else if (inc) level <= level + 1'b1;
        endmodule"""
        },
    )


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class TrackViewer(unittest.TestCase):
    def test_nonstandard_bus_indices_and_reset_instructions(self):
        for bus in ("[0:1]", "[4:5]", "[7:6]"):
            with self.subTest(bus=bus):
                t = Tracker(project(bus), async_clear=True)
                html = t.render(t.files()).decode()
                info = json.loads(html.split('id="experiment">')[1].split("</script>")[0])
                self.assertIn("of D.stateBuses", html)
                self.assertNotIn("/*state-order*/", html)
                self.assertIn("recovery and removal", html)
                [(name, order)] = info["stateBuses"]
                self.assertEqual(name, "level")
                seen = set()
                for state, _, event, _ in info["moves"]:
                    value = sum(int(info["states"][state][pos]) << j for j, pos in enumerate(order))
                    self.assertEqual(bool(event), value == 1)
                    seen.add(value)
                self.assertEqual(seen, set(range(4)))

    def test_signed_partial_and_ordinary_buses(self):
        c = project("[1:0]").circuit
        registers = c.module["netnames"]["level"]["bits"]
        self.assertIsNone(state_buses(c, registers))
        self.assertEqual(state_buses(c, registers[:1]), [])
        signed = project("signed [1:0]").circuit
        wires = signed.module["netnames"]["level"]["bits"]
        self.assertEqual(state_buses(signed, wires), [])
        t = Tracker(project("[1:0]"))
        html = t.render(t.files()).decode()
        self.assertIn("across a rising edge.", html)
        self.assertNotIn("/*clear-style*/", html)
