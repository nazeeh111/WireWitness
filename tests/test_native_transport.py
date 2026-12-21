"""A native receipt must describe exactly the bytes the checker accepted."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof
from wirewitness.common import Error, Limit, ProcessFailure, digest
from wirewitness.obligations import Problem


def contradiction():
    return Problem("x and not x", ["x"], [2], [(0, 0), (0, 1), (2, 2)], 3)


SPLIT = [1, 0, 0, 0]
ACCEPT = "1 0\n0\n0\nCLOSED\n"


class IssuanceTests(unittest.TestCase):
    def setUp(self):
        self.p = contradiction()
        self.kernel = Path(__file__)
        mock = patch.object(proof, "executable", return_value=self.kernel)
        mock.start()
        self.addCleanup(mock.stop)

    def test_mixed_discovery_rechecks_the_exact_bytes_it_publishes(self):
        other = contradiction()
        other.advice = SPLIT
        group = [self.p, other]
        reply = "1 0\n0\n0\n" + ACCEPT
        with patch.object(proof, "execute", return_value=reply) as request:
            trees = proof.check(group)
        self.assertEqual(request.call_count, 2)
        a, b = request.call_args_list
        self.assertEqual(a.args, b.args)
        self.assertGreaterEqual(a.kwargs["timeout"], b.kwargs["timeout"])
        self.assertEqual(a.kwargs["data"], proof.frame(group))
        self.assertNotEqual(a.kwargs["data"], b.kwargs["data"])
        self.assertEqual(b.kwargs["data"], proof.artifacts(group, trees)["closed.ww"])
        self.assertEqual(digest(b.kwargs["data"]), trees.transcript_hash)

    def test_explicit_replay_and_already_closed_advice_take_one_call(self):
        for args in ([SPLIT], None):
            self.p.advice = SPLIT
            with patch.object(proof, "execute", return_value=ACCEPT) as request:
                checked = proof.check([self.p], args)
            self.assertEqual(request.call_count, 1)
            self.assertEqual(request.call_args.kwargs["data"], proof.frame([self.p], checked))

    def test_inconsistent_echo_or_budget_failure_cannot_create_a_receipt(self):
        for alternate, error in (
            ("0\nCLOSED\n", Error),
            ("1 0\n0\n0\n", Error),
            (Limit("expired"), Limit),
            (ProcessFailure("no", 1, "FUEL"), Error),
        ):
            with (
                self.subTest(second=alternate),
                patch.object(proof, "execute", side_effect=[ACCEPT, alternate]),
                self.assertRaises(error),
            ):
                proof.check([self.p])

    def test_mutated_checked_list_cannot_issue_an_unreplayable_receipt(self):
        self.p.advice = SPLIT
        for replacement in ([], [SPLIT, [0]], [None], [SPLIT[:-1]], [[0]]):
            with self.subTest(replacement=replacement):
                with patch.object(proof, "execute", return_value=ACCEPT):
                    checked = proof.check([self.p], [SPLIT])
                checked[:] = replacement
                with self.assertRaises(Error):
                    proof.artifacts([self.p], checked)

    def test_changed_kernel_during_publication(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "comparison"
            path.write_bytes(b"before")
            calls = []

            def response(*_, **kw):
                calls.append(kw["data"])
                if len(calls) == 2:
                    path.write_bytes(b"after")
                return ACCEPT

            with (
                patch.object(proof, "executable", return_value=path),
                patch.object(proof, "execute", side_effect=response),
                self.assertRaisesRegex(Error, "changed during replay"),
            ):
                proof.check([self.p])


@unittest.skipUnless(proof.executable(), "needs the native Rattle checker")
class NativeReplayTest(unittest.TestCase):
    def test_terminal_only_discovery_echo_fails_real_native_replay(self):
        p = contradiction()
        actual = proof.execute
        sent = []

        def corrupt(*args, **kwargs):
            sent.append(kwargs["data"])
            answer = actual(*args, **kwargs)
            if len(sent) == 1:
                self.assertEqual(answer, ACCEPT)
                return "0\nCLOSED\n"
            return answer

        with (
            patch.object(proof, "execute", side_effect=corrupt),
            self.assertRaisesRegex(Error, "rejected its exported proof"),
        ):
            proof.check([p], timeout=420)
        self.assertEqual(sent, [proof.frame([p]), proof.frame([p], [[0]])])
