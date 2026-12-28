"""Cross-check the issued command proofs at the ZIP, Boolean and HDL boundaries."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import deque
from contextlib import ExitStack
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import check_issued as issued

from integration.axis_scan.trial import quote
from wirewitness.common import Error


def observe(calls, raw=None, sticky=None, *, words=16, samples=9):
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
    if len(queries) != samples:
        raise ValueError("Changed reading count")
    return [
        candidate
        for candidate in range(1 << words)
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


class LabBench(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = issued.PAGE.read_bytes()
        cls.files, cls.zip_hash = issued.archived(cls.page, cls.slug)
        cls.bench = cls.files["trial.sv"]
        cls.calls = issued.block(cls.bench, cls.slug)

    def check_hdl(self, original, mutant, success, *, wrong, late=None):
        """Run all combinations of original/edited, reference/fault and both mask modes."""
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
                        where, time_ps = wrong if full or late is None else late
                        self.assertEqual(run.returncode, 1, run.stdout)
                        self.assertIn(f"MISMATCH {where} expected=0 got=1", run.stdout)
                        self.assertIn(f"Time: {time_ps}", run.stdout)
                    else:
                        self.assertEqual(run.returncode, 0, run.stdout)
                        self.assertIn("TRIAL PASS " + success, run.stdout)


class IssuedTests(LabBench):
    slug = issued.SLUG

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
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
        self.check_hdl(original, mutant, "steps=21 reads=9", wrong=("edge=7 pin=alarm", 64000))


class BankTests(LabBench):
    slug = issued.WIDE

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Move the sample from immediately after bank 9 to immediately before it.
        lines = cls.calls.splitlines(keepends=True)
        for i, before, after in ((1, b"1'b0);\n", b"1'b1);\n"), (2, b"1'b1);\n", b"1'b0);\n")):
            if not lines[i].endswith(before):
                raise ValueError("Wrong initial sampling site")
            lines[i] = lines[i][: -len(before)] + after
        cls.moved = b"".join(lines)
        cls.monitor = cls.files["monitor.sv"]
        cls.mutant = cls.monitor.replace(b"gate_6 = probe[0] & probe[1];", b"gate_6 = probe[0];")

    def test_receipt_and_independent_drive(self):
        receipt = json.loads((ROOT / "docs/evidence/antt.json").read_bytes())["libraries"]["wide"]
        self.assertEqual(issued.verify(slug=self.slug), receipt["download"])
        self.assertEqual(len(self.calls), 1233)
        self.assertNotEqual(issued.literal(self.moved), issued.QUOTES[self.slug].read_bytes())
        with self.assertRaisesRegex(Error, "wrapper"):
            issued.block(self.bench.replace(b"ww_all || ww_read", b"ww_all && ww_read"), self.slug)

        # Derive probe words from the actual requests instead of trusting
        # the expected probe and output fields in the quoted calls.
        slots = 0
        held = 0
        sites = []
        for edge, line in enumerate(self.calls.splitlines(), 1):
            args = line.removesuffix(b");").split(b", ")[1:]
            reset, drive, probe, hit, sticky, raw, read = [int(x.split(b"'b")[1], 2) for x in args]
            if reset:
                slots, held = 2, 0
                self.assertEqual((hit, sticky, raw, read), (0, 0, 0, 0))
                continue
            word = min(drive, 11) if slots else 11
            slots = max(0, slots - 1)
            held |= int(word == 11)
            self.assertEqual((probe, hit, sticky, raw), (word, int(word == 11), held, 0))
            if read:
                sites.append((edge, held))
        self.assertEqual(sites, [(3, 0), (4, 1), (7, 0), (10, 0), (13, 0), (16, 0), (18, 0)])

    def test_initial_states_and_deletions(self):
        # Simulate the two physical register bits. A reset tap need not
        # equal the printed placeholder. At edge 5 it still reads denial.
        rows = []
        for row in self.calls.splitlines():
            fields = row.removesuffix(b");").split(b", ")[1:]
            rows.append(tuple(int(v.split(b"'b")[1], 2) for v in fields))

        def missed(table, used, held):
            mismatch = 0
            for edge, (reset, drive, _, _, sticky, _, _) in enumerate(rows, 1):
                bank = 11 if used & 2 else min(11, drive)
                used = 0 if reset else ((used & 1) << 1) | 1
                held = 0 if reset else held | (table >> bank & 1)
                mismatch |= (held ^ sticky) << edge
            return mismatch

        mask = sum(1 << i for i, row in enumerate(rows, 1) if row[-1])
        expected = [missed(f, 0, 0) for f in range(4096)]
        for u, b in product(range(4), range(2)):
            self.assertEqual([missed(f, u, b) for f in range(4096)], expected)
        self.assertEqual([f for f, dif in enumerate(expected) if not mask & dif], [1 << 11])
        self.assertEqual(
            [
                sum((mask & dif) == (1 << edge) for dif in expected)
                for edge in range(1, len(rows) + 1)
                if (mask >> edge) & 1
            ],
            [6, 1, 3, 3, 3, 3, 1],
        )

    def test_independent_lower_bounds(self):
        # Explore reference plus twelve single-word faults. Every joint
        # state is reachable from a reset, so a later reset adds no sites.
        labels = [(1 << 11) ^ (1 << i) for i in range(12)] + [1 << 11]
        live = {(0, 0)}
        queue = deque(live)
        sites = set()
        while queue:
            used, latches = queue.popleft()
            for req in range(16):
                w = 11 if used & 2 else min(11, req)
                alarms = sum(((f >> w) & 1) << i for i, f in enumerate(labels))
                for bits in (alarms, alarms | latches):
                    sites.add((~bits if bits >> 12 else bits) & 4095)
                after = (((used & 1) << 1) | 1, alarms | latches)
                if after not in live:
                    live.add(after)
                    queue.append(after)
        self.assertEqual((len(live), len(sites)), (80, 67))
        self.assertEqual(max(x.bit_count() + (x >> 11) for x in sites), 2)
        reached = {0}
        for _ in range(6):
            reached |= {a | b for a in reached for b in sites}
        self.assertNotIn(4095, reached)
        self.assertTrue(any(a | b == 4095 for a in reached for b in sites))

        # An unseen word always leaves one rival. Price visiting all
        # words from the first reset, allowing arbitrary later resets.
        length = {(0, 0): 1}
        queue = deque(length)
        while queue:
            u, seen = queue.popleft()
            if seen == 4095:
                break
            words = [11] if u & 2 else range(12)
            for nxt in [(0, seen), *[(((u & 1) << 1) | 1, seen | (1 << w)) for w in words]]:
                if nxt not in length:
                    length[nxt] = length[u, seen] + 1
                    queue.append(nxt)
        self.assertEqual((seen, length[u, seen]), (4095, 18))

    def test_all_4096_alarms(self):
        self.assertEqual(observe(self.calls, words=12, samples=7), [1 << 11])
        self.assertEqual(
            observe(self.moved, words=12, samples=7), [1 << 9, 1 << 11, (1 << 11) | (1 << 9)]
        )

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_moved_read_on_real_bank_download(self):
        self.check_hdl(
            self.monitor,
            self.mutant,
            "steps=18 reads=7",
            wrong=("edge=3 pin=alarm", 24000),
            late=("edge=3 pin=sticky", 26000),
        )

    @unittest.skipUnless(shutil.which("yosys"), "requires Yosys")
    def test_original_and_exported_controller(self):
        # A related state includes the two actual shift registers, the
        # emitted sticky register and an independent saturating counter.
        design = issued.project_files(self.slug)
        name = "wide_relation.sv"
        source = (ROOT / "tests" / name).read_bytes()
        script = (ROOT / "tests/wide.ys").read_text()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / name).write_bytes(source)
            (work / "wide_window.sv").write_bytes(design["wide_window.sv"])
            (work / "instrumented.sv").write_bytes(self.files["instrumented.sv"])
            for bad in (False, True):
                (work / "monitor.sv").write_bytes(self.mutant if bad else self.monitor)
                query = script
                if bad:
                    # A reachable failure on bank 9 even from undefined state.
                    query = script.split("# Prove a base", 1)[0] + (
                        "sat -enable_undef -set-def-inputs -set-init-undef -seq 2 "
                        "-set-at 1 rst 1 -set-at 2 rst 0 -set-at 2 request 9 "
                        "-prove-skip 1 -prove visible 1 -falsify\n"
                    )
                (work / "relation.ys").write_text(query)
                run = subprocess.run(
                    ["yosys", "-Q", "-T", "relation.ys"],
                    cwd=work,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=120,
                    check=False,
                )
                self.assertEqual(run.returncode, 0, run.stdout[-2000:])
                results = [line for line in run.stdout.splitlines() if line.startswith("SAT ")]
                if bad:
                    self.assertEqual(results, ["SAT proof finished - model found: FAIL!"])
                else:
                    self.assertEqual(
                        results,
                        ["SAT proof finished - no model found: SUCCESS!"] * 3
                        + ["SAT solving finished - model found:"],
                    )


if __name__ == "__main__":
    unittest.main()
