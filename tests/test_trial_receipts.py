"""Producer metadata varies with optimization. No other deltas are allowed."""

import json
import sys
import unittest
from base64 import b64decode
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_lanes
import drive_lab as lab
import recovery_lab
from trial_receipts import compare_cases, compare_lab, read_receipts

from wirewitness.common import Error

ARCHIVED = (
    "9664eb2701e2a98ca8a0a2e52a4aebd40e28584494325bb3b78f4b612f3ad90b",
    "941930ad4cda6f77cdabc5804b4fc66955fddf234ffede0b121c1b5f220d52ce",
)
# Reconstruct the alternate ZIP digest from two recorded producer names
# in memory. These fixtures never enter a certificate or hardware check.
OTHER = (
    "10a836b06d7b9af4cd3fa52f6ead511afd8eda9e8293bc1084b33a11797149a5",
    "af35ab9cbfbafd6e2e23fde791ce4a2c02697d0834213b51e9ee729952c19fb2",
)


class ProducerTests(unittest.TestCase):
    def test_every_published_archive(self):
        items = json.loads(
            lab.PAGE.read_bytes().split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0]
        )["items"]
        self.assertEqual([item["slug"] for item in items], list(lab.CASES))
        for item in items:
            with self.subTest(slug=item["slug"]):
                project = lab.project_files(item["slug"])
                old = lab.decode(item["bundle"], project)
                fresh = old.copy()
                doc = json.loads(old["proof.json"])
                doc.update(kernel_sha256=OTHER[0], replay_sha256=OTHER[1])
                fresh["proof.json"] = lab.canonical(doc)
                binding = json.loads(fresh["manifest.json"])["binding"]
                fresh["manifest.json"] = lab.canonical(
                    lab.manifest(binding, {k: fresh[k] for k in lab.FILES})
                )
                changed = lab.inspect(item["slug"], fresh, project)
                self.assertNotEqual(b64decode(changed["bundle"]), b64decode(item["bundle"]))
                compare_lab(old, fresh, (ARCHIVED, OTHER))
                compare_lab(old, old, (ARCHIVED, ARCHIVED))
                for pair in ((OTHER, OTHER), (ARCHIVED, ARCHIVED), (ARCHIVED, OTHER[::-1])):
                    with self.assertRaisesRegex(ValueError, "producer"):
                        compare_lab(old, fresh, pair)
                for name in lab.FILES:
                    with self.assertRaises(ValueError):
                        compare_lab(old, {**fresh, name: fresh[name] + b" "}, (ARCHIVED, OTHER))
                tampered = {**doc, "trees": doc["trees"][:-1]}
                with self.assertRaisesRegex(ValueError, "files, proof"):
                    compare_lab(
                        old, {**fresh, "proof.json": lab.canonical(tampered)}, (ARCHIVED, OTHER)
                    )
                with self.assertRaisesRegex(ValueError, "binding"):
                    compare_lab(old, {**fresh, "manifest.json": b'{"binding":{}}'}, (ARCHIVED, OTHER))

    def test_actual_readback_and_answer_bytes(self):
        page = recovery_lab.PAGE.read_bytes()
        files = recovery_lab.archived_files(page)
        calls = files["readback.sv"]
        replies = (recovery_lab.EXAMPLE / "readings.txt").read_bytes()
        quote = (ROOT / "theory/lanes/Bytes.antt").read_bytes()
        receipt = check_lanes.compare(calls, replies, quote)
        self.assertEqual(receipt["commands"]["block_bytes"], 1559)
        self.assertEqual(receipt["responses"]["block_bytes"], 339)
        for body in (calls, replies):
            for i in (0, len(body) // 2, len(body) - 1):
                changed = body[:i] + bytes([body[i] ^ 1]) + body[i + 1 :]
                with self.subTest(n=len(body), index=i), self.assertRaises(ValueError):
                    if body is calls:
                        check_lanes.compare(changed, replies, quote)
                    else:
                        check_lanes.compare(calls, changed, quote)
        with self.assertRaises(ValueError):
            check_lanes.compare(calls, replies, quote + b" ")
        changed = page.replace(b'"readback.sv":"', b'"readback.sv":"AAAA', 1)
        self.assertNotEqual(page, changed)
        with self.assertRaisesRegex(Error, "Displayed SystemVerilog"):
            recovery_lab.archived_files(changed)
        self.assertEqual(check_lanes.verify()["commands"], receipt["commands"])

    def test_duplicate_fields_are_not_comparable(self):
        for key in ("replay", "kernel", "closed_sha256", "clocks", "compile_ns"):
            first = json.dumps(key) + ":"
            ambiguous = ('{"cases":{"example":{' + first + "0," + first + "1}}}").encode()
            with self.subTest(field=key), self.assertRaisesRegex(Error, "Duplicate JSON key"):
                read_receipts(Mock(read_bytes=Mock(return_value=ambiguous)))

    def test_costs_and_hashes(self):
        old = json.loads((ROOT / "benchmarks/trial/native.json").read_bytes())
        fresh = deepcopy(old)
        for row in fresh["cases"].values():
            row.update(kernel=OTHER[0], replay=OTHER[1])
        compare_cases(old, fresh, (ARCHIVED, OTHER))
        row = fresh["cases"]["mailbox/boolean"]
        for key in ("closed_sha256", "monitor_sha256", "kernel", "replay"):
            value, row[key] = row[key], "0" * 64
            with self.assertRaises(ValueError):
                compare_cases(old, fresh, (ARCHIVED, OTHER))
            row[key] = value
        self.assertEqual(row["report"]["minimum_raw"], 0)
        row["report"]["minimum_raw"] = False
        with self.assertRaises(ValueError):
            compare_cases(old, fresh, (ARCHIVED, OTHER))


if __name__ == "__main__":
    unittest.main()
