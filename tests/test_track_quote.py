"""The standalone terms and the full replay have different scopes."""

import copy
import hashlib
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_track import source

EVIDENCE = ROOT / "docs/evidence/stream_fifo"
RAW = (EVIDENCE / "bundle/track.json").read_bytes()


class TrackQuotationTests(unittest.TestCase):
    def test_emitted_claims_match_both_kernels(self):
        text, names = source(RAW)
        recorded = json.loads((EVIDENCE / "antt.json").read_bytes())
        self.assertEqual(
            set(names),
            {"exact-monitor", "no-finite-window", "memory-bound", "free-history-impossible"},
        )
        self.assertEqual(set(names), set(recorded["statements"]))
        self.assertEqual(hashlib.sha256(text.encode()).hexdigest(), recorded["source"])
        self.assertEqual(hashlib.sha256(RAW).hexdigest(), recorded["track_sha256"])
        self.assertEqual(recorded["extensions"], [])
        self.assertEqual(recorded["kernels"], ["new", "proved"])

    def test_local_drive_number_cannot_substitute_for_a_global_edge(self):
        data = json.loads(RAW)
        for field in ("bad", "repeat", "exit"):
            changed = copy.deepcopy(data)
            if field == "bad":
                # Both are writes, but move 2 comes from an empty FIFO.
                changed["plan"]["pairs"][0]["bad"][1] = 2
            elif field == "repeat":
                changed["lookback"]["repeat"].append([4, 0])
            else:
                changed["lookback"]["exit"][0][0] = 6
            with self.subTest(field=field), self.assertRaises(ValueError):
                source(json.dumps(changed).encode())

    def test_receipt_binds_data_outside_the_abstract_table(self):
        record = json.loads(RAW)
        record["plant"]["moves"][0][-1] ^= 1
        changed = json.dumps(record, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        # Concrete input witnesses are checked by native replay and are
        # not inputs to the mathematical transition relation in AnTT.
        self.assertEqual(source(changed), source(RAW))
        self.assertNotEqual(hashlib.sha256(changed).digest(), hashlib.sha256(RAW).digest())
