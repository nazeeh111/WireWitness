"""Handwritten replay frames. No compiler or search is needed to quote them."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from quote import document

TAG = [0, 0, 513]
SPLIT = [0, 1, 2, 0, 0]  # replay mode, then a fork on input 2
FREE = TAG + [0, 0, 0, 3, 0, 1, 2, 1, 2]
IDENTITY = FREE + [0, 2] + SPLIT
OFFER = TAG + [1, 0, 0, 4, 0, 1, 2, 1, 2, 1, 3, 17, 0]
DEBIT = TAG + [1, 1, 7, 3, 0, 1, 2, 0, 1, 2, 0, 0, 7, 7, 1]
PAID = DEBIT + [0, 1, 1, 0, 1, 0, 1, 0, 2] + SPLIT


# z = !x, event = !z. Pay one for z, then invert it at the detector.
PREFIX = [0, 0, 514, 1]
CUT_MODEL = [1, 1, 1, 3, 2, 2, 2, 3, 3, 1, 4, 0, 1, 3]
CUT_BILL = [0, 0, 1, 1, 1, 0, 1, 1, 0, 1, 0]
CUT_ALARM = [1, 1, 2, 2, 3]
CUT_SPLIT = [0, 1, 3, 0, 0]
CUT = PREFIX + CUT_MODEL + CUT_BILL + CUT_ALARM + CUT_SPLIT


def batch(*rows):
    lines = [f"771 {len(rows)}", *(" ".join(map(str, row)) for row in rows)]
    return ("\n".join(lines) + "\n").encode("ascii")


class OptimumQuotationTests(unittest.TestCase):
    def test_zero_price_keeps_offers_and_purchases(self):
        # The second offer is free and exposes two occurrences of wire 2.
        duplicate = TAG + [2, 0, 0, 3, 0, 1, 2, 0, 0, 2, 2, 2, 0, 0, 7, 0, 0, 1, 0, 3] + SPLIT
        raw = batch(IDENTITY, OFFER + [0, 0, 2] + SPLIT, duplicate)
        src = document(raw, [2, 1, 0]).decode()
        for i in range(3):
            self.assertIn(f"ledger{i} = settled", src)
            self.assertIn(f"trials{i} = finished", src)
            self.assertIn(f"payment{i} = refl", src)
            self.assertIn(f"collisions{i} = refl", src)
            self.assertIn(f"pub question{i} : Optimum", src)
        self.assertIn("initial0 = end", src)
        self.assertIn("plan0 = ([])", src)
        self.assertIn("initial1 = (slot 17 false end)", src)
        self.assertIn("plan1 = (false ∷ [])", src)
        self.assertIn("offers2 = (group ([]) (group (2 ∷ 2 ∷ []) empty))", src)
        self.assertIn("initial2 = (slot 7 false (slot 0 false end))", src)
        self.assertIn("plan2 = (false ∷ true ∷ [])", src)
        self.assertIn("initial2 plan2 detector2 3 0", src)

    def test_shared_graph_and_reversed_debits(self):
        # Two purchases for AND(a,b). The free legal port appears again in group 1.
        grouped = (
            TAG
            + [3, 2, 5, 5, 2, 2, 3, 5, 5, 4, 6, 1, 4, 1, 2, 2, 4, 3, 2, 2, 3]
            + [1, 0, 0, 0, 0, 0]
            + [3, 4, 1, 3, 1, 0, 0, 0, 1, 1, 1, 1, 0, 1, 1, 0, 1]
            + [2, 6, 1, 3, 0, 2, 1, 0, 1, 1, 1, 1, 0, 1, 0, 1, 1]
            + [1, 1, 0, 2, 3, 5, 6, 6, 7, 0, 1, 2, 0, 1, 3, 0, 0]
        )
        src = document(batch(PAID, grouped), [0, 1]).decode()
        self.assertIn("ledger0 = (debit 7 (slot 0 false end) settled)", src)
        self.assertIn("circuit1 = ((2, 3) ∷ (5, 5) ∷ [])", src)
        self.assertIn("free1 = (4 ∷ [])", src)
        self.assertIn(
            "offers1 = (group (2 ∷ []) (group (4 ∷ 3 ∷ []) (group (2 ∷ 3 ∷ []) empty)))", src
        )
        self.assertIn("initial1 = (slot 2 true (slot 3 false (slot 6 true end)))", src)
        self.assertIn(
            "ledger1 = (debit 2 (slot 0 false (slot 3 true (slot 4 true end))) (debit 3", src
        )
        self.assertIn("plan1 = (true ∷ true ∷ false ∷ [])", src)
        self.assertIn("detector1 = ((3, 5) ∷ (6, 6) ∷ [])", src)
        self.assertIn("tree1 = (fork 2 done (fork 3 done done))", src)
        self.assertIn(
            "pub question1 : Optimum 5 circuit1 4 6 free1 offers1 initial1 plan1 detector1 7 5", src
        )
        self.assertIn(
            "question1 = optimal-sound 5 circuit1 4 6 free1 offers1 initial1 ledger1 trials1 5", src
        )
        self.assertIn("plan1 detector1 7 tree1 payment1 collisions1 refl refl", src)

    def test_prefix_changes_only_the_detector_proof(self):
        # The same full circuit can also be proved with an input split.
        primary = TAG + CUT_MODEL + CUT_BILL + CUT_ALARM + SPLIT
        # A prefix may consume all gates. This free monitor reads z directly.
        all_gates = PREFIX + [0, 0, 0, 3, 1, 2, 2, 1, 3, 1, 3, 0, 2] + CUT_SPLIT
        src = document(batch(CUT, primary, all_gates), [0, 1, 2]).decode()
        for i in (0, 1):
            self.assertIn(f"circuit{i} = ((2, 2) ∷ (3, 3) ∷ [])", src)
            self.assertIn(f"collisions{i} : Witnessed 3 circuit{i} 1 4", src)
            self.assertIn(f"pub question{i} : Optimum 3 circuit{i} 1 4", src)
        self.assertIn("before0 = ((2, 2) ∷ [])", src)
        self.assertIn("after0 = ((3, 3) ∷ [])", src)
        self.assertIn("tree0 = (fork 3 done done)", src)
        self.assertIn("question0 = prefix-optimal-sound 3 before0 after0 1 4 free0 offers0", src)
        self.assertIn("question1 = optimal-sound 3 circuit1 1 4 free1 offers1", src)
        self.assertIn("tree1 = (fork 2 done done)", src)
        self.assertIn("after2 = ([])", src)
        self.assertIn("plan2 = ([])", src)

    def test_prefix_preserves_false_premises(self):
        # A split on x after replay cannot recover the correlation z = !x.
        wrong_split = CUT[: -len(CUT_SPLIT)] + SPLIT
        wrong_alarm = PREFIX + CUT_MODEL + CUT_BILL + [1, 0, 2] + CUT_SPLIT
        wrong_pair = PREFIX + CUT_MODEL + CUT_BILL[:-1] + [1] + CUT_ALARM + CUT_SPLIT
        src = document(batch(wrong_split, wrong_alarm, wrong_pair), [0, 1, 2]).decode()
        self.assertIn("tree0 = (fork 2 done done)", src)
        self.assertIn("detector1 = ([])", src)
        self.assertIn("plan1 detector1 2 tree1 payment1 collisions1 refl refl", src)
        pair = "(false ∷ true ∷ true ∷ [])"
        self.assertIn(f"trials2 = (trial {pair} {pair} finished)", src)

    def test_false_premises_are_preserved_for_antt(self):
        # Each is well formed. Quotation must neither search nor repair an invalid proof.
        inverted = FREE + [1, 2, 2, 3] + SPLIT
        no_split = FREE + [0, 2, 0, 0]
        underpriced = OFFER + [1, 0, 2] + SPLIT
        src = document(batch(inverted, no_split, underpriced), [0, 1, 2]).decode()
        self.assertIn("detector0 = ((2, 2) ∷ [])", src)
        self.assertIn("plan0 detector0 3 tree0 payment0 collisions0 refl refl", src)
        self.assertIn("tree1 = done", src)
        self.assertIn("initial2 = (slot 17 false end)", src)
        self.assertIn("plan2 = (true ∷ [])", src)
        self.assertIn("initial2 plan2 detector2 2 0", src)

    def test_malformed_unselected_optimum_is_rejected(self):
        for row in (
            [0, 0, 515] + IDENTITY[3:],
            [0, 0, 514] + IDENTITY[3:],
            [0, 0, 514, 0] + CUT[4:],  # empty prefix
            [0, 0, 514, 3] + CUT[4:],  # longer than the source
            CUT[:-3] + [4, 0, 0],  # valid source wire, unavailable for splitting
            CUT[:-1],
            CUT[: -len(CUT_SPLIT)] + [1, 3, 1, 3],  # discovery after a cut
            CUT[:9] + [3] + CUT[10:],  # prefix self-reference
            CUT[:11] + [4] + CUT[12:],  # suffix self-reference
            PREFIX + CUT_MODEL + CUT_BILL + [1, 0, 3] + CUT_SPLIT,  # no extra detector inputs
            TAG + [0, 0, 1] + IDENTITY[6:],
            TAG + [1, 1, 0] + PAID[6:],
            TAG + [0, 1, 7] + FREE[6:] + [7, 0, 1, 1, 0, 1, 0, 0, 2] + SPLIT,
            TAG + [0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0],
            TAG + [0, 0, 0, 65537] + IDENTITY[7:],
            FREE[:7] + [1, 2, 3] + IDENTITY[8:],  # DUT self-reference
            FREE[:-1] + [3] + IDENTITY[len(FREE) :],
            OFFER[:-3] + [4, 17, 0, 0, 0, 2] + SPLIT,  # invalid tap even though skipped
            OFFER[:-1] + [1, 0, 0, 2] + SPLIT,  # terminal mark
            OFFER + [2, 0, 2] + SPLIT,
            OFFER + [0, 0, 3] + SPLIT,  # skipped group has no monitor slot
            DEBIT + [0, 1, 1, 0, 0, 0, 1, 0, 2] + SPLIT,  # unpinned clear vector
            FREE + [1, 2, 3, 3] + SPLIT,  # self-reference
            FREE + [1, 2, 2, 4] + SPLIT,  # root past last gate
            FREE + [0, 2, 1, 3, 1, 2],  # discovery
            FREE + [0, 2, 0, 2, 2, 0, 0],  # noncanonical fork tag
            FREE + [0, 2, 0, 1, 3, 0, 0],  # split outside DUT inputs
            FREE + [0, 2, 0, 1, "+2", 0, 0],
            FREE + [0, -1] + SPLIT,
            FREE + [0, 2**64] + SPLIT,
            IDENTITY[:-1],
            IDENTITY + [0],
        ):
            with self.subTest(row=row), self.assertRaises(ValueError):
                document(batch(row, PAID), [1])

    def test_prices_are_unsigned_machine_words(self):
        def priced(amount):
            return [amount if n == 7 else n for n in PAID]

        high = 2**64 - 1
        src = document(batch(priced(high)), [0]).decode()
        self.assertIn(f"initial0 = (slot {high} true end)", src)
        self.assertIn(f"initial0 plan0 detector0 2 {high}", src)
        for bad in (-1, "+7", high + 1):
            with self.subTest(amount=bad), self.assertRaises(ValueError):
                document(batch(IDENTITY, priced(bad)), [0])

    def test_native_and_reduction_limits_are_separate(self):
        def deep(depth):
            return FREE + [0, 2, 0] + [1, 2] * depth + [0] * (depth + 1)

        def offers(width):
            return TAG + [width] + FREE[4:] + [0] * (4 * width) + [0, 2] + SPLIT

        wide = TAG + [0, 0, 0, 65536, 0, 1, 65535, 1, 65535, 0, 2, 0, 1, 65535, 0, 0]
        ports = FREE[:-2] + [399] + [2] * 399 + [0, 400] + SPLIT
        gates = FREE + [257] + [2, 2] * 257 + [2] + SPLIT
        raw = batch(IDENTITY, wide, deep(512), offers(512), ports, gates)
        self.assertIn(b"pub question0 : Optimum", document(raw, [0]))
        for index in (-1, 1, 2, 3, 4, 5, 6):
            with self.subTest(index=index), self.assertRaises(ValueError):
                document(raw, [index])
        for invalid in (deep(513), offers(513)):
            with self.assertRaises(ValueError):
                document(batch(IDENTITY, invalid), [0])
