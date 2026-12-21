"""Keep the actual capture and opposing input stimuli when transfers omit free inputs."""

import copy
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import proof, scan_viewer
from wirewitness.capture import options
from wirewitness.common import Error, Limit
from wirewitness.engine import Project
from wirewitness.hindsight import Sweep
from wirewitness.horizon import Horizon
from wirewitness.scan import Scan, _fills, _project
from wirewitness.scan_transfer import Transfers
from wirewitness.tracking import Tracker


def recording():
    text = """$scope module top $end
$var wire 1 C clk $end
$var wire 1 R rst $end
$var wire 3 B bus [2:0] $end
$var wire 1 A a_ack $end
$upscope $end
$enddefinitions $end
#0
0C
1R
b000 B
0A
#5
1C
"""
    for i, (word, ack) in enumerate(zip(("1x0", "011", "101", "0z1"), "01x0", strict=True), 1):
        text += f"#{10 * i}\n0C\n0R\nb{word} B\n{ack}A\n#{10 * i + 5}\n1C\n"
    return text.encode()


class IndependentCapture(unittest.TestCase):
    @unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
    def test_skipped_reset_data_and_mixed_purchase(self):
        # The first retained state can use any legal reset drive. The
        # recorded zero is on the skipped reset edge, outside the scan.
        project = Project(
            {
                "top": "latched",
                "sources": ["latched.sv"],
                "clock": "clk",
                "reset": {"signal": "rst", "active": 1},
                "event": "offer && !a_ack",
                "start": "reachable",
                "observed": ["bus", "a_ack"],
                "candidates": [{"name": "bundle", "signals": ["offer", "bus[1]"], "cost": 2}],
            },
            {
                "latched.sv": """module latched(input clk, rst, offer, input [2:0] bus, output reg a_ack);
                 always @(posedge clk) a_ack <= rst ? bus[0] : offer;
                 endmodule"""
            },
            seconds=240,
        )
        trace = recording().replace(b"b1x0 B\n0A", b"b1x0 B\n1A")
        cfg = options(project.spec, "top", skip=1, reset="top.rst")
        timelines = []
        for symbolic in (False, True):
            plan = Horizon(project, independent=symbolic)
            self.assertEqual(plan.costs, [2, 0])
            self.assertEqual(len(plan.plant.initial), 2)
            self.assertEqual(len(plan.plant.moves), 4 if symbolic else 32)
            scan = Scan(project, trace, cfg, independent=symbolic, anchor="reset", target=1)
            self.assertIsNone(scan.report()["first_conflict"])
            timelines.append(scan.timeline())
        self.assertEqual(timelines[0], timelines[1])
        # Three independent bits force at least 8 moves. The checked
        # projection still fits in 4. Track remains explicit.
        with patch("wirewitness.plant.MAX_MOVES", 4):
            selected = Horizon(project)
            self.assertEqual(selected.record, plan.record)
            self.assertEqual(Scan(project, trace, cfg, anchor="reset", target=1).record, scan.record)
            with self.assertRaisesRegex(Limit, "at least 8"):
                Tracker(project)

    def test_no_control_pins_and_unique_data_words(self):
        plant = SimpleNamespace(
            states=[0],
            ports=range(16),
            independent=65535,
            moves=[[0, 0, 0, 0, 0], [0, 0, 1, 0, 65536]],
            replacements={i: i for i in range(16)},
            project=lambda mask: ([], [0, 0]),
        )
        physical = [(65535, i) for i in range(9000)]
        table, queries, positions = _project(plant, physical)
        scan = Sweep(Transfers(table), queries, 1, physical=physical, positions=positions)
        self.assertEqual(scan.patterns, physical)
        self.assertEqual(scan.explain(0)["single_reads"], 0)
        self.assertEqual(len(scan.tables.problems), 3)
        self.assertEqual(_fills(plant, physical, len(physical))[-1], [8999, 8999])

    @unittest.skipUnless(
        proof.executable() and shutil.which("yosys") and shutil.which("z3"), "requires EDA and Rattle"
    )
    def test_projected_horizon_preserves_words_advice_and_both_drives(self):
        # Physical taps are [a_ack, bus[0:2], z_req]. Input bits start with bus[0].
        project = Project(
            {
                "top": "receipt",
                "sources": ["receipt.sv"],
                "clock": "clk",
                "reset": {"signal": "rst", "active": 1},
                "event": "z_req",
                "start": "reachable",
                "observed": ["bus", "a_ack"],
                "candidates": [{"name": "request", "signals": ["z_req"], "cost": 5}],
            },
            {
                "receipt.sv": """module receipt(input wire clk, rst, z_req, input wire [2:0] bus, output reg a_ack);
                 always @(posedge clk) a_ack <= rst ? 1'b0 : z_req;
                 endmodule"""
            },
            seconds=240,
        )
        raw = recording()
        cfg = options(project.spec, "top", skip=1, reset="top.rst")
        opts = {"anchor": "reset", "target": 1}
        full = Scan(project, raw, cfg, **opts)
        with tempfile.TemporaryDirectory() as tmp:
            source, out = Path(tmp) / "horizon", Path(tmp) / "result"
            plan = Horizon(project, independent=True)
            plan.certify()
            plan.save(source)
            result = Scan(project, raw, cfg, horizon=source, **opts)
            self.assertEqual(result.record["transfer_pins"], [0, 4])
            self.assertEqual(result.timeline(), full.timeline())
            self.assertEqual(result.report()["focus"], full.report()["focus"])
            self.assertEqual(result.report()["known"], 13)
            self.assertEqual(result.report()["unknown"], 3)
            self.assertEqual([x["pin"] for x in result.record["detail"]["nearest"]], [4, 0])
            result.certify()
            result.save(out)
            replay = Scan.replay(project, raw, cfg, out, **opts)
            self.assertEqual(replay.files(), result.files())
            pair = scan_viewer.case(replay, replay.files())["pair"]
            for side in ("clear", "failure"):
                for i in range(4):
                    row = replay.witness_move(side, i)
                    self.assertIn(row, full.plant.moves)
                    known, word = replay.sweep.patterns[i]
                    self.assertEqual(row[1] & known, word)
                    self.assertEqual(int(pair[side][i][::-1], 2), row[1])
            damaged = copy.deepcopy(result.record)
            damaged["detail"]["fills"][0][1] ^= 1
            with self.assertRaisesRegex(Error, "histories"):
                Scan(project, raw, cfg, record=damaged, **opts)
            # Data freedom does not relax a contradictory control observation.
            bad = Scan(project, raw.replace(b"b1x0 B\n0A", b"b1x0 B\n1A"), cfg, horizon=source, **opts)
            self.assertEqual(bad.report()["first_conflict"], 0)

    @unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
    def test_a_single_zero_row_does_not_prove_joint_freedom(self):
        # Bits 0 and 1 are independently nonconstant but only 00 and 11
        # are legal. Bit 2 controls the next event, bit 3 alone is free.
        src = """module guarded(input clk,rst,input [3:0] bus,output reg q);
            always @(posedge clk) if(rst) q<=0; else q<=bus[2];
        endmodule"""
        p = Project(
            {
                "top": "guarded",
                "sources": ["guarded.sv"],
                "start": "reachable",
                "clock": "clk",
                "reset": {"signal": "rst", "active": 1},
                "event": "q",
                "assume": ["bus[0] == bus[1]"],
                "observed": ["bus"],
                "candidates": [],
            },
            {"guarded.sv": src},
            seconds=300,
        )
        h = Horizon(p, independent=True, lookback="finite", timeout=300)
        tb = h.plant
        self.assertEqual(tb.replacements, {3: 3})
        self.assertEqual(tb.independent, 8)
        self.assertEqual(len(tb.moves), 8)
        self.assertEqual(h.report()["control"]["concrete_moves"], "16")
        self.assertEqual(h.report()["bands"][0]["minimum_history"], 1)
        for key in (True, 0, 1, 3, 4, 12):
            bad = copy.deepcopy(h.record)
            bad["plant"]["independent"] = key
            with self.subTest(mask=key), self.assertRaises(Error):
                Horizon(p, bad)
        for col in (1, 4):
            bad = copy.deepcopy(h.record)
            bad["plant"]["moves"][0][col] |= 8
            with self.assertRaisesRegex(Error, "Nonzero payload"):
                Horizon(p, bad)
        if proof.executable():
            h.certify(timeout=300)
            trace = b"""$scope module top $end
$var wire 1 C clk $end
$var wire 1 R rst $end
$var wire 4 B bus [3:0] $end
$upscope $end
$enddefinitions $end
#0
0C
1R
b0000 B
#5
1C
#10
0C
0R
b1001 B
#15
1C
"""
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "bundle"
                h.save(path)
                settings = options(p.spec, "top", skip=1, reset="top.rst")
                impossible = Scan(p, trace, settings, horizon=path, anchor="reset", timeout=300)
                impossible.certify(timeout=300)
                self.assertEqual(impossible.report()["first_conflict"], 0)
            # Bypass discovery to challenge two distinct native requirements.
            # An incorrect tap identity must fail even on a legal representative.
            right = tb.pin_claim(3, 3)
            wrong = tb.pin_claim(3, 2)
            proof.check([right], [right.advice], timeout=300)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([wrong], [wrong.advice], timeout=300)

            # The zero drive realizes this row, but making bus[2] free also
            # changes the next state. Identity by itself cannot prove lifting.
            def lift():
                src, _, _, _, drive = tb.moves[0]
                net, legal, refs = tb.circuit(src, drive)
                return net.problem(
                    "universal lift", net.inv(net.land(legal, tb.matches(net, refs, 0)))
                )

            proof.check([lift()], [[0]], timeout=300)
            with (
                patch.object(tb, "replacements", {2: 2, 3: 3}),
                self.assertRaisesRegex(Error, "did not close"),
            ):
                proof.check([lift()], [[0]], timeout=300)
