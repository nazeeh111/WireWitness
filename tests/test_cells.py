"""Check the cell quotation boundary and its negative controls without invoking an external tool."""

import sys
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_cells as cells


def fixture():
    """Exercise the log parser with the binary reader. Replay obtains rows from Icarus."""
    tables = {k: cells.binary(k, pins) for k, pins in cells.CELLS.items()}
    lines = []
    for i, xs in enumerate(product((False, True), repeat=3)):
        outputs = [tables[k][xs[: len(pins)]] for k, pins in cells.CELLS.items()]
        lines.append(f"{i:03b} " + "".join(str(int(x)) for x in outputs))
    return lines


class CellTests(unittest.TestCase):
    def test_total_claims(self):
        text, names = cells.source("\n".join(fixture()))
        self.assertEqual(len(set(names)), 24)
        for kind, pins in cells.CELLS.items():
            for prefix, radix in (("binary", 2), ("packed", 4)):
                name = prefix + "-" + kind[2:-1]
                self.assertIn(name, names)
                self.assertEqual(text.count(f"\n{name} "), radix ** len(pins))
                self.assertEqual(text.count(f"\n{name}-table "), radix ** len(pins))
        self.assertIn("packed-MUX-table lo hi xlo = (false, true)", text)
        self.assertIn("packed-MUX-table hi hi xlo = (true, false)", text)
        self.assertIn("packed-AND-table xlo xlo = (false, true)", text)
        self.assertIn("packed-ANDNOT-table hi lo = (true, false)", text)

    def test_invalid_simulation(self):
        rows = fixture()
        for changed in (
            rows[0],
            rows[1][:-1],
            rows[1] + "0",
            rows[1][:-1] + "x",
            "001 1" + rows[1][5:],
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                cells.observations("\n".join([rows[0], changed, *rows[2:]]))
        for bad in (rows[:-1], rows + rows[:1]):
            with self.assertRaises(ValueError):
                cells.observations("\n".join(bad))
        rows[1] = rows[1][:-1] + str(1 - int(rows[1][-1]))
        with self.assertRaisesRegex(ValueError, "Binary transfer mismatch"):
            cells.source("\n".join(rows))

    def test_bad_transfers(self):
        rows = cells.binary("$_MUX_", "ABS")
        original = cells.lift

        def missed_flag(graph, kind, *args):
            value, _ = original(graph, kind, *args)
            return value, cells.FALSE

        def bad_constant(graph, kind, *args):
            value, flag = original(graph, kind, *args)
            return (value, flag) if graph.names else (-value, flag)

        for broken, reason in ((missed_flag, "Completion"), (bad_constant, "Constant transfer")):
            with (
                patch.object(cells, "lift", broken),
                self.assertRaisesRegex(ValueError, reason + " mismatch"),
            ):
                cells.lifted("$_MUX_", "ABS", rows)

    def test_changed_pin_order(self):
        with (
            patch.dict(cells.PRIMS, {"$_MUX_": "BAS"}),
            self.assertRaisesRegex(ValueError, "pin order"),
        ):
            cells.source("")
