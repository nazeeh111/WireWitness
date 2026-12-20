"""Digital reset styles for a continuous observer and its output wrapper."""

import copy
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.common import Error, execute, tool
from wirewitness.engine import Project
from wirewitness.tracking import Tracker

TIME = 300
NATIVE = proof.executable()


def make(mode):
    reset = " or negedge rst_n" if mode != "sync" else ""
    return Project(
        {
            "top": "level",
            "sources": ["level.sv"],
            "clock": "clk",
            "reset": {"signal": "rst_n", "active": 0},
            "observed": ["go"],
            "start": "reachable",
            "event": "q ^ old" if mode == "mixed" else "q",
        },
        {
            "level.sv": f"""module level(input clk,rst_n,go,output reg q,old);
        always @(posedge clk{reset})
            if (!rst_n) q <= 1; else if (go) q <= !q;
        always @(posedge clk)
            if (!rst_n) old <= 0; else old <= q;
    endmodule"""
        },
        seconds=TIME,
    )


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class AsyncClearTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_both_attachments_over_all_six_step_commands_and_single_restart_positions(self):
        path = Path(__file__).with_name("restart.sv")
        source = path.read_text().split("`ifdef TESTBENCH")[0]
        p = Project(
            {
                "top": "pending",
                "clock": "clk",
                "reset": {"signal": "rst", "active": 1},
                "sources": ["pending.sv"],
                "observed": ["send", "ack"],
                "event": "send && !free",
                "candidates": [{"name": "state", "cost": 3, "signals": ["free"]}],
                "start": "reachable",
            },
            {"pending.sv": source},
            seconds=TIME,
        )
        t = Tracker(p, async_clear=True, timeout=TIME)
        self.assertEqual(t.report()["memory"]["states"], 2)
        files = t.hardware()
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            (wd / "monitor.sv").write_text(files["monitor.sv"])
            for name in ("attached", "instrumented"):
                with self.subTest(wrapper=name):
                    (wd / "dut.sv").write_text(files[name + ".sv"])
                    execute(
                        [
                            tool("iverilog"),
                            "-g2012",
                            "-DTESTBENCH",
                            "-DTOP=ww_" + name,
                            "-s",
                            "tb",
                            "-o",
                            "bench",
                            path,
                            "monitor.sv",
                            "dut.sv",
                        ],
                        cwd=wd,
                        timeout=TIME,
                    )
                    out = execute([tool("vvp"), "bench"], cwd=wd, timeout=TIME)
                    self.assertIn("PASS histories=28672 edges=172032 between-clock resets=24576", out)

    def test_sync_or_mixed_live_state_is_ineligible_including_on_replay(self):
        for mode in ("sync", "mixed"):
            p = make(mode)
            with self.subTest(mode=mode), self.assertRaisesRegex(Error, "every live"):
                Tracker(p, async_clear=True, timeout=TIME)
            t = Tracker(p, timeout=TIME)
            self.assertNotIn("async_clear", t.record)
            with self.assertRaisesRegex(Error, "boolean"):
                Tracker(p, async_clear=1, timeout=TIME)
            with self.assertRaisesRegex(Error, "reset style"):
                Tracker(p, record=t.record, async_clear=True, timeout=TIME)
            with self.assertRaisesRegex(Error, "every live"):
                Tracker(p, record=t.record | {"async_clear": True}, timeout=TIME)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_only_live_bits_need_to_reset_and_async_value_can_be_one(self):
        p = make("async")
        t = Tracker(p, async_clear=True, timeout=TIME)
        self.assertTrue(t.report()["async_clear"])
        self.assertEqual(t.plant.states[t.plant.initial[0]], 1)
        self.assertEqual(len(t.plant.registers), 1)
        self.assertEqual(len(p.circuit.ff), 2)
        t.validate(TIME)
        self.assertEqual(t.eda["simulated_reset_pulses"], 4)
        self.assertEqual(t.eda["yosys_step_checks"], 3)
        files = dict(t.hardware())
        files["monitor.sv"] = files["monitor.sv"].replace(" or posedge clear", "")
        self.assertNotEqual(files["monitor.sv"], t.hardware()["monitor.sv"])
        with self.assertRaisesRegex(Error, "Async assertion"):
            t.monitor.validate(t.project, files, TIME)
        bad = copy.deepcopy(t.record)
        bad["async_clear"] = 1
        with self.assertRaisesRegex(Error, "Invalid tracker"):
            Tracker(p, bad, timeout=TIME)
        if NATIVE:
            t.certify(timeout=TIME)
            with tempfile.TemporaryDirectory() as temp:
                out = Path(temp) / "result"
                t.save(out)
                with patch("wirewitness.solver.Oracle.sat", side_effect=AssertionError):
                    fresh = Tracker.replay(p, out, timeout=TIME)
                self.assertEqual(t.report(), fresh.report())
                self.assertEqual(t.hardware(), fresh.hardware())
