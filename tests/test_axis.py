"""Independent finite checks of the AXIS control recurrence and optimal one-bit codes."""

import copy
import json
import sys
import unittest
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_axis import BUNDLE, CLAIMS, HERE, observations, projected, source


def reference():
    """Use the procedural store branches and a flat truth table for the receiver."""
    lines = []
    for i, (reset, r, v, t, s, d) in enumerate(product((0, 1), repeat=6)):
        ready = d or not (t or (v and s))
        event = 0
        if r:
            if d or not v:
                v = s
            else:
                t = s
                event = 2 * s
        elif d:
            event = t
            v, t = t, 0
        state = 0 if reset else 4 * ready + 2 * v + t
        lines.append(f"EDGE {i} {state} {event}")
    for i in range(32):
        x, y = divmod(i, 4)
        tx = int(x in (3, 6, 7))
        event = (0, 1, 2, 0)[y]
        raw = (0, (x >> 1) & 1, 2 * (x >> 1 == 3), 0)[y]
        lines.append(f"WIRE {i} {tx} {event * (x & 1)} {tx} {event * tx} {raw}")
    return "\n".join([*lines, "CONTROL PASS"])


def decoder(rows, encode):
    answer = {}
    for x, y, e in rows:
        if answer.setdefault((encode[x], y), e) != e:
            return None
    return answer


def rows_for(edge, states):
    return sorted(
        [4 * s + q % 4, 2 * (q // 4) + d, edge[4 * q + 2 * s + d][1]]
        for q in states
        for s, d in product((0, 1), repeat=2)
    )


class AxisControlTests(unittest.TestCase):
    def setUp(self):
        self.files = {
            "channel.json": (BUNDLE / "channel.json").read_bytes(),
            "Lib.antt": (HERE / "theory/axis/Lib.antt").read_bytes(),
        }
        self.model = json.loads(self.files["channel.json"])
        self.edge, self.wire = observations(reference())

    def test_reachable_rows(self):
        reached = {q for q, _ in self.edge[32:]}
        self.assertEqual(reached, {0})
        while True:
            succ = {self.edge[4 * q + u][0] for q in reached for u in range(4)}
            if succ <= reached:
                break
            reached |= succ
        self.assertEqual(reached, {0, 3, 4, 6})
        self.assertEqual(rows_for(self.edge, reached), self.model["rows"])

    def test_arbitrary_entry_changes_the_minimum(self):
        rows = rows_for(self.edge, range(8))
        model = json.loads((BUNDLE.parents[1] / "any/bundle/channel.json").read_bytes())
        self.assertEqual(rows, model["rows"])
        self.assertFalse(any(decoder(rows, f) for f in product((0, 1), repeat=8)))
        self.assertTrue(decoder(rows, dict(model["encoder"])))
        self.assertEqual([m for m in range(8) if decoder(rows, [x & m for x in range(8)])], [7])

    def test_all_masks_and_all_binary_functions(self):
        rows = self.model["rows"]
        masks = [m for m in range(8) if decoder(rows, [x & m for x in range(8)])]
        self.assertEqual(masks, [6, 7])
        valid = [f for f in product((0, 1), repeat=8) if decoder(rows, f)]
        self.assertEqual(len(valid), 8)  # Two polarities, four completions on x=1,5.
        for f in valid:
            for x, c in self.model["encoder"]:
                self.assertEqual(f[x], c ^ f[0])
            self.assertEqual(decoder(rows, f), {(c ^ f[0], y): e for c, y, e in self.model["decoder"]})
            self.assertTrue(f[2] != f[6] and f[4] != f[6] and f[2] != f[3])

    def test_total_quotation(self):
        text = source(self.files, self.edge, self.wire)
        for claim in CLAIMS:
            self.assertIn("pub " + claim + " :", text)
        self.assertEqual(text.count("\ncontrol-agreement "), 32)
        self.assertEqual(text.count("\ncircuit-agreement "), 32)
        self.assertEqual(text.count("\nrow-agreement "), 16)
        # Alter an unreachable next state and a sender value absent from the legal rows.
        for changes, table, index in [((0, 0), self.edge, 4), ((1, 0, 0, 0, 0), self.wire, 7)]:
            old = table[index]
            table[index] = changes
            self.assertNotEqual(source(self.files, self.edge, self.wire), text)
            table[index] = old

    def test_incomplete_simulation(self):
        with self.assertRaises(ValueError):
            observations(reference().replace("EDGE 2 4 0", "EDGE 2 x 0"))
        for fragment in ["EDGE 2 4 0", "WIRE 31 1 0 1 0 0", "CONTROL PASS"]:
            for replacement in ["", fragment + "\n" + fragment, fragment.replace("0", "x") + " x"]:
                with (
                    self.subTest(fragment=fragment, replacement=replacement),
                    self.assertRaises(ValueError),
                ):
                    observations(reference().replace(fragment, replacement))

    def test_binding(self):
        for key in ("sender", "side", "raw", "rows", "events"):
            altered = copy.deepcopy(self.model)
            altered[key].reverse()
            with self.subTest(key=key), self.assertRaises(ValueError):
                projected(altered, self.wire)
        for index, field in [(0, 0), (5, 1)]:
            broken = [list(row) for row in self.wire]
            broken[index][field] ^= 1
            with self.assertRaises(ValueError):
                projected(self.model, broken)
