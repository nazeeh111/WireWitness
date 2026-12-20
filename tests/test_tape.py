"""Exercise packed replay on the public FIFO and irregular Boolean covers."""

import ast
import hashlib
import json
import re
import sys
import unittest
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_tape import columns, decode, leaves, source
from quote import document

FOLDER = ROOT / "docs/evidence/recurrence"
FRAME = (FOLDER / "closed.ww").read_bytes()
BIT = b"1 0 0 0 0 0"


def batch(*rows):
    return f"771 {len(rows)}\n".encode() + b"\n".join(rows) + b"\n"


def run(gates, bits):
    wires = list(bits)
    for left, right in gates:
        wires.append(1 - (wires[left] & wires[right]))
    return wires


class TapeTests(unittest.TestCase):
    def test_tape_is_bound_to_the_actual_recurrence_question(self):
        text, claims, meta = source(FRAME, 75)
        proof = json.loads((FOLDER / "proof.json").read_text())
        self.assertEqual(meta["transcript"], proof["transcript_sha256"])
        self.assertEqual(meta["transcript"], hashlib.sha256(FRAME).hexdigest())
        self.assertEqual(
            (meta["gates"], meta["inputs"], meta["leaves"], meta["root"]), (380, 10, 152, 388)
        )
        self.assertEqual(claims[-2:], ["closed75", "question75"])
        self.assertIn("question75 = sound tree75 gates75 seeds75 388 closed75", text)
        self.assertIn((ROOT / "kernel/specs/Lib.antt").read_text(), text)
        with self.assertRaisesRegex(ValueError, "smaller cone"):
            document(FRAME, [75])
        line = FRAME.decode("ascii").splitlines()[76]
        seeds, gates, root, _ = decode(line)
        pages = re.findall(r"^part75-\d+ = (.*)$", text, re.MULTILINE)
        self.assertEqual([g for page in pages for g in ast.literal_eval(page)], gates)
        self.assertEqual(len(pages), 24)
        expression = re.search(r"^tree75 = (.*)$", text, re.MULTILINE)[1]
        quoted = [int(m[1]) if m[1] else None for m in re.finditer(r"fork (\d+)|done", expression)]
        preorder = [b for x in quoted for b in ([1, x] if x is not None else [0])]
        self.assertEqual(preorder, proof["trees"][75])
        header = [len(seeds), *seeds, len(gates), *(w for g in gates for w in g), root]
        self.assertEqual([*header, 0, *preorder], list(map(int, line.split())))
        blob = (json.dumps(header, separators=(",", ":")) + "\n").encode()
        self.assertEqual(hashlib.sha256(blob).hexdigest(), proof["questions"][75]["sha256"])

    def test_all_reachable_lane_values_and_every_binary_completion(self):
        seeds, gates, root, tree = decode(FRAME.decode("ascii").splitlines()[76])
        tape = columns(seeds, gates, tree)
        self.assertEqual(tape[root], ((1 << 152) - 1, 0))
        self.assertEqual(tape[root + 1], (0, (1 << 152) - 1))
        seen = set()
        for i, row in enumerate(leaves(tree, seeds)):
            completions = ((0, 1) if x == 2 else (x,) for x in row)
            for inputs in product(*completions):
                self.assertNotIn(inputs, seen)
                seen.add(inputs)
                wires = run(gates, inputs)
                self.assertEqual(wires[root], 0)
                for value, pair in zip(wires, tape, strict=True):
                    self.assertEqual((pair[value] >> i) & 1, 1)
        self.assertEqual(len(seen), 256)

    def test_repeated_splits_and_single_leaf(self):
        # Repeated tests replace the original pin, exactly as Nand.closed does.
        line = "2 2 0 0 1 0 1 0 1 0 0 0 0"
        seeds, gates, root, tree = decode(line)
        self.assertEqual(list(leaves(tree, seeds)), [[0, 0], [1, 0], [1, 0]])
        self.assertEqual(columns(seeds, gates, tree), [(1, 6), (7, 0)])
        self.assertEqual(root, 1)
        text, _, meta = source(batch(BIT, line.encode()), 0)
        self.assertEqual((meta["leaves"], meta["gates"]), (1, 0))
        self.assertIn("part0-0 = []", text)
        self.assertIn("leaf0-0 = refl", text)

    def test_malformed_and_unselected_input(self):
        valid = batch(BIT)
        for data, index in (
            (valid, -1),
            (valid, True),
            (valid, 1),
            (FRAME, 65),
            (valid[:-1], 0),
            (batch(BIT, b"1 0 1 0 1 0 0 0"), 0),
            (batch(BIT, b"1 0 0 1 0 0"), 0),
            (batch(BIT, b"1 0 0 0 1 0"), 0),
            (batch(BIT, b"1 0 0 0 0 1 1 0 0"), 0),
            (batch(BIT, b"1 0 0 0 0 0 0"), 0),
            (batch(b"1 2 0 0 0 " + b"1 0 " * 65 + b"0 " * 65 + b"0"), 0),
            (batch(b"65 " + b"0 " * 65 + b"0 0 0 0"), 0),
            (batch(b"1 0 513 " + b"0 0 " * 513 + b"0 0 0"), 0),
        ):
            with self.subTest(row=data[:32], index=index), self.assertRaises(ValueError):
                source(data, index)

    def test_untrusted_advice_is_never_an_admission(self):
        # Parsing and proposal generation must leave the proof obligation visible.
        raw = batch(b"1 1 0 0 0 0")
        text, claims, _ = source(raw, 0)
        self.assertIn("tape0 j = (0, 1)", text)
        self.assertIn("pub closed0 : closed tree0 gates0 seeds0 0 ≡ true", text)
        self.assertEqual(claims[-1], "question0")
