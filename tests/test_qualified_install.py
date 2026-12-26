"""Install the same qualified reporter on original and flattened RTL."""

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wirewitness.attachment import check_attachment, source_attachment
from wirewitness.common import Error
from wirewitness.engine import Project
from wirewitness.hardware import exposed, instrumented
from wirewitness.pipeline import Pipeline
from wirewitness.qualified_rtl import QualifiedRTL
from wirewitness.spec import load_project
from wirewitness.validation import check_preservation, simulate

PROJECT = Path(__file__).resolve().parents[1] / "src/wirewitness/examples/denied.json"
MODE = {"masked": True, "qualified": True}
BENCH = """
module tb;
    reg clk = 0, reset, request, accept;
    reg [1:0] present;
    wire lost;
    wire [2:0] stages;
    wire [3:0] original, flat, answer_a, answer_f;
    denied reference_dut(clk, reset, request, accept, lost, stages);
    ww_attached a(clk, reset, request, accept, original[3], original[2:0], present,
                  answer_a[3], answer_a[2], answer_a[1], answer_a[0]);
    ww_instrumented f(clk, reset, request, accept, flat[3], flat[2:0], present,
                      answer_f[3], answer_f[2], answer_f[1], answer_f[0]);
    integer t;
    reg [3:0] expected;
    initial begin
        for (t=-1; t<15; t=t+1) begin
            reset = t == -1;
            request = t == 3 || t == 4 || t == 5 || t == 7;
            accept = t == 4;
            // Lose launch 3 at ages 1 and 2. Launches 5 and 7 each keep one copy.
            present = t == 4 || t == 6 ? 2'b10 : t == 5 || t == 9 ? 2'b01 : 2'b11;
            expected = {t >= 7, t >= 7 && t != 8, t == 10 || t == 12, t >= 11};
            #1;
            if (t >= 0 && (original !== {lost, stages} || flat !== {lost, stages} ||
                          answer_a !== expected || answer_f !== expected))
                $fatal(1, "Installed outputs at %0d", t);
            clk=1; #1; clk=0;
        end
        $display("QUALIFIED INSTALL PASS");
        $finish;
    end
endmodule
"""


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class QualifiedInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = cls.project = Project(*load_project(PROJECT))
        curve = Pipeline(p, delay=5, history=2, erasures=1)
        t = cls.tail = next(pt.tail for pt in curve.points if pt.name == "b4")
        cls.body = QualifiedRTL((1, 2), 5, 2, 3).rtl()
        cls.source = source_attachment(p.circuit, t.pins, **MODE)
        cls.flat = instrumented(p.window, t, **MODE)
        cls.taps = exposed(p.circuit, t.pins)["modules"]["ww_exposed"]["ports"]["ww_taps"]

    def check(self, wrapper, flat, *, body=None, **mode):
        p = self.project
        body = body or self.body
        if not flat:
            return check_attachment(p.circuit, self.tail.pins, p.sources, body, wrapper, **mode)
        with TemporaryDirectory() as wd:
            job = Path(wd)
            (job / "monitor.sv").write_text(body)
            (job / "instrumented.sv").write_text(wrapper)
            return check_preservation(job, p.circuit, "monitor.sv", 120, self.taps, **mode)

    def test_preserves_ports_and_state(self):
        self.assertEqual(self.check(self.source, False, **MODE), {"dut_ports": 6, "pin_bits": 2})
        self.assertEqual(
            self.check(self.flat, True, **MODE),
            {"dut_output_bits": 4, "state_bits": 3, "tap_bus_bits": 2},
        )

    def test_requires_presence(self):
        with self.assertRaisesRegex(Error, "presence"):
            source_attachment(self.project.circuit, self.tail.pins, qualified=True)
        with self.assertRaisesRegex(Error, "presence"):
            instrumented(self.project.window, self.tail, qualified=True)
        for flat, wrapper in [(False, self.source), (True, self.flat)]:
            with self.subTest(flat=flat):
                with self.assertRaisesRegex(Error, "presence"):
                    self.check(wrapper, flat, qualified=True)
                with self.assertRaisesRegex(Error, "interface|shape"):
                    self.check(wrapper, flat, masked=True)

    def test_independent_wiring_checks(self):
        for flat, wrapper in [(False, self.source), (True, self.flat)]:
            mutations = {
                "swapped": wrapper.replace(".valid(ww_valid)", ".valid(ww_known)").replace(
                    ".known(ww_known)", ".known(ww_valid)"
                ),
                "alias": wrapper.replace(".known(ww_known)", ".known()").replace(
                    "output wire ww_known", "output wire ww_known = ww_valid"
                ),
                "reversed mask": wrapper.replace(
                    ".present(ww_present)", ".present({ww_present[0], ww_present[1]})"
                ),
                "extra": wrapper.replace(
                    "output wire ww_known", "output wire ww_known, input wire more"
                ),
            }
            for label, changed in mutations.items():
                with self.subTest(flat=flat, change=label):
                    self.assertNotEqual(changed, wrapper)
                    with self.assertRaisesRegex(Error, "wiring|[Aa]liased|interface|shape"):
                        self.check(changed, flat, **MODE)
            with self.subTest(flat=flat, change="monitor bus direction"):
                wrong = self.body.replace("[1:0] probe", "[0:1] probe")
                with self.assertRaisesRegex(Error, "Qualified monitor ports"):
                    self.check(wrapper, flat, body=wrong, **MODE)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_missing_failed_request(self):
        files = {
            **self.project.sources,
            "monitor.sv": self.body,
            "attached.sv": self.source,
            "instrumented.sv": self.flat,
            "tb.sv": BENCH,
        }
        with TemporaryDirectory() as wd:
            job = Path(wd)
            for path, body in files.items():
                (job / path).write_text(body)
            simulate(job, "tb", list(files), "QUALIFIED INSTALL PASS", 120)
