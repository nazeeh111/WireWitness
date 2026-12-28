"""Negative controls for reading bounds beyond pairwise separation."""

import json
import tempfile
import unittest
from copy import deepcopy
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from test_trial import EDA, PAIR, closes, trial_fixture

from wirewitness import proof, trial_cover, trial_separation
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import manifest, read_files
from wirewitness.trial import Trial
from wirewitness.trial_claims import cover_bound
from wirewitness.trial_model import Campaign


def branches(paths):
    """Choose a branch at reset, then repeat its last word forever."""
    moves = []
    fresh = 1
    for code, path in enumerate(paths):
        here = 0
        for word in path:
            moves.append((here, word, 0, fresh, code if here == 0 else 0))
            here = fresh
            fresh += 1
        moves.append((here, path[-1], 0, here, 0))
    return Campaign(max(x[1] for x in moves).bit_length(), [0], moves, "boolean")


def boot(n=3, slots=2):
    # Any request in the setup window. Then the forced 'denied' word.
    moves = [(s, w, int(w == n), s + 1, w) for s in range(slots) for w in range(n + 1)]
    moves.append((slots, n, 1, slots, 0))
    return Campaign(n.bit_length(), [0], moves, "boolean")


def forged(c):
    doc = trial_cover.propose(c, 2, Budget())
    # Each mask in this final state witnesses a different history.
    missed = deepcopy(doc)
    missed["frontier"][2].pop()
    yield "low prefix", missed
    over = deepcopy(doc)
    over["layers"].insert(0, [[7, 0]])
    yield "Missing residual", over
    wrong = deepcopy(doc)
    wrong["layers"][0][0][1] = 3
    yield "pivot outside", wrong
    high = deepcopy(doc)
    high["frontier"][2] = [15]
    yield "Missing residual", high


class CoverTests(unittest.TestCase):
    def check_case(self, c, old, lower):
        packed = trial_separation.check(c, trial_separation.choose(c))
        self.assertEqual(packed, old)
        cert = trial_cover.propose(c, packed, Budget())
        result = trial_cover.check(c, cert)
        self.assertEqual(result.lower, lower)
        self.assertTrue(closes(cover_bound(c, result)))
        self.assertIsNone(trial_cover.propose(c, lower, Budget()))
        return cert

    def test_irreducible_examples(self):
        self.check_case(branches([(0, 1), (1, 2), (2, 0)]), 1, 2)
        self.check_case(branches([(0, 1), (1, 2), (2, 0), (3, 4), (4, 5), (5, 3)]), 2, 4)
        # Six faults correspond to K4 edges. Four stars and three
        # perfect matchings allow every pair, yet no two sets suffice.
        edges = list(combinations(range(4), 2))
        stars = [[j for j, pair in enumerate(edges) if v in pair] for v in range(4)]
        self.check_case(branches(stars + [[0, 5], [1, 4], [2, 3]]), 1, 3)

    def test_merge_and_first_rise(self):
        doc = self.check_case(boot(), 2, 3)
        self.assertEqual(doc["frontier"], [[0], [1, 2, 4], [3, 5, 6]])
        self.assertEqual(doc["layers"], [[[7, 0]], [[15, 3]]])

    def test_malformed_or_unsound(self):
        c = boot()
        for why, bad in forged(c):
            with self.subTest(why=why):
                with self.assertRaisesRegex(Error, why):
                    trial_cover.check(c, bad)
                self.assertFalse(closes(cover_bound(c, trial_cover.decode(c, bad))))
        doc = trial_cover.propose(c, 2, Budget())
        for bad in (
            None,
            {},
            dict(doc, lower=99),
            dict(doc, layers=[]),
            dict(doc, layers=[[[7, 0]]]),
            dict(doc, layers=[[[15, False]]]),
            dict(doc, layers=[[[15, 0], [15, 1]]]),
            dict(doc, frontier=[[0], [True], [7]]),
            dict(doc, frontier=[[], [7], [7]]),
            dict(doc, frontier=[[0], [2, 1], [7]]),
            dict(doc, frontier=[[0], [16], [7]]),
        ):
            with self.subTest(bad=bad), self.assertRaises(Error):
                trial_cover.check(c, bad)

    def test_limits_do_not_upgrade_a_bound(self):
        c = boot()
        with self.assertRaises(Limit):
            trial_cover.propose(c, 2, Budget(-1))
        with patch.object(trial_cover, "MAX_WORK", 1):
            self.assertIsNone(trial_cover.propose(c, 2, Budget()))
            with self.assertRaisesRegex(Error, "replay limits"):
                trial_cover.check(c, {"frontier": [[0], [7], [7]], "layers": [[[15, 0]]]})
        self.assertIsNone(trial_cover.propose(boot(32), 2, Budget()))
        self.assertIsNone(trial_cover.propose(boot(13, 6), 2, Budget()))

    @unittest.skipUnless(PAIR, "requires both Rattle programs")
    def test_native_rejects_bad_induction_and_bad_children(self):
        c = boot()
        good = trial_cover.check(c, trial_cover.propose(c, 2, Budget()))
        self.assertTrue(proof.check([cover_bound(c, good)]).replay_hash)
        for why, bad in forged(c):
            with self.subTest(why=why), self.assertRaisesRegex(Error, "did not close"):
                proof.check([cover_bound(c, trial_cover.decode(c, bad))])

    @unittest.skipUnless(EDA and PAIR, "requires HDL tools and both Rattle programs")
    def test_boot_window_native_export_and_replay(self):
        p = trial_fixture("boot_window")
        x = Trial(p, keep_pins=True)
        x.certify()
        x.validate(120)
        report = x.report()
        self.assertEqual((report["clocks"], report["minimum_raw"], report["read_lower"]), (6, 0, 3))
        self.assertTrue(report["clock_optimal"] and report["read_optimal"])
        self.assertEqual(len(report["separated_flips"]), 2)
        self.assertEqual(report["read_bound_method"], "prefix_cover")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "boot"
            x.save(out)
            with patch.object(trial_cover, "propose", side_effect=AssertionError("search")):
                self.assertEqual(Trial.replay(p, out, 120).files(), x.files())
            data = read_files(out, p.binding)
            rec = json.loads(data["trial.json"])
            rec["prefix_cover"]["frontier"][-1].pop()
            data["trial.json"] = canonical(rec)
            (out / "trial.json").write_bytes(data["trial.json"])
            (out / "manifest.json").write_bytes(canonical(manifest(p.binding, data)))
            with self.assertRaises(Error):
                Trial.replay(p, out, 120)
        # The legacy record remains a valid, weaker result without new proof fields.
        legacy = dict(x.record)
        del legacy["prefix_cover"]
        old = Trial(p, record=legacy)
        old.certify()
        self.assertEqual(old.report()["read_lower"], 2)
        self.assertNotIn("read_bound_method", old.report())
        self.assertFalse(old.report()["read_optimal"])


if __name__ == "__main__":
    unittest.main()
