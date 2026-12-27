"""Compare all quoted bits with an independent sampling path and explicit source histories."""

import ast
import sys
import unittest
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_flag_quote import packed, sample, source, sparse
from flag_cases import recording_edges, sources

from wirewitness.capture import changes, header
from wirewitness.common import Error


def via_tokenizer(data):
    tokens = iter(data.decode().split())
    names, widths = header(tokens)
    previous = {}
    clk = names["capture.clk"].key
    order = [names["capture." + label].key for label in ("rst_n", "present", "probe", "flags")]
    for t, updates in changes(tokens, widths, set(widths)):
        if previous.get(clk) == "0" and updates.get(clk) == ["1"]:
            yield (str(t), *(previous[k] for k in order))
        previous.update((k, levels[-1]) for k, levels in updates.items())


def bits(columns, t):
    return "".join(str((n >> t) & 1) for n in columns)


class CaptureTerms(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.left, cls.right, cls.inputs = sample()

    def test_every_lane_reset_and_report(self):
        originals = sources()
        for data, key in ((self.left, "marked"), (self.right, "changed")):
            self.assertEqual(data, list(via_tokenizer(originals[key + ".vcd"])))
        raw = packed(self.left, self.right)
        # Only locally generated tuples of decimal literals are decoded here.
        columns = {k: ast.literal_eval(v) for k, v in raw.items()}
        self.assertEqual(columns["RESET"], (2**900 - 1) * 2)
        seen = defaultdict(set)
        padding = Counter()
        for t, (_, _, marks, probes, word) in enumerate(self.left[1:]):
            self.assertEqual(bits(columns["GOOD"], t), word)
            self.assertEqual(bits(columns["BAD"], t), self.right[t + 1][-1])
            for j, age in enumerate((0, 127, 31)):
                marked, data = marks[-1 - j], probes[-1 - j]
                self.assertEqual(
                    bits(columns["LANES"][j], t), marked + {"0": "10", "1": "01", "x": "00"}[data]
                )
                if marked == "1":
                    self.assertIn(data, "01")
                    if t < age:
                        self.assertEqual(data, "0")
                        padding[j] += 1
                    else:
                        seen[t - age].add(data)
        self.assertEqual(padding, {1: 54, 2: 13})
        self.assertTrue(all(len(levels) == 1 for levels in seen.values()))
        sticky = "0"
        conflicts = []
        counts = Counter()
        for t, edge in enumerate(self.left[1:]):
            current = seen[t - 127]
            high = "000" if t < 134 else "100" if not current else "11" + next(iter(current))
            counts[high] += 1
            self.assertEqual(edge[-1], high + sticky)
            if self.right[t + 1][-1] != high + sticky:
                conflicts.append(t)
            if high == "111":
                sticky = "1"
        self.assertEqual(counts, {"000": 134, "100": 99, "110": 348, "111": 319})
        self.assertEqual(conflicts, [141])

    def test_literal_subjects_include_unused_physical_bits(self):
        # Change only the unselected leftmost mark of the direct vector.
        # The chosen tap is bit zero, at the other end of this same word.
        changed = self.left.copy()
        t, reset, mark, data, word = changed[15]
        self.assertEqual((t, mark, data), ("16669", "110", "001"))
        changed[15] = (t, reset, "010", data, word)
        for whole, render in ((False, sparse), (True, packed)):
            terms = render(self.left, self.right)
            other = render(changed, self.right)
            differing = [k for k in terms if terms[k] != other[k]]
            self.assertEqual(differing, ["LANES" if whole else "DIRECT"])
            literal = source(whole=whole)[0].split("pub literal :", 1)[1].split("literal =", 1)[0]
            for value in terms.values():
                self.assertIn(value, literal)
            self.assertNotIn(other[differing[0]], literal)

    def test_fixture_reader_rejects_remapped_data_and_multiple_times(self):
        raw = sources()["marked.vcd"]
        for a, b in (
            (b"probe [2:0]", b"probe [0:2]"),
            (b"#17050", b"#17049"),
            (b"b1001 %", b"b10101 %"),
        ):
            self.assertIn(a, raw)
            with self.assertRaises(Error):
                list(recording_edges(raw.replace(a, b, 1)))


if __name__ == "__main__":
    unittest.main()
