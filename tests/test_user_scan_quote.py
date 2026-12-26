"""Short user scans and the boundary between transcription and AnTT."""

import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from deps import ROOT
from scan_bundle import citations, source, table, timeline
from scan_export import number, terms

from wirewitness.common import Error
from wirewitness.hindsight import NAMES, Sweep
from wirewitness.scan import Scan
from wirewitness.scan_transfer import Transfers

AXIS = ROOT / "docs/evidence/axis_scan"
REFILL = AXIS / "refill"
SCAN = json.loads((REFILL / "scan.json").read_bytes())
REPORT = json.loads((REFILL / "report.json").read_bytes())
CSV = (REFILL / "timeline.csv").read_bytes()


def tiny(moves, samples, width, initial=1, at=None):
    """Use the compiler's real sweep and CSV writer on tiny tables."""
    size = max(max(s, d) for s, _, _, d, _ in moves) + 1
    obj = SimpleNamespace(states=range(size), ports=range(width), moves=moves)
    scan = Sweep(Transfers(obj), samples, initial)
    target = scan.focus() if at is None else at
    data = SimpleNamespace(sweep=scan, times=range(len(samples)), delivery=None, audit=None)
    csv = Scan.timeline(data)
    report = {
        "samples": len(samples),
        "first_conflict": scan.conflict,
        "status": "compatible" if scan.conflict is None else "inconsistent",
    }
    at = scan.decided(target)
    report["focus"] = {
        "sample": target,
        "time": target,
        "online": NAMES[scan.online[target]],
        "verdict": NAMES[scan.final[target]],
        "decided_at": at,
        "delay": None if at is None else at - target,
    }
    trace = timeline(csv, report, width)
    return terms(size, width, moves, initial, *trace, scan.explain(target))


class UserScanTests(unittest.TestCase):
    def test_four_real_captures(self):
        for case, label in (
            ("refill", "certain true"),
            ("empty", "certain false"),
            ("unresolved", "ambiguous"),
            ("bad_refill", "contradiction"),
        ):
            text, claims, inputs = source(AXIS / case)
            self.assertIn("checked-timeline", claims)
            self.assertIn("checked-prefix", claims)
            self.assertIn("checked-focus", claims)
            self.assertEqual(len(claims), 3 if case == "bad_refill" else 6)
            self.assertIn(
                label, text.split("pub checked-focus :", 1)[1].split("checked-focus =", 1)[0]
            )
            for key, value in inputs.items():
                self.assertEqual(hashlib.sha256((AXIS / case / key).read_bytes()).hexdigest(), value)
            for key in claims:
                self.assertEqual(text.count(f"pub {key} :"), 1)

    def test_non_power_of_two_and_a_misleading_pair(self):
        # The selected witnesses differ on tap 1. The third row also
        # reaches failure with that bit high. Only tap 0 decides.
        moves = [[0, 1, 1, 2, 0], [0, 2, 0, 1, 1], [0, 3, 1, 2, 2], [1, 0, 0, 1, 0], [2, 1, 0, 2, 0]]
        text, claims = tiny(moves, [(4, 0), (4, 0), (1, 1)], 3)
        self.assertIn("q0 q1 q2 : Control", text)
        self.assertIn("picks0 = (request true ∷ omit ∷ omit ∷ [])", text)
        self.assertIn("picks1 = (request true ∷ omit ∷ omit ∷ [])", text)
        self.assertIn("checked-opposition", claims)
        self.assertIn("checked-advice", claims)

    def test_terminal_state_and_conflict_at_zero(self):
        moves = [[0, 0, 0, 1, 0], [0, 1, 1, 2, 1], [1, 0, 0, 1, 0]]
        text, _ = tiny(moves, [(0, 0), (0, 0)], 1)
        self.assertIn("(certain false (suc zero))", text)
        text, claims = tiny(moves, [(2, 2)], 2)
        self.assertIn("Boundary edges entry w0 xs1 zero", text)
        self.assertNotIn("checked-opposition", claims)

    def test_single_state_full_width_and_truncated_display(self):
        moves = [[0, 0, 0, 0, 0], [0, 2**128 - 1, 1, 0, 1]]
        text, claims = tiny(moves, [(0, 0)], 128)
        self.assertIn("q0 : Control", text)
        self.assertIn("checked-advice", claims)
        self.assertEqual(text.count("request true"), 128)
        self.assertIn(f"(requests plan0 ≡ {number(128)})", text)
        stable = [[0, 0, 0, 0, 0], [1, 2**128 - 1, 1, 1, 0]]
        large, claims = tiny(stable, [(0, 0)] * 32, 128, 3)
        self.assertIn("checked-advice", claims)
        self.assertIn(f"(requests plan0 ≡ {number(4096)})", large)
        self.assertEqual(large.count("request true"), 4096)

    def test_nearest_first_on_either_side_of_the_target(self):
        # Only one hidden bit at each of three clocks. The earlier
        # neighbor comes before the later one at equal distance.
        moves = [[0, 0, 0, 0, 0], [1, 1, 1, 1, 0]]
        text, claims = tiny(moves, [(0, 0)] * 3, 1, 3, at=1)
        self.assertIn("checked-display", claims)
        self.assertIn(
            f"displayed = (({number(1)}, zero, true) ∷ (zero, zero, true) ∷ ({number(2)}, zero, true) ∷ [])",
            text,
        )

    def test_symbolic_moves_cannot_be_quoted_as_an_explicit_table(self):
        model = copy.deepcopy(SCAN)
        model["plant"]["independent"] = 1
        for version in ("wirewitness.scan/2", "wirewitness.scan/1"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "ww scan --replay"):
                table(model | {"format": version}, REPORT | {"format": version})

    def test_bounds_and_input_text(self):
        for field, value in [(0, False), (1, 16), (2, 2), (3, 4), (4, "pub inserted : Type 0")]:
            model = copy.deepcopy(SCAN)
            model["plant"]["moves"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                table(model, REPORT)
        with self.assertRaises(ValueError):
            table(SCAN, REPORT | {"samples": 10**8})
        with self.assertRaises(ValueError):
            timeline(CSV.replace(b"0x7,0x6", b"0x7,0xe"), REPORT, 4)
        with self.assertRaises(ValueError):
            timeline(CSV.replace(b"clear", b"code"), REPORT, 4)
        rows = timeline(CSV, REPORT, 4)[1]
        bad = copy.deepcopy(SCAN)
        bad["detail"]["clear"][0] = True
        with self.assertRaises(ValueError):
            citations(bad, REPORT, rows)

    def test_absolute_decision_time_is_preserved(self):
        # The quoted date must carry a wrong but well-formed value all
        # the way to the proof obligation, even if the delay is unchanged.
        data = CSV.replace(b"failure,6,4", b"failure,5,4")
        report = copy.deepcopy(REPORT)
        report["focus"]["decided_at"] = 5
        rows = timeline(data, report, 4)
        text, _ = terms(*table(SCAN, report), *rows, SCAN["detail"])
        self.assertIn(f"({number(2)}, at-clock {number(5)}, at-clock {number(6)},", text)
        self.assertIn("absolute zero answers ≡ dates", text)

    def test_rehashed_inputs_required(self):
        original = Path.read_bytes

        def stale(path):
            return b"changed" if path == REFILL / "scan.json" else original(path)

        with patch.object(Path, "read_bytes", stale), self.assertRaisesRegex(Error, "digest mismatch"):
            source(REFILL)
