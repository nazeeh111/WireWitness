"""Exercise recurrence extraction without signal names or an external solver."""

import unittest
from copy import deepcopy
from itertools import product
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

from wirewitness import recurrence
from wirewitness.common import Error, execute


def example(n, operations, ring=False):
    """An abstract queue with overlapping requests, or modular displacements."""
    table = []
    for q in range(n):
        row = []
        for word, op in enumerate(operations):
            new = q
            if op == "0":
                new = 0
            elif ring:
                new = (q + (op == "+") - (op == "-")) % n
            else:
                if op in "+B" and q < n - 1:
                    new += 1
                if op in "-B" and q > 0:
                    new -= 1
            alarm = int((op in "+B" and q == n - 1) or (op in "-B" and q == 0))
            row.append([word, alarm, new])
        table.append(row)
    return {"support": [[q] for q in range(n)], "table": table}


def mismatches(question):
    """Bit-parallel evaluation of the generated query on every input. Host check only."""
    k = len(question.seeds) - 2
    full = (1 << (1 << k)) - 1
    values = [0, full]
    for j in range(k):
        stride = 1 << j
        values.append((full // ((1 << (2 * stride)) - 1)) * (((1 << stride) - 1) << stride))
    for a, b in question.gates:
        values.append(full ^ (values[a] & values[b]))
    return values[question.root].bit_count()


class RecurrenceTests(unittest.TestCase):
    def check_model(self, machine, pins):
        proposal = recurrence.discover(machine["table"], pins)
        self.assertIsNotNone(proposal)
        order, record = proposal
        ranked = recurrence.ordered(machine, order)
        problem = recurrence.problem(ranked["table"], pins, record)
        self.assertEqual(mismatches(problem), 0)
        return ranked, record

    def test_relabel_and_independent_directions(self):
        m = example(9, ".-+B")
        swapped = recurrence.ordered(m, [0, 7, 5, 3, 1, 8, 2, 6, 4])
        ranked, record = self.check_model(swapped, 2)
        self.assertEqual(ranked, m)
        self.assertEqual(
            record, {"up": 12, "down": 10, "wrap": False, "wipe": 0, "bands": [[0, 0, 10], [8, 8, 12]]}
        )
        for key in ("up", "down", "wipe", "bands"):
            wrong = deepcopy(record)
            if key == "bands":
                wrong[key][0][2] ^= 1
            else:
                wrong[key] ^= 1
            self.assertGreater(mismatches(recurrence.problem(m["table"], 2, wrong)), 0)

    def test_command_words_are_not_hardware_clear(self):
        # The same physical pin may reset the count and legitimately raise an event.
        m = example(11, "+0-.")
        m["table"][8][1][1] = 1
        _, record = self.check_model(m, 2)
        self.assertEqual(record["wipe"], 2)
        self.assertIn([8, 8, 2], record["bands"])

    def test_wrapping_overflow_and_probe_reencoding(self):
        for words in (".+", "+.", "0+", ".+.++0+.", ".+00+0+.++0++0+."):
            machine = example(16, words, ring=True)
            _, record = self.check_model(machine, len(words).bit_length() - 1)
            self.assertTrue(recurrence.overflow(15, record))
            renamed = recurrence.ordered(machine, [0, *range(15, 0, -1)])
            ranked, candidate = self.check_model(renamed, len(words).bit_length() - 1)
            self.assertEqual((ranked, candidate), (machine, record))
        self.check_model(example(8, "+-.0", ring=True), 2)

    def test_shape_and_limits(self):
        original = example(9, ".-+B")["table"]
        row = deepcopy(original)
        row[4].pop()
        self.assertIsNone(recurrence.discover(row, 2))
        row = deepcopy(original)
        row[4][1][2] = 4  # Same path, wrong operation inside it.
        self.assertIsNone(recurrence.discover(row, 2))
        row = deepcopy(original)
        row[0][1][2] = 6
        self.assertIsNone(recurrence.discover(row, 2))
        self.assertIsNone(recurrence.discover(original, 5))
        row = deepcopy(original)
        row[0][0][2] = 9
        self.assertIsNone(recurrence.discover(row, 2))
        row = deepcopy(original)
        for i, entries in enumerate(row):
            entries[0][1] = i % 2
        self.assertIsNone(recurrence.discover(row, 2))
        _, record = recurrence.discover(original, 2)
        for patch in (
            {"up": 16},
            {"wrap": True},
            {"up": True},
            {"extra": 0},
            {"bands": [[2, 9, 1]]},
            {"bands": [[2, 4, 1], [4, 7, 2]]},
        ):
            with self.assertRaises(Error):
                recurrence.problem(original, 2, {**record, **patch})

    def test_every_four_word_command_assignment(self):
        counters = 0
        for n in (3, 4, 5, 9, 11):
            for words in product(".+-B0", repeat=4):
                if "+" in words:
                    self.check_model(example(n, words), 2)
                    counters += 1
        for n in (4, 8, 16):
            for words in product(".+-0", repeat=4):
                if "+" in words or "-" in words:
                    self.check_model(example(n, words, True), 2)
                    counters += 1
        self.assertEqual(counters, 2565)

    @unittest.skipUnless(which("iverilog") and which("vvp"), "requires Icarus Verilog")
    def test_all_physical_memory_codes(self):
        for n, words, wrap in (
            (3, "+-", False),
            (9, ".-+B", False),
            (11, "+.0-.-+B", False),
            (8, "+-.0", True),
            (16, ".+00+0+.++0++0+.", True),
        ):
            pins = len(words).bit_length() - 1
            sample = example(n, words, wrap)
            if n == 11:
                # Force a nontrivial interior event range and a count reset that raises an event.
                for q in range(4, 8):
                    sample["table"][q][2][1] = 1
            model, desc = self.check_model(sample, pins)
            m = (n - 1).bit_length()
            table = model["table"]
            rules = [
                f"{(i << pins) + x}: {{event_bit,next_state}} = {m + 1}'d{(y << m) + d};"
                for i, row in enumerate(table)
                for x, y, d in row
            ]
            code = [
                f"module dut(input wire clk, clear, input wire [{pins - 1}:0] probe,",
                "output wire valid, alarm, output reg sticky);",
                *recurrence.body(table, pins, desc),
                "endmodule",
                "module check;",
                "reg clk=0, clear=1, event_bit, latched;",
                f"reg [{pins - 1}:0] probe;",
                f"reg [{m - 1}:0] next_state;",
                "wire valid, alarm, sticky;",
                "dut d(.*); integer i;",
                "initial begin",
                "#1; clk=1; #1; clk=0;",
                'if (valid!==0 || alarm!==0 || d.ww_memory!==0 || sticky!==0) $fatal(1,"clear");',
                f"for(i=0; i<{1 << (m + pins + 2)}; i=i+1) begin",
                "{d.ww_memory,probe,clear,d.sticky}=i; #1;",
                "case ({d.ww_memory,probe})",
                *rules,
                "default: {event_bit,next_state}=0;",
                "endcase",
                'if (valid!==!clear || alarm!==(!clear && event_bit)) $fatal(1,"output %0d",i);',
                "latched=!clear && (sticky || event_bit);",
                "clk=1; #1; clk=0;",
                'if (d.ww_memory!==(clear ? 0 : next_state) || sticky!==latched) $fatal(1,"update %0d",i);',
                "end",
                '$display("ALL CODES PASS"); $finish;',
                "end endmodule",
            ]
            with (
                self.subTest(states=n, words=words),
                TemporaryDirectory(prefix="ww-arithmetic-") as wd,
            ):
                (Path(wd) / "test.sv").write_text("\n".join(code) + "\n")
                execute(
                    ["iverilog", "-g2012", "-s", "check", "-o", "sim", "test.sv"], cwd=wd, timeout=180
                )
                self.assertIn("ALL CODES PASS", execute(["vvp", "sim"], cwd=wd, timeout=180))
