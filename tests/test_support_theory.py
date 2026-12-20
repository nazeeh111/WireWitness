"""Check the transcription in theory/support and distinguish a union from separate cuts."""

import json
import re
import unittest
from itertools import product
from pathlib import Path

from wirewitness import channel_graph as graph
from wirewitness import channel_support as support
from wirewitness.common import Budget

ROOT = Path(graph.__file__).resolve().parents[2]
THEORY = Path(__file__).resolve().parents[1] / "theory/support/Lib.antt"


class SupportTheoryTests(unittest.TestCase):
    def test_axis_lift(self):
        axis = json.loads((ROOT / "docs/evidence/channel/axis/bundle/channel.json").read_bytes())
        text = THEORY.read_text()
        rows = axis["rows"]
        expected = [f"table r{i} = (x{x}, b{y}, b{e})" for i, (x, y, e) in enumerate(rows)]
        self.assertEqual(re.findall(r"^table .*", text, re.MULTILINE), expected)
        self.assertEqual(
            axis["sender"], ["s_axis_tvalid", "m_axis_tvalid", "genblk1.temp_m_axis_tvalid_reg"]
        )
        self.assertEqual(axis["side"], ["s_axis_tready", "m_axis_tready"])
        self.assertEqual(
            axis["events"],
            [
                "genblk1.store_axis_input_to_temp && s_axis_tvalid",
                "genblk1.store_axis_temp_to_output && genblk1.temp_m_axis_tvalid_reg",
            ],
        )
        self.assertEqual((axis["width"], axis["raw"]), (1, [0, 1]))
        self.assertEqual([x for x, _ in axis["encoder"]], sorted({x for x, _, _ in rows}))
        for x, code in axis["encoder"]:
            bits = ["true" if x & mask else "false" for mask in (4, 2, 1)]
            self.assertIn(f"bits x{x} = ({', '.join(bits)})", text)
            self.assertEqual(code, int(bool(x & 2 and x & 5)))
        self.assertEqual(
            axis["decoder"], [[c, y, c * (0, 1, 2, 0)[y]] for c in range(2) for y in range(4)]
        )
        anchors = {
            v: rows[int(i)][0] for v, i in re.findall(r"^rep ([ABC]) = r(\d+)$", text, re.MULTILINE)
        }
        groups = {v: {x} for v, x in anchors.items()}
        edges = re.findall(r"\(\(([ABC]), r(\d+)\), \(([ABC]), r(\d+)\)\)", text)
        self.assertEqual([(a, b) for a, _, b, _ in edges], [("A", "B"), ("B", "C"), ("A", "C")])
        for a, i, b, j in edges:
            x, y, e = rows[int(i)]
            z, w, f = rows[int(j)]
            self.assertEqual(y, w)
            self.assertNotEqual(e, f)
            groups[a].add(x)
            groups[b].add(z)
        lifted = [sorted(groups[v]) for v in "ABC"]
        self.assertEqual([anchors[v] for v in "ABC"], [group[0] for group in lifted])
        self.assertEqual(
            axis["support"], {"pins": [0, 1, 2], "cuts": [{"fixed": 2, "groups": lifted}]}
        )
        self.assertEqual(support._mask(lifted), 1)
        self.assertEqual(graph.raw_edges(graph.conflicts(rows)[1]), (2, 4))
        raw = re.findall(r"^clause ([SV]) = delta pin r(\d+) r(\d+)$", text, re.MULTILINE)
        self.assertEqual([p for p, _, _ in raw], ["S", "V"])
        for p, i, j in raw:
            x, y, e = rows[int(i)]
            z, w, f = rows[int(j)]
            self.assertEqual(x ^ z, {"S": 4, "V": 2}[p])
            self.assertEqual(y, w)
            self.assertNotEqual(e, f)

    def test_either_group_can_split(self):
        # The two nonsingleton groups differ on disjoint pins. Requiring
        # separate hits would incorrectly rule out both optimal supports.
        edges = [(0, 1), (0, 2), (5, 10)]
        rows = sorted([x, i, event] for i, pair in enumerate(edges) for event, x in enumerate(pair))
        record = dict(rows=rows, sender=list(range(4)), **graph.solve(rows, 4, Budget()))
        solved = support.solve(record, Budget())
        groups = solved["support"]["cuts"][0]["groups"]
        self.assertEqual(groups, [[0], [1, 5], [2, 10]])
        self.assertEqual(support._mask(groups), 4 | 8)

        def feasible(mask):
            words = {x & mask for x, _, _ in rows}
            for palette in product((0, 1), repeat=len(words)):
                code = dict(zip(words, palette))
                if all(code[a & mask] != code[b & mask] for a, b in edges):
                    return True
            return False

        self.assertEqual([m for m in range(16) if feasible(m)], [7, 11, 15])
