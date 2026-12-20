"""Finite channel quotation checks independent of RTL extraction and synthesis."""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_channel import source


def quote(record):
    return source(json.dumps(record).encode())


def instance(rows, width, encoder, clique):
    return {
        "format": "wirewitness.channel/1",
        "rows": sorted(rows),
        "width": width,
        "encoder": sorted(encoder.items()),
        "decoder": sorted({(encoder[x], y, e) for x, y, e in rows}),
        "clique": clique,
        "hidden": None,
    }


class ChannelQuotationTests(unittest.TestCase):
    def setUp(self):
        # All pairs conflict, but there is no receiver word shared by all three.
        self.triangle = instance(
            [(0, 0, 5), (0, 1, 6), (1, 0, 6), (1, 2, 6), (2, 1, 5), (2, 2, 5)],
            2,
            {0: 3, 1: 0, 2: 1},
            [0, 1, 2],
        )

    def test_triangle_uses_pair_specific_witnesses_and_word_equality(self):
        text, names = quote(self.triangle)
        self.assertEqual(names, ["exact-channel", "message-bound", "no-narrower", "no-unit", "no-bit"])
        self.assertEqual(text.count("exact-channel r"), 6)
        for a, b in [(0, 2), (1, 4), (3, 5)]:
            self.assertIn(f"inr (r{a}, r{b}, refl, refl, refl,", text)
        self.assertIn("encode x0 = (inr (inr (inr (inl tt))))", text)
        self.assertNotIn("axiom ", text)
        self.assertNotIn("Prim.Native", text)
        self.assertEqual(quote(self.triangle | {"metadata": "outside AnTT"}), (text, names))

    def test_zero_and_one_bit(self):
        constant = instance([(0, 1, 0), (2, 1, 0), (3, 2, 7)], 0, {0: 0, 2: 0, 3: 0}, [])
        self.assertEqual(quote(constant)[1], ["exact-channel"])
        one = instance([(4, 2, 0), (6, 2, 2)], 1, {4: 0, 6: 1}, [4, 6])
        self.assertEqual(quote(one)[1], ["exact-channel", "message-bound", "no-narrower", "no-unit"])

    def test_hidden_requires_two_matching_views(self):
        model = instance([], None, {}, [])
        model.update(rows=[[0, 0, 0], [2, 0, 5], [2, 1, 5], [2, 1, 6]], hidden=[3, 2])
        text, names = quote(model)
        self.assertEqual(names, ["no-channel"])
        self.assertIn("hidden sender receiver answer x2 (r3, r2,", text)
        for pair in [[0, 1], [1, 3], [2, 2], [2, 4], [-1, 2], [False, 1], [3]]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                quote(model | {"hidden": pair})
        for field, val in [
            ("width", 0),
            ("encoder", [[2, 0]]),
            ("decoder", [[0, 1, 6]]),
            ("clique", [2]),
        ]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                quote(model | {field: val})

    def test_unwitnessed_lower_bounds(self):
        # A five-cycle has a valid 2-bit code but no three-clique.
        rows = [(i, i, 0) for i in range(5)] + [((i + 1) % 5, i, 1) for i in range(5)]
        cycle = instance(rows, 2, {0: 0, 1: 1, 2: 0, 3: 1, 4: 2}, [0, 1])
        with self.assertRaisesRegex(ValueError, "Clique too small"):
            quote(cycle)
        with self.assertRaisesRegex(ValueError, "Missing common receiver"):
            quote(cycle | {"clique": [0, 1, 2]})
        for clique in [[0, 1, 1], [0, 1, 3], [0, 1, True]]:
            with self.subTest(clique=clique), self.assertRaises(ValueError):
                quote(self.triangle | {"clique": clique})

    def test_coverage_canonical_rows_and_width(self):
        data = self.triangle
        for field in ["rows", "encoder", "decoder"]:
            broken = copy.deepcopy(data)
            broken[field].append(broken[field][0])
            with self.subTest(field=field), self.assertRaises(ValueError):
                quote(broken)
        for field in ["encoder", "decoder"]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                quote(data | {field: data[field][:-1]})
        with self.assertRaises(ValueError):
            quote(data | {"rows": list(reversed(data["rows"]))})
        for width in [1, True, 2.0, -1, 1024, None]:
            with self.subTest(width=width), self.assertRaises(ValueError):
                quote(data | {"width": width})
        for invalid in [True, 2.0, -1, 1 << 64, "1", None]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                quote(data | {"rows": [[0, 0, invalid], *data["rows"][1:]]})
        with self.assertRaisesRegex(ValueError, "Incorrect channel output"):
            quote(data | {"decoder": [(0, 0, 5), *data["decoder"][1:]]})
