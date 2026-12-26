"""A shared synchronous word across directly observed pipeline boundaries."""

import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from wirewitness import proof
from wirewitness.common import Error, Limit, ProcessFailure, canonical, execute, tool
from wirewitness.engine import Project, manifest
from wirewitness.pipeline import Pipeline
from wirewitness.qualified_checks import questions
from wirewitness.qualified_rtl import QualifiedRTL
from wirewitness.qualify import Qualification
from wirewitness.spec import load_project
from wirewitness.word_delay import choose

ROOT = Path(__file__).resolve().parents[1]
DENIED = ROOT / "src/wirewitness/examples/denied.json"
YOSYS = shutil.which("yosys")
TOOLS = YOSYS and all(shutil.which(k) for k in ("iverilog", "vvp", "z3"))


def brute(ages, delay):
    """Enumerate counts independently by gap, even submaximal counts."""
    costs = []
    for rows in range(2, delay + 1):
        counts = [range(1 + (b - a) // rows) for a, b in itertools.pairwise((*sorted(ages), delay))]
        for allocation in itertools.product(*counts):
            columns = sum(allocation)
            if 1 <= columns <= (8 if rows <= 256 else 4):
                registers = (
                    2 * (delay - min(ages) - columns * rows) + 2 * columns + (rows - 1).bit_length()
                )
                costs.append((registers, 2 * columns, rows))
    return min(costs, default=None)


class WordLayout(unittest.TestCase):
    def test_gap_counts_and_unavailable_periods(self):
        for subset in range(1, 1 << 9):
            ages = tuple(j for j in reversed(range(9)) if (subset >> j) & 1)
            ref = brute(ages, 8)
            if ref is None:
                with self.assertRaises(Limit):
                    choose(ages, 8)
                continue
            b = choose(ages, 8)
            self.assertEqual((b.stats(0)["register_bits"], b.width, b.depth), ref)
            self.assertEqual(
                [i for j, n in b.blocks for i in range(j, j + n)], list(range(min(ages), 8))
            )
            self.assertTrue(set(ages) <= {8, *[a for a, _ in b.blocks]})
        with self.assertRaisesRegex(Error, "register packing"):
            QualifiedRTL((0,), 5, 1, 3, True)

    def test_three_segments_and_deep_examples(self):
        for ages, d, L, columns, ff in [
            ((7, 3, 4, 0), 7, 3, (0, 4), 2),
            ((127, 31), 127, 96, (31,), 0),
            ((0, 127, 31), 127, 31, (0, 31, 62, 93), 6),
            ((0,), 512, 512, (0,), 0),
        ]:
            r = QualifiedRTL(ages, d, 7, 1, True)
            b = r.bank
            self.assertEqual((b.depth, b.columns, b.history_bits), (L, columns, ff))
            self.assertEqual(r.stats()["data_bits"], 2 * (d - min(ages)))
            self.assertLessEqual(r.stats()["ram_bits"], 4096)
            self.assertEqual(
                r.stats()["register_bits"], ff + b.address + b.width + r.fill.bit_length() + 1
            )


@unittest.skipUnless(YOSYS, "needs Yosys")
class SharedStorage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rtl = QualifiedRTL((7, 3, 4, 0), 7, 2, 1, True)

    def test_storage_wiring(self):
        body = self.rtl.rtl()
        questions(self.rtl, body, 120)
        for before, after in [
            ("memory[cursor] <= incoming;", "memory[cursor] <= {incoming[1:0],incoming[3:2]};"),
            (
                "assign delayed = live ? word : 0;",
                "assign delayed = live ? {word[1:0],word[3:2]} : 0;",
            ),
            ("word <= memory[following];", "word <= ~memory[following];"),
            ("store(.clk(clk), .clear(clear)", "store(.clk(clk), .clear(probe[0])"),
            (
                "cursor <= clear ? 0 : following;",
                "cursor <= clear ? 0 : following; if (clear) memory[0] <= 0;",
            ),
        ]:
            with self.subTest(change=after):
                self.assertEqual(body.count(before), 1)
                with self.assertRaises(Error):
                    questions(self.rtl, body.replace(before, after), 120)

    @unittest.skipUnless(proof.executable(), "needs native Rattle")
    def test_native_address_and_warmup(self):
        rtl = self.rtl
        text = rtl.rtl()
        proof.check(questions(rtl, text, 120))
        for before, after in [
            ("word <= memory[following];", "word <= memory[cursor];"),
            ("cursor == 2'd2", "cursor == 2'd1"),
            ("phase >= 4'd3", "phase >= 4'd2"),
            ("cursor <= clear ? 0 : following;", "cursor <= clear ? 1 : following;"),
        ]:
            with self.subTest(change=after):
                self.assertEqual(text.count(before), 1)
                damaged = questions(rtl, text.replace(before, after), 120)
                with self.assertRaisesRegex(Error, "Rattle did not close"):
                    proof.check(damaged)

    def test_two_frame_faults(self):
        with tempfile.TemporaryDirectory() as wd:
            path = Path(wd)
            for key, s in self.rtl.files().items():
                (path / key).write_text(s)
            body = self.rtl.rtl()
            for before, after in [
                ("word <= memory[following];", "word <= memory[cursor];"),
                ("phase >= 4'd3", "phase >= 4'd2"),
                ("memory[cursor] <= incoming;", "memory[cursor] <= {incoming[1:0],incoming[3:2]};"),
                ("if (clear) history <= 0;", "if (clear) history <= '1;"),
            ]:
                with self.subTest(change=after):
                    self.assertEqual(body.count(before), 1)
                    (path / "monitor.sv").write_text(body.replace(before, after))
                    with self.assertRaisesRegex(ProcessFailure, "proof did fail"):
                        execute([tool("yosys"), "-Q", "-s", "step.ys"], cwd=path, timeout=150)

    @unittest.skipUnless(TOOLS, "needs Icarus")
    def test_repeated_clear_and_wrap(self):
        for ages, d, h in [((2, 0), 2, 0), ((7, 3, 4, 0), 7, 2), ((0, 5, 9), 13, 4)]:
            with self.subTest(ages=ages):
                r = QualifiedRTL(ages, d, h, 1, True)
                self.assertEqual(r.validate(r.files(), 180)["yosys_step_checks"], 2)


@unittest.skipUnless(TOOLS and proof.executable(), "needs native Rattle, Yosys, Icarus and Z3")
class WordReplay(unittest.TestCase):
    def test_archive_named_plan_and_rehash(self):
        project = Project(*load_project(DENIED))
        curve = Pipeline(project, delay=5, history=2, erasures=1)
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            curve.certify()
            curve.save(wd / "curve")
            path = wd / "ram"
            command = [ROOT / "ww", "qualify", DENIED, "--json"]
            made = json.loads(
                execute(
                    [
                        *command,
                        "--from-allocation",
                        wd / "curve",
                        "--plan",
                        "b4",
                        "--delay-ram",
                        "--synth",
                        "-o",
                        path,
                    ],
                    timeout=420,
                )
            )
            self.assertEqual(made["mapping"]["ram"], 1)
            self.assertEqual(made["monitor"]["column_ages"], [2])
            self.assertEqual(
                json.loads(execute([*command, "--replay", path], timeout=300)),
                {**made, "mapping": None},
            )
            files = {f.name: f.read_bytes() for f in path.iterdir() if f.name != "manifest.json"}
            record = json.loads(files["qualification.json"])
            record["blocks"][0][1] += 1
            files["qualification.json"] = canonical(record)
            (path / "qualification.json").write_bytes(files["qualification.json"])
            (path / "manifest.json").write_bytes(canonical(manifest(project.binding, files)))
            with self.assertRaisesRegex(Error, "Changed qualification schedule"):
                Qualification.replay(project, path, eda=False)


if __name__ == "__main__":
    unittest.main()
