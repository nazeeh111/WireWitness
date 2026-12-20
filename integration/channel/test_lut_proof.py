"""Run directly with a native WireWitness kernel on PATH."""

import unittest
from pathlib import Path

from lut_proof import certify, load, problem

from wirewitness import proof
from wirewitness.common import Error, ProcessFailure, digest, parse_json

SAVED = Path(__file__).with_name("requests-lut4.json")


class Certificate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = load()
        cls.saved = parse_json(SAVED.read_text())

    def native_rejection(self, question, tree=None):
        with self.assertRaises(Error) as caught:
            proof.check([question], None if tree is None else [tree], limit=511, timeout=180)
        failure = caught.exception.__cause__
        self.assertIsInstance(failure, ProcessFailure)
        self.assertEqual((failure.code, failure.final), (1, ""))

    def test_receipt(self):
        replay = certify(self.table, {**self.saved, "kernel_sha256": "0" * 64})
        self.assertEqual(replay["kernel_sha256"], digest(proof.executable().read_bytes()))
        self.assertEqual(replay["transcript_sha256"], self.saved["transcript_sha256"])
        with self.assertRaisesRegex(Error, "Certificate and table differ"):
            certify(self.table, {**self.saved, "table_sha256": "0" * 64})
        self.native_rejection(problem(self.table), [0])

    def test_damaged_table_bit(self):
        p = problem(self.table)
        # x=1 originally has the same response as the chosen representative x=0.
        p.seeds[p.inputs.index("e8.0")] ^= 1
        self.native_rejection(p, self.saved["tree"])

    def altered(self, fn):
        rows = [[x, y, fn(x, y)] for x, y, _ in self.table["rows"]]
        return problem({**self.table, "rows": rows})

    def test_simple_sender(self):
        # Reassign the original response classes to {high, parity(mask)}.
        # Every event still needs all eight raw pins.
        def event(x, y):
            code = (x & 16) >> 3 | ((x & 15).bit_count() & 1)
            rep = (0, 17, 31, 16)[code]
            return self.table["rows"][8 * rep + y][2]

        self.native_rejection(self.altered(event))

    def test_receiver_uses_first_lut(self):
        # One 4-input event, then two events that may use the first result.
        # Every output still depends on all eight raw pins.
        labels = dict(self.table["encoder"])

        def event(x, y):
            a, b = labels[x] & 1, labels[x] >> 1
            first = a & (y == 0)
            return first | ((first & b) << 1) | ((b & (first ^ (y & 1))) << 2)

        self.native_rejection(self.altered(event))

    def test_lost_raw_dependency(self):
        # Treat low reads as high reads. Only the raw dependency must fail.
        t = self.table["rows"]
        self.native_rejection(self.altered(lambda x, y: t[8 * (x or 16) + y][2]))


if __name__ == "__main__":
    unittest.main()
