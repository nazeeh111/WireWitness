"""The translator preserves the actual AXI inputs and reported answers as AnTT terms."""

import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_scan_quote import BUNDLES, CASES, DIR, LABELS, source, timeline
from scan_terms import advice, machine, natural, opposition, quote

from wirewitness.common import Error

REFILL = BUNDLES / "refill"
CAPTURE = (DIR / "refill.vcd").read_bytes()
CSV = (REFILL / "timeline.csv").read_bytes()
SCAN = json.loads((REFILL / "scan.json").read_bytes())
REPORT = json.loads((REFILL / "report.json").read_bytes())


class ScanQuotationTests(unittest.TestCase):
    def test_four_concrete_timelines(self):
        text, claims, inputs = source()
        self.assertEqual(set(inputs), {"refill", "empty", "unresolved", "bad_refill"})
        for case, name in CASES.items():
            self.assertEqual(
                inputs[case]["capture"], hashlib.sha256((DIR / f"{case}.vcd").read_bytes()).hexdigest()
            )
            for suffix in ("timeline", "focus", "boundary"):
                self.assertIn(f"{name}-{suffix}", claims)
            self.assertEqual(f"{name}-opposition" in claims, case != "bad_refill")
            self.assertEqual(f"{name}-advice" in claims, case != "bad_refill")
        self.assertEqual(len(claims), len(set(claims)))
        for claim in claims:
            self.assertEqual(text.count(f"pub {claim} :"), 1)
        for name, answer in (
            ("refill", f"(certain true {natural(4)})"),
            ("empty", f"(certain false {natural(4)})"),
            ("unresolved", "ambiguous"),
            ("conflict", "contradiction"),
        ):
            self.assertIn(f"(size {name}-xs3) {answer}\n{name}-focus", text)
        self.assertIn(
            f"pub conflict-boundary : Boundary axi start-axi conflict-w0 conflict-xs1 {natural(6)}",
            text,
        )

    def test_preedge_and_unknown_masks(self):
        samples, rows = timeline(CSV, CAPTURE, REPORT)
        # X and Z both omit a bit. At t=22000 use the old value of m_axis_tvalid.
        self.assertEqual(
            samples, [(15, 0), (15, 12), (7, 6), (11, 2), (11, 2), (11, 3), (15, 7), (15, 5)]
        )
        self.assertEqual(rows[2]["online"], "ambiguous")
        self.assertEqual(rows[2]["decided_at"], "6")
        for a, b in [
            (b"0x7,0x6", b"0xf,0x6"),
            (b"22000", b"22001"),
            (b"0xf,0x7", b"0xf,0x5"),
            (b"failure,6,4", b"failure,6,3"),
            (b"failure,6,4", b"clear,6,4"),
            (b"failure,6,4,6", b"failure,6,4,1"),
        ]:
            with self.subTest(field=a), self.assertRaises(ValueError):
                timeline(CSV.replace(a, b), CAPTURE, REPORT)
        with self.assertRaises(ValueError):
            timeline(CSV, (DIR / "empty.vcd").read_bytes(), REPORT)

    def test_manifest_binding(self):
        original = Path.read_bytes

        def stale(path):
            if path == REFILL / "timeline.csv":
                return CSV.replace(b"failure,6,4", b"failure,5,3")
            return original(path)

        with patch.object(Path, "read_bytes", stale), self.assertRaisesRegex(Error, "digest mismatch"):
            source()

    def test_malformed_move_or_row_reference(self):
        for field, value in ((0, True), (1, 16), (2, 2), (3, 4), (4, 1)):
            moves = copy.deepcopy(SCAN["plant"]["moves"])
            moves[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                machine(moves, 1)
        for path in ([0], [0, 6, True, 8, 8, 9], [0, 6, -1, 8, 8, 9], [0, 6, 16, 8, 8, 9]):
            with self.subTest(path=path), self.assertRaises(ValueError):
                opposition("refill", SCAN["detail"] | {"clear": path}, REPORT["focus"])

    def test_wrong_answers_reach_the_checker(self):
        # Only the proof checkers can accept these obligations. The translator
        # must preserve plausible but wrong answers and cited rows verbatim.
        samples, rows = timeline(CSV, CAPTURE, REPORT)
        rows[2]["delay"] = "3"
        rows[2]["decided_at"] = "5"
        text = quote("refill", SCAN["plant"]["moves"], 1, samples, rows)
        self.assertIn(f"refill-a2 = (ambiguous, (certain true {natural(3)})", text)
        detail = copy.deepcopy(SCAN["detail"])
        detail["clear"][2] = 10
        bad = opposition("refill", detail, REPORT["focus"])
        self.assertIn("id-0 ∷ id-6 ∷ id-10 ∷ id-8", bad)
        self.assertEqual(bad.count("(axi-10, (listed-10, refl)"), 2)

    def test_advice_binds_indices_orientation_and_full_list(self):
        detail = SCAN["detail"]
        focus = REPORT["focus"]
        terms = advice("refill", detail, focus, LABELS)
        self.assertEqual(terms.count("ask "), 4)
        self.assertIn(f"ask {natural(2)} s-valid true", terms)
        self.assertIn(f"ask {natural(5)} s-ready false", terms)
        for field, val in (
            ("sample", 3),
            ("failure_if", True),
            ("failure_if", 0),
            ("signal", "s_axis_tready"),
        ):
            wrong = copy.deepcopy(focus)
            wrong["nearest"][0][field] = val
            with self.subTest(field=field), self.assertRaises(ValueError):
                advice("refill", detail, wrong, LABELS)
        with self.assertRaises(ValueError):
            advice("refill", detail, focus | {"single_reads": 3}, LABELS)
