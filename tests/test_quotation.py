"""Cross-check concrete quote framing separately from search and the native parser."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from check_quote import check_binding
from quote import document, settings

from wirewitness import proof
from wirewitness.common import Error
from wirewitness.model_claim import ModelClaim
from wirewitness.packing import Payment


class ModelProofTests(unittest.TestCase):
    def setUp(self):
        self.bound = ModelClaim(
            ["false", "true", "x"],
            [],
            1,
            2,
            [],
            [[2]],
            [([0, 1, 1], [0, 1, 0])],
            Payment([7], 7, [(0, 7, {0})]),
        )
        self.hidden = ModelClaim(
            ["false", "true", "x"], [], 1, 2, [0], [], [([0, 1, 1], [0, 1, 0])], None
        )
        self.example = proof.frame([self.bound, self.hidden], [[0], [0]])

    def test_wire_and_concrete_statements(self):
        self.assertEqual(
            self.example,
            (b"771 2\n0 0 1 1 7 3 0 1 2 0 1 2 0 0 7 7 1 0 1 1 0 1 0\n0 0 0 3 0 1 2 1 0 0 1 1 0 1 0\n"),
        )
        src = document(self.example, [1, 0]).decode()
        self.assertIn("bound-sound 3 circuit0", src)
        self.assertIn("hidden-sound 3 circuit1", src)
        self.assertIn("alarm : Word → Bool", src)
        self.assertIn("alarm : List Bool → Bool", src)

    def test_all_rows_are_validated_even_when_not_selected(self):
        for bad in (
            self.example[:-1],
            self.example.replace(b"771 2", b"771 1"),
            self.example.replace(b"0 0 7 7", b"0 1 7 7"),
            self.example.replace(b"7 7", b"7  7"),
            self.example.replace(b"7 7", b"-1 7"),
            self.example.replace(b"7 7", b"18446744073709551616 7"),
            self.example.replace(b"3 0 1 2", b"3 0 1 3"),
            self.example.replace(b"7 1 0 1 1", b"7 1 1 1 1"),
            self.example.replace(b"0 1 0\n", b"1 0\n"),
            self.example.replace(b"0 1 0\n", b"0 1 0 0\n"),
        ):
            with self.subTest(frame=bad), self.assertRaises(ValueError):
                document(bad, [1])

    def test_quote_is_bound_to_expected_questions_and_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            (wd / "antt/lib/native").mkdir(parents=True)
            (wd / "src").mkdir()
            (wd / "antt-project.json").write_text(json.dumps(settings(wd)))
            data = wd / "closed.ww"
            data.write_bytes(self.example)
            src = wd / "src/Lib.antt"
            src.write_bytes(document(self.example, [0]))
            self.assertEqual(check_binding(wd, data, [0], wd), [0])
            with self.assertRaises(SystemExit):
                check_binding(wd, data, None, wd)
            src.write_bytes(document(self.example, [0, 1]))
            self.assertEqual(check_binding(wd, data, None, wd), [0, 1])
            src.write_bytes(src.read_bytes().replace(b"pub question1 :", b"pub changed :"))
            with self.assertRaises(SystemExit):
                check_binding(wd, data, None, wd)

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle checker")
    def test_native_accepts_only_semantically_bound_claims(self):
        problems = [self.bound, self.hidden]
        trees = proof.check(problems, timeout=300)
        self.assertEqual(trees, [[0], [0]])
        self.assertEqual(proof.check(problems, trees, timeout=300), trees)
        before = proof.receipt(problems, trees)
        self.assertEqual(before["transcript_sha256"], proof.digest(self.example))
        self.hidden.observed = [2]
        with self.assertRaisesRegex(Error, "changed"):
            proof.receipt(problems, trees)
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([self.hidden], timeout=300)
        # Arithmetic alone cannot see the unmarked discriminator.
        self.bound.payment.rows = [(0, 7, set())]
        self.assertEqual(proof.check([self.bound.payment], timeout=300), [[0]])
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([self.bound], timeout=300)
        self.bound.payment.rows = [(0, 7, {0})]
        self.bound.legal = 0
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([self.bound], timeout=300)
