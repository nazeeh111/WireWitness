"""Reject mismatches between the fixed AXI proof instance and simulated inputs."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from integration.axis_scan.trial import quote, study


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
class TrialQuoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name) / "Icarus quote"
        study.projects(cls.work)
        cls.edges = study.sample(cls.work)
        cls.capture = quote.measure(cls.work)
        cls.first = (ROOT / "theory/firsthit/Lib.antt").read_text()
        cls.count = (ROOT / "theory/readcount/Lib.antt").read_text()

    def test_exact_instance(self):
        queries = quote.binding(self.edges, self.capture, self.first, self.count)
        self.assertEqual([b for _, b in queries], [0, 1, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(quote.distinguish(study.graph(self.edges, "free"), queries), 12)

    def test_declaration_controls(self):
        for which, old, new, marker in (
            (0, "(2,14,3),", "(2,10,3),", "rows"),
            (0, "use-row 10 2 14 3", "use-row 9 2 14 3", "axis-walk"),
            (0, "(g 3 ≡ false)", "(g 3 ≡ true)", "Nine"),
            (1, "direct (get_or trace 13 16)", "direct (get_or trace 12 16)", "readings"),
            (1, "low = drop 6", "low = drop 7", "low"),
            (1, "sticky (drop 5", "sticky (drop 6", "readings"),
        ):
            with self.subTest(old=old):
                sources = [self.first, self.count]
                self.assertIn(old, sources[which])
                sources[which] = sources[which].replace(old, new, 1)
                with self.assertRaisesRegex(ValueError, "differs at " + marker):
                    quote.binding(self.edges, self.capture, *sources)

    def test_wrong_rtl(self):
        # Isolate the changed copy from all other tests and preserve the source.
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "bad"
            study.projects(out)
            dut = out / "axis_register.v"
            original = dut.read_text()
            old = "store_axis_input_to_temp = 1'b1;"
            self.assertEqual(original.count(old), 1)
            dut.write_text(original.replace(old, "store_axis_input_to_temp = 1'b0;"))
            actual = quote.measure(out)
            self.assertEqual((self.capture[9], actual[9]), ((14, 1, 1), (14, 0, 0)))
            with self.assertRaisesRegex(ValueError, "Icarus trace disagrees"):
                quote.binding(self.edges, actual, self.first, self.count)


if __name__ == "__main__":
    unittest.main()
