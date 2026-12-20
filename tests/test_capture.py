"""Digital VCD ingestion, pre-edge semantics and independently replayed diagnoses."""

import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness import proof
from wirewitness.capture import header, options, resolve, sample
from wirewitness.common import Budget, Error, execute, tool
from wirewitness.diagnosis import Diagnosis, reconstruct
from wirewitness.engine import Project, verify_bundle, write_files

TIME = 300
RTL = """module dut(input clk,rst,input [2:4] d,output bad,output reg ack);
assign bad=d[2] && !d[4];
always @(posedge clk) if (rst) ack <= 0; else ack <= bad;
endmodule"""
CFG = {
    "top": "dut",
    "clock": "clk",
    "reset": {"signal": "rst", "active": 1},
    "sources": ["c.sv"],
    "observed": ["d"],
    "event": "bad",
}

HEADER = """$timescale 1ns $end
$scope module sim $end
$var wire 1 c clk $end
$var wire 1 r reset $end
$var wire 1 f fail $end
$var reg 3 % data [2:4] $end
$var wire 3 % copy [2:4] $end
$upscope $end
$enddefinitions $end
#0
$dumpvars
0c
1r
0f
b0 %
$end
#5
1c
#10
0c
0r
"""


def dump(data="100", bad="1"):
    return (HEADER + f"b{data} %\n{bad}f\n#15\nb0 %\n#15\n1c\n0f\n#20\n0c\n").encode()


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class CaptureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {"c.sv": RTL}
        cls.design = Project(CFG, cls.sources, seconds=TIME).design

    def setUp(self):
        self.p = Project(CFG, self.sources, design=self.design)
        self.settings = options(
            self.p.spec, clock="sim.clk", skip=1, mapping={"d": "sim.data"}, reset="sim.reset"
        )

    def test_time_alignment_indexing_and_unknown_extension(self):
        c = sample(self.p.window, dump(), self.settings)
        self.assertEqual(c.times, [15])
        self.assertEqual(
            {x.signal: x.value for x in c.facts}, {"d[2]": True, "d[3]": False, "d[4]": False}
        )
        self.assertEqual(sample(self.p.window, dump("x0"), self.settings).unknown, 2)
        self.assertEqual(sample(self.p.window, dump("z"), self.settings).unknown, 3)
        scalar = {**self.settings, "map": {"d[2]": "sim.copy[2]"}}
        self.assertTrue(sample(self.p.window, dump(), scalar).facts[0].value)
        self.assertFalse(sample(self.p.window, dump("1"), scalar).facts[0].value)

    def test_vcd_sources_cannot_be_reused_for_distinct_rtl_wires(self):
        # 'data' and 'copy' have the very same VCD identifier.
        for duplicate in ("sim.data[2]", "sim.copy[2]"):
            with self.subTest(duplicate=duplicate), self.assertRaisesRegex(Error, "distinct RTL"):
                sample(
                    self.p.window,
                    dump(),
                    {**self.settings, "map": {"d": "sim.data", "bad": duplicate}},
                )
        valid = {**self.settings, "map": {"d[2]": "sim.data[2]", "d[4]": "sim.copy[4]"}}
        values = sample(self.p.window, dump(), valid)
        self.assertEqual([v.value for v in values.facts], [True, False])

    def test_events_are_not_levels_even_through_vcd_aliases(self):
        raw = dump().replace(b"wire 1 f fail", b"event 1 f fail $end\n$var wire 1 f other")
        self.assertEqual(sample(self.p.window, raw, self.settings).times, [15])
        for event in ("sim.fail", "sim.other"):
            for override in ({"map": {"bad": event}}, {"clock": event}, {"reset": event}):
                with self.subTest(override=override), self.assertRaisesRegex(Error, "event"):
                    sample(self.p.window, raw, {**self.settings, **override})

    def test_vcd_bit_aliases_are_compared_by_identifier_and_position(self):
        definitions = r"""$var wire 1 k flag $end
        $var wire 1 k \flag[0] $end
        $var wire 1 k \flag[0] $end
        $var wire 1 q \flag[3] $end
        $var wire 1 n \only[0] $end
        $enddefinitions $end"""
        names, _ = header(iter(definitions.split()))
        self.assertEqual(resolve(names, "flag[0]"), [("k", 0)])
        self.assertEqual(resolve(names, "flag[3]"), [("q", 0)])
        self.assertEqual(resolve(names, "only[0]"), [("n", 0)])
        other, _ = header(iter(definitions.replace("1 k flag", "1 u flag").split()))
        with self.assertRaisesRegex(Error, "Map the whole vector"):
            resolve(other, "flag[0]")
        with self.assertRaisesRegex(Error, "Ambiguous VCD name"):
            header(iter(definitions.replace("1 k", "1 u", 2).split()))

    def test_exported_bit_names_round_trip_and_legacy_output_is_checked(self):
        source = """module dut(input clk, input [2:4] d);
            (* keep *) wire [1:0] ww_event = {d[3], d[4]};
        endmodule"""
        cfg = {
            "top": "dut",
            "clock": "clk",
            "sources": ["c.sv"],
            "event": "d[2] && !ww_event[0]",
            "observed": ["d[2]", "ww_event[0]"],
        }
        p = Project(cfg, {"c.sv": source}, seconds=TIME)
        result = p.search(Budget(TIME))
        settings = options(p.spec, "WireWitness.sample_bad", "WireWitness.clk")
        for side, value in (("bad", True), ("clear", False)):
            settings["map"] = {k: f"WireWitness.sample_{side}.{k}" for k in p.spec.observed}
            facts = sample(p.window, result.files()["witnesses.vcd"], settings).facts
            bits = {f.signal: f.value for f in facts}
            self.assertEqual(bits["d[2]"] and not bits["ww_event[0]"], value)
        if proof.executable():
            result.certify(timeout=TIME)
            old = result.files(legacy_vcd=True)
            old["report.html"] = result.render(old)
            with self.assertRaisesRegex(Error, "Ambiguous VCD name"):
                sample(p.window, old["witnesses.vcd"], settings)
            with tempfile.TemporaryDirectory() as td:
                original, changed = Path(td) / "old", Path(td) / "changed"
                write_files(original, p.binding, old)
                verify_bundle(p, original, eda=False, timeout=TIME)
                old["witnesses.vcd"] += b"\n"
                write_files(changed, p.binding, old)
                with self.assertRaisesRegex(Error, "Regenerated witnesses.vcd"):
                    verify_bundle(p, changed, eda=False, timeout=TIME)

    def test_reject_bad_edges_and_metadata(self):
        for payload, settings in [
            (dump(), {"skip": 2}),
            (dump(), {"skip": 0}),
            (dump(), {"clock": "sim.data"}),
            (dump(), {"map": {"d": "sim.data[2]"}}),
            (dump(), {"map": {"d": "missing"}}),
            (dump().replace(b"#15\n1c", b"#15\n0c\n1c"), {}),
            (dump().replace(b"#15\n1c", b"#15\nxc\n1c"), {}),
            (dump().replace(b"#15", b"#7"), {}),
            (dump().replace(b"$enddefinitions", b"$unknown"), {}),
            (dump().replace(b"$dumpvars", b"$dumpoff"), {}),
            (b"", {}),
        ]:
            with self.subTest(settings=settings), self.assertRaises(Error):
                sample(self.p.window, payload, {**self.settings, **settings})

    def test_classes_and_irredundancy(self):
        batch = []
        for payload, extra, expect, n in [
            (dump(), {}, "failure", 2),
            (dump("001"), {}, "clear", 1),
            (dump("x00"), {}, "ambiguous", 0),
            (dump("z"), {}, "ambiguous", 0),
            (dump("000"), {"map": {"d": "sim.data", "bad": "sim.fail"}}, "inconsistent", 2),
        ]:
            with self.subTest(expect=expect):
                p = Project(CFG, self.sources, design=self.design)
                result = Diagnosis(p, payload, {**self.settings, **extra}, timeout=TIME)
                self.assertEqual(result.status, expect)
                self.assertEqual(len(result.report()["reason"]), n)
                self.assertEqual(len(result.record["without"]), n)
                batch.extend(result.problems)
                if n:
                    with self.assertRaises(Error):
                        reconstruct(p.window, result.capture, {**result.record, "without": []})
        if proof.executable():
            trees = proof.check(batch, timeout=TIME)
            self.assertEqual(trees, proof.check(batch, trees, timeout=TIME))

    @unittest.skipUnless(proof.executable(), "requires native checker")
    def test_replay_binds_raw_vcd_and_sampling(self):
        d = Diagnosis(self.p, dump(), self.settings, timeout=TIME)
        d.certify(TIME)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "capture"
            d.save(out)
            self.assertEqual(
                Diagnosis.replay(self.p, dump(), self.settings, out, TIME).report(), d.report()
            )
            with self.assertRaisesRegex(Error, "changed"):
                Diagnosis.replay(self.p, dump("000"), self.settings, out, TIME)
            with self.assertRaisesRegex(Error, "mapping"):
                Diagnosis.replay(
                    self.p, dump(), {**self.settings, "map": {"d": "sim.copy"}}, out, TIME
                )

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_icarus_real_dump(self):
        tb = r"""module sim;
reg clk,rst;reg [2:4] d;
wire bad,ack;
dut circuit(clk,rst,d,bad,ack);
for (genvar i=0; i<1; i=i+1) begin : lane
  wire [2:4] data = d;
  wire \data[2] = !data[2];
end
initial begin
  $dumpfile("s.vcd");$dumpvars(0,sim);
  clk=0;rst=1;d=3'b000;
  #5 clk=1; #5 clk=0; rst=0; d=3'b100;
  #5 clk=1; #5 clk=0; d=0;
  #5 clk=1; #5 $finish;
end
endmodule"""
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            (wd / "sim.sv").write_text(RTL + "\n" + tb)
            execute([tool("iverilog"), "-g2012", "-s", "sim", "sim.sv"], cwd=wd)
            execute([tool("vvp"), "a.out"], cwd=wd)
            data = (wd / "s.vcd").read_bytes()
        path = "sim.lane[0].data"
        vector = options(self.p.spec, "sim", skip=1, mapping={"d": path}, reset="sim.rst")
        values = sample(self.p.window, data, vector).facts
        self.assertEqual(
            {f.signal: f.value for f in values}, {"d[2]": True, "d[3]": False, "d[4]": False}
        )
        scalar = {**vector, "map": {"d[2]": path + "[2]"}}
        with self.assertRaisesRegex(Error, "Ambiguous VCD name"):
            sample(self.p.window, data, scalar)
        p = Project(
            {**CFG, "start": "reset", "delay": 1, "observed": ["ack"]},
            self.sources,
            design=self.design,
        )
        settings = options(p.spec, "sim", skip=1, reset="sim.rst")
        result = Diagnosis(p, data, settings, timeout=TIME)
        self.assertEqual(result.status, "failure")
        self.assertEqual(result.capture.times, [15, 25])
        self.assertEqual(result.report()["reason"], [{"signal": "ack", "cycle": 1, "value": 1}])
        if proof.executable():
            result.certify(TIME)


if __name__ == "__main__":
    unittest.main()
