"""Arithmetic quotations compare the emitted operation to all register codes."""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "src"))
from check_track import source

from wirewitness import causal, recurrence
from wirewitness.common import Budget, canonical
from wirewitness.stream_rtl import Monitor

BUNDLE = ROOT / "docs/evidence/recurrence"
TRACK = (BUNDLE / "track.json").read_bytes()
MONITOR = (BUNDLE / "monitor.sv").read_bytes()


def example(overflow):
    """A modular counter or a saturating counter with a range alarm."""
    n = 4 if overflow else 6
    table = []
    for i in range(n):
        row = []
        for w in range(4):
            if overflow:
                advance = int(w in (1, 2))
                x = 0 if w == 3 else (i + advance) % n
                event = int(i == n - 1 and advance)
            else:
                x = 0 if w == 1 else min(n - 1, max(0, i + (w == 0) - (w == 2)))
                event = int((i == n - 1 and w == 0) or (1 <= i <= 2 and w == 1))
            row.append([w, event, x])
        table.append(row)
    order, desc = recurrence.discover(table, 2)
    assert order == list(range(n))
    moves = [[s, w, b, d, w] for s, row in enumerate(table) for w, b, d in row]
    plant = SimpleNamespace(moves=moves, states=range(n))
    machine = {"support": [[i] for i in range(n)], "table": table}
    names = ["x0", "x1"]
    model = {
        "format": "wirewitness.track/1",
        "machine": machine,
        "plant": {
            "domain": {"rows": [{"parent": i - 1 if i else None} for i in range(n)]},
            "moves": moves,
        },
        "menu": {"signals": names, "free": 3, "groups": [], "prices": []},
        "plan": {"selected": [], "pairs": []},
        "lookback": causal.suffix(plant, [e[1] for e in moves], Budget(30)),
        "recurrence": desc,
        "async_clear": True,
    }
    window = SimpleNamespace(all_taps=[SimpleNamespace(label=n, age=0) for n in names])
    dut = Monitor(window, range(2), machine, async_clear=True, recurrence=desc)
    return canonical(model), dut.rtl().encode()


class ArithmeticQuotationTests(unittest.TestCase):
    def test_fifo_register_and_miter(self):
        text, claims = source(TRACK, MONITOR)
        self.assertTrue(
            {"all-codes", "all-edges", "case-agreement", "continuous-monitor"} <= set(claims)
        )
        self.assertNotIn("pulse-rearm", claims)
        self.assertIn("full-adder q.3 down sum-2.1", text)
        self.assertIn("not (xor-bit top low)", text)
        self.assertIn("expected true true true true w = (false, encode m0)", text)
        self.assertIn("encoded-simulation boot tick", text)
        cases = text.count("    check false ") + text.count("    check true ")
        self.assertEqual(cases, 16 * 4 * 2)

    def test_boundary_and_direction_faults(self):
        for fragment, replacement in [
            ("top && !low_bits", "top && low_bits"),
            ("top == low_bits", "top != low_bits"),
            ("low_bits || probe[1]", "low_bits || probe[0]"),
            ("down ? -4'd1", "down ? -3'd1"),
            ("<= step[3:1]", "<= step[2:0]"),
            ("wire down = probe[0]", "wire down = probe[1]"),
            ("(up ^ down)", "(up || down)"),
            ("if (clear) sticky <= 0", "if (clear) sticky <= 1"),
        ]:
            with self.subTest(fragment=fragment), self.assertRaises(ValueError):
                source(TRACK, MONITOR.replace(fragment.encode(), replacement.encode()))

    def test_false_endpoint_reaches_the_proof(self):
        # Coherent descriptor and source mutation passes the template guard.
        # The all-codes proof must compare this bit test to the unchanged table.
        d = json.loads(TRACK)
        d["recurrence"]["bands"] = [[7, 7, 12]]
        broken = MONITOR.replace(b"top && !low_bits", b"ww_memory == 4'd7")
        text, claims = source(canonical(d), broken)
        self.assertIn("all-codes", claims)
        self.assertIn("q.0 && q.1 && q.2 && not q.3", text)
        self.assertIn("report m8 r2 = true", text)

    def test_overflow_and_interval(self):
        for wrap in [True, False]:
            model, monitor = example(wrap)
            text, claims = source(model, monitor)
            self.assertIn("pulse-rearm", claims)
            self.assertIn("all-edges", claims)
            self.assertIn("sum-1.1, cond clear" if wrap else "high-less", text)
            for left, right in [(b" or posedge clear", b""), (b"4'h", b"3'h")]:
                with self.assertRaises(ValueError):
                    source(model, monitor.replace(left, right))
        model, monitor = example(True)
        for left, right in [
            (b"step[2]", b"step[1]"),
            (b"2'd0, up", b"2'd1, up"),
            (b"words_6", b"words_5"),
        ]:
            with self.assertRaises(ValueError):
                source(model, monitor.replace(left, right))
