"""Cross-check the issued AXI command proof at the ZIP, Boolean and HDL boundaries."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import check_issued as issued

from integration.axis_scan.trial import quote
from wirewitness.common import Error


def observe(calls, raw=None, sticky=None):
    """An independent truth-table oracle. Each response is the OR of a word set."""
    history = 0
    queries = []
    for edge, row in enumerate(calls.splitlines(), 1):
        head, *args = row.removesuffix(b");").split(b", ")
        if head.strip() != f"ww_tick({edge}".encode():
            raise ValueError(f"Wrong index at edge {edge}")
        reset, _, word, hit, level, direct, settled = [int(v.split(b"'b")[1], 2) for v in args]
        if reset:
            history = 0
            continue
        history |= 1 << word
        if raw is not None:
            direct = edge in raw
        if sticky is not None:
            settled = edge in sticky
        if direct:
            queries.append((1 << word, hit))
        if settled:
            queries.append((history, level))
    if len(queries) != 9:
        raise ValueError("Changed reading count")
    return [
        candidate
        for candidate in range(1 << 16)
        if all(bool(candidate & mask) == response for mask, response in queries)
    ]


def relocate(calls):
    """Move only the raw read from 7 to 10. Keep every drive and expected bit."""
    rows = calls.splitlines(keepends=True)
    for edge, before, after in ((7, b"1'b1", b"1'b0"), (10, b"1'b0", b"1'b1")):
        parts = rows[edge - 1].split(b", ")
        if parts[-2] != before:
            raise ValueError("Unexpected initial raw mask")
        parts[-2] = after
        rows[edge - 1] = b", ".join(parts)
    return b"".join(rows)


class IssuedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = issued.PAGE.read_bytes()
        cls.files, cls.zip_hash = issued.archived(cls.page)
        cls.bench = cls.files["trial.sv"]
        cls.calls = issued.block(cls.bench)
        cls.moved = relocate(cls.calls)

    def test_download_bound_to_receipt(self):
        record = json.loads((ROOT / "docs/evidence/antt.json").read_bytes())
        proof = record["libraries"]["issued"]
        self.assertEqual(issued.verify(), proof["download"])
        lines = json.loads(issued.LITERAL.read_text().split("block = ", 1)[1])
        self.assertEqual(self.calls.splitlines(keepends=True), list(map(bytes, lines)))
        self.assertEqual(len(lines), 21)

    def test_unquoted_wrapper_cannot_change(self):
        for old, new in ((b"ww_all || ww_raw", b"ww_all && ww_raw"), (b"reads=9", b"reads=8")):
            with self.subTest(old=old), self.assertRaisesRegex(Error, "wrapper"):
                issued.block(self.bench.replace(old, new))

    def test_wrong_inputs(self):
        with self.assertRaisesRegex(Error, "single experiment"):
            issued.archived(self.page + b'id="experiment">')
        with tempfile.NamedTemporaryFile() as tmp:
            path = Path(tmp.name)
            path.write_bytes(issued.literal(self.moved))
            with self.assertRaisesRegex(Error, "byte literals"):
                issued.verify(quote=path)
            path.write_bytes(self.bench.replace(self.calls, self.moved))
            with self.assertRaisesRegex(Error, "Supplied testbench"):
                issued.verify(bench=path)
            path.write_bytes(self.bench)
            self.assertEqual(issued.verify(bench=path)["zip_sha256"], self.zip_hash)

    def test_same_cost_different_answers(self):
        self.assertEqual(observe(self.calls), [1 << 14])
        self.assertEqual(observe(self.moved), [1 << 14, (1 << 14) | (1 << 10)])
        self.assertEqual(len(observe(self.calls, quote.RAW, quote.STICKY)), 255)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_extra_alarm_on_real_download(self):
        # Dropping the input-ready conjunct accepts both 1010 and 1110.
        original = self.files["monitor.sv"]
        mutant = original.replace(b"wire gate_7 = probe[2] & gate_6;", b"wire gate_7 = gate_6;")
        self.assertNotEqual(original, mutant)
        with ExitStack() as stack:
            dut, mon, tb, out = [
                stack.enter_context(tempfile.NamedTemporaryFile(suffix=ext)).name
                for ext in (".sv", ".sv", ".sv", ".vvp")
            ]
            Path(dut).write_bytes(self.files["instrumented.sv"])
            for moved, extra, full in product((False, True), repeat=3):
                with self.subTest(moved=moved, extra=extra, full=full):
                    Path(tb).write_bytes(
                        self.bench.replace(self.calls, self.moved) if moved else self.bench
                    )
                    Path(mon).write_bytes(mutant if extra else original)
                    flags = ["-DWW_REFERENCE"] if full else []
                    subprocess.run(
                        ["iverilog", "-g2012", "-s", "ww_trial", *flags, "-o", out, dut, mon, tb],
                        check=True,
                        timeout=45,
                    )
                    run = subprocess.run(
                        ["vvp", out],
                        text=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        timeout=45,
                        check=False,
                    )
                    if extra and (full or not moved):
                        self.assertEqual(run.returncode, 1, run.stdout)
                        self.assertIn("MISMATCH edge=7 pin=alarm expected=0 got=1", run.stdout)
                        self.assertIn("Time: 64000", run.stdout)
                    else:
                        self.assertEqual(run.returncode, 0, run.stdout)
                        self.assertIn("TRIAL PASS steps=21 reads=9", run.stdout)


if __name__ == "__main__":
    unittest.main()
