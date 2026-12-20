"""Check LUT functions independently of the graph search and RTL emitter."""

import json
import random
import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from wirewitness import channel_lut as lut
from wirewitness import channel_rtl, proof
from wirewitness.channel import Channel
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.obligations import Network

TIME = 480
ROOT = Path(__file__).resolve().parents[1]
CPU = ROOT / "docs/evidence/channel/requests/bundle/channel.json"
NATIVE = proof.executable()


def gates(n, block, x):
    values = [int(bit) for bit in f"{x:0{n}b}"[::-1]] if n else []
    for pins, mask in block["gates"]:
        address = 0
        for p in reversed(pins):
            address = 2 * address + values[p]
        values.append((mask >> address) & 1)
    result = 0
    for p in reversed(block["outputs"]):
        result = 2 * result + values[p]
    return result


class FactorTests(unittest.TestCase):
    def test_sparse_tables_and_dense_nand_lowering(self):
        # The truth-table interpreter and the NAND lowering have different bit orders.
        rng = random.Random(108)
        for n in range(8):
            for repeat in range(5):
                width = repeat + 1
                rows = [
                    [x, rng.randrange(1 << width)]
                    for x in range(1 << n)
                    if not repeat or not x or rng.randrange(4)
                ]
                pins = list(range(n))
                block = lut.synthesize(n, pins, width, rows, Budget(TIME))
                lut.validate(block, n, pins, width)
                net = Network({f"i{i}": 2 for i in range(n)})
                roots = lut.lower(net, list(range(2, n + 2)), block)
                for x in range(1 << n):
                    bits = [0, 1, *(x >> i & 1 for i in reversed(range(n)))]
                    for a, b in net.gates:
                        bits.append(1 - bits[a] * bits[b])
                    actual = sum(bits[p] << i for i, p in enumerate(reversed(roots)))
                    self.assertEqual(gates(n, block, x), actual)
                    if x in dict(rows):
                        self.assertEqual(dict(rows)[x], actual)

    def test_cpu_block_wiring_and_counts(self):
        model = json.loads(CPU.read_text())
        self.assertEqual(lut.solve(model, Budget(TIME)), model["lut4"])
        summary, problems = lut.check(model)
        self.assertEqual([v["lut4"] for v in summary.values()], [3, 4, 5])
        self.assertEqual([p.seeds.count(2) for p in problems], [5, 5, 8])
        blocks = model["lut4"]
        self.assertEqual(blocks["sender"]["gates"][0], [[0, 1, 2, 3], 0x8001])
        for x, y, e in model["rows"]:
            code = gates(5, blocks["sender"], x)
            self.assertEqual(code, dict(model["encoder"])[x])
            self.assertEqual(gates(5, blocks["receiver"], code * 8 + y), e)
            self.assertEqual(gates(8, blocks["raw"], x * 8 + y), e)
        self.assertEqual(summary["raw"]["depth"], 2)

    def test_lut_boundaries(self):
        def validate(gates, outputs):
            lut.validate({"gates": gates, "outputs": outputs}, 5, [0, 1, 2, 4], 1)

        for gate in (
            [[0, 1], 16],
            [[0, 1], -1],
            [[0, 0], 0],
            [[5], 1],
            [[3], 0],
            [[True], 1],
            [[0], False],
            [[0, 1, 2, 3, 4], 0],
            [["1"], 1],
            [[], 2],
        ):
            with self.subTest(gate=gate), self.assertRaises(Error):
                validate([gate], [5])
        for output in ([], [3], [6], [True], [0]):
            with self.subTest(output=output), self.assertRaises(Error):
                validate([[[0], 1]], output)
        with self.assertRaises(Limit):
            lut.synthesize(9, list(range(9)), 1, [[0, 0]], Budget(TIME))
        with self.assertRaises(Limit):
            lut.synthesize(1, [0], 1, [[0, 0]], Budget(0))

    @unittest.skipUnless(NATIVE, "needs Rattle")
    def test_native_rejects_wrong_masks_even_with_unchanged_width(self):
        model = json.loads(CPU.read_text())
        _, problems = lut.check(model)
        original = proof.check(problems, timeout=TIME)
        self.assertEqual(proof.check(problems, original, timeout=TIME), original)
        for index, block in enumerate(("sender", "receiver", "raw")):
            # Toggle every entry of one driven output, then propose a fresh proof.
            bad = deepcopy(model)
            target = bad["lut4"][block]
            pins, _ = target["gates"][-1]
            target["gates"][-1][1] ^= (1 << (1 << len(pins))) - 1
            _, changed = lut.check(bad)
            with self.subTest(block=block), self.assertRaisesRegex(Error, "did not close"):
                proof.check([changed[index]], timeout=TIME)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "needs Icarus")
    def test_idle_cpu_unknown_data(self):
        # The first active clock of the actual CPU has X-valued address and
        # byte strobes. A packed lookup via a variable part select loses
        # a definite zero on an invalid transfer. Unknown valid data stays X.
        model = json.loads(CPU.read_text())
        rtl = channel_rtl.emit(model)
        sample = """module idle;
        reg [4:0] x;
        reg [2:0] y;
        wire [1:0] code;
        wire [2:0] a,b;
        ww_channel dut(x,y,code,a);
        ww_raw raw(x,y,b);
        initial begin
            x = 5'bxxxxx; y = 3'b0x0; #1;
            if (a !== 0 || b !== 0) $fatal(1, "Idle X");
            x = 5'bx0000; y = 3'b100; #1;
            if (a[2] !== 1'bx || b[2] !== 1'bx) $fatal(1, "Lost X");
            $display("PASS");
        end
        endmodule
        """
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "idle.sv").write_text(rtl["channel.sv"] + rtl["raw.sv"] + sample)
            subprocess.run(
                ["iverilog", "-g2012", "-s", "idle", "-o", "sim", "idle.sv"],
                cwd=tmp,
                timeout=TIME,
                check=True,
            )
            self.assertIn(b"PASS", subprocess.check_output(["vvp", "sim"], cwd=tmp, timeout=TIME))

    @unittest.skipUnless(NATIVE and shutil.which("yosys"), "needs native checker and Yosys")
    def test_replay_binds_both_options_and_uses_no_factoring(self):
        cfg = {"top": "t", "clock": "clk", "sources": ["t.v"], "observed": ["y"], "event": "x[0] && y"}
        p = Project(cfg, {"t.v": "module t(input clk,y,input [1:0] x); endmodule"})
        c = Channel(p, ["x"], min_inputs=True, lut4=True, timeout=TIME)
        c.certify(timeout=TIME)
        self.assertEqual(c.report()["sender_inputs"], ["x[0]"])
        self.assertEqual(c.report()["lut4"]["sender"]["lut4"], 0)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "channel"
            c.save(folder)
            with patch.object(lut, "solve", side_effect=AssertionError("unexpected search")):
                checked = Channel.replay(
                    p, ["x"], [], folder, min_inputs=True, lut4=True, eda=False, timeout=TIME
                )
                self.assertEqual(checked.record, c.record)
            for opts in ({"min_inputs": True}, {"lut4": True}, {}):
                with self.assertRaisesRegex(Error, "changed"):
                    Channel.replay(p, ["x"], [], folder, eda=False, **opts)
        hidden = Channel(p, ["x[1]"], min_inputs=True, lut4=True)
        self.assertTrue(hidden.hidden)
        self.assertIsNone(hidden.report()["lut4"])
        self.assertEqual(hidden.hardware(), {})
        free = Channel(Project({**cfg, "event": "y"}, p.sources), ["x"], min_inputs=True, lut4=True)
        self.assertEqual(free.record["width"], 0)
        self.assertEqual(free.report()["lut4"]["sender"], {"depth": 0, "lut4": 0})
        free.certify(timeout=TIME)
