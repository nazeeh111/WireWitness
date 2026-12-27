"""Reject incomplete distributions before executing an extracted program."""

import copy
import gzip
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import check_evidence
import check_release
import release
import replay_sources


class ReleaseTests(unittest.TestCase):
    def test_package_bazel_and_citation_versions(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("MODULE.bazel", "pyproject.toml"):
            text = (root / name).read_text()
            self.assertIn(f'version = "{release.VERSION}"', text)
        versions = [
            s for s in (root / "CITATION.cff").read_text().splitlines() if s.startswith("version:")
        ]
        self.assertEqual(versions, [f"version: {release.VERSION}"])

    def test_each_replay_unit_and_input_are_bound_to_the_binary(self):
        files = replay_sources.sources()
        tree = {name: (b, 0o644) for name, b in files.items()}
        receipt = json.loads((release.ROOT / "docs/evidence/replay.json").read_bytes())
        # Synthetic payload isolates the release checks from the native platform.
        sample = b"release check fixture"
        receipt["steps"][-1]["sha256"] = release.digest(sample)
        release.checked_build(tree, sample, receipt, replay=True)
        for key in ("units", "sources"):
            for name in receipt[key]:
                changed = copy.deepcopy(receipt)
                changed[key][name] = "0" * 64
                with self.subTest(name=name), self.assertRaises(SystemExit):
                    release.checked_build(tree, sample, changed, replay=True)
        with self.assertRaises(SystemExit):
            release.checked_build(tree, sample + b".", receipt, replay=True)
        with self.assertRaises(SystemExit):
            release.checked_build(tree, sample, receipt)
        rewritten = copy.deepcopy(receipt)
        name = "replay/src/main.rt"
        data = files[name].replace(b"io::read(0", b"io::read(2")
        rewritten["sources"][name] = release.digest(data)
        with self.assertRaisesRegex(SystemExit, "Assembled replay program"):
            release.checked_build({**tree, name: (data, 0o644)}, sample, rewritten, replay=True)

    def test_build_steps_require_ordered_interfaces_and_both_proof_digests(self):
        for name in ("rattle", "replay"):
            receipt = check_evidence.read(check_evidence.EVIDENCE / (name + ".json"))
            steps = receipt["steps"]
            release.check_steps(receipt)
            with self.assertRaises(SystemExit):
                release.check_steps({**receipt, "cached_logic": "false"})
            for invalid in (
                steps[-2:],
                [steps[1], steps[0], *steps[2:]],
                [*steps[:-2], {"kind": "theorem", "crate": "witness"}, steps[-1]],
                [*steps[:-1], {**steps[-1], "sha256": "wrong"}],
                [*steps[:-1], {**steps[-1], "sha256": "z" * 64}],
            ):
                with self.subTest(name=name, step=invalid[-1]), self.assertRaises(SystemExit):
                    release.check_steps({**receipt, "steps": invalid})

    def test_fresh_intermediate_must_match_its_digest(self):
        receipt = check_evidence.read(check_evidence.EVIDENCE / "replay.json")
        with TemporaryDirectory() as folder:
            work = Path(folder)
            for step in receipt["steps"][:-1]:
                name = step["crate"] + (".rti" if step["kind"] == "interface" else ".theorem")
                (work / name).write_bytes(name.encode())
                step["sha256"] = release.digest(name.encode())
            release.check_steps(receipt, work=work)
            (work / "witness.theorem").write_bytes(b"changed")
            with self.assertRaisesRegex(SystemExit, "witness.theorem"):
                release.check_steps(receipt, work=work)

    def test_replay_mutations_match_the_actual_program_edits(self):
        units = replay_sources.assemble(replay_sources.sources())
        receipt = check_evidence.read(check_evidence.EVIDENCE / "replay-changes.json")
        check_evidence.check_mutations(receipt, units)
        edits = receipt["mutations"]
        for changed in (
            {},
            {**edits, "extra": edits["descriptor"]},
            {**edits, "descriptor": {**edits["descriptor"], "phase": "verdict"}},
            {**edits, "descriptor": {**edits["descriptor"], "sha256": edits["status"]["sha256"]}},
        ):
            with self.assertRaisesRegex(SystemExit, "mutation inventory"):
                check_evidence.check_mutations({**receipt, "mutations": changed}, units)

    def test_notice_inventory_and_contents(self):
        name = "LICENSE"
        data = b"redistribution terms"
        paths = release.digest(json.dumps([name]).encode())
        contents = release.digest(json.dumps({name: release.digest(data)}).encode())
        with (
            TemporaryDirectory() as tmp,
            patch.multiple(release, NOTICE_PATHS=paths, NOTICE_CONTENTS=contents),
        ):
            root = Path(tmp)
            with self.assertRaisesRegex(SystemExit, "inventory"):
                release.notice_files(root)
            (root / name).write_bytes(data)
            self.assertEqual(release.notice_files(root), {name: data})
            (root / name).write_bytes(b"changed")
            with self.assertRaisesRegex(SystemExit, "contents"):
                release.notice_files(root)
            (root / "scratch").write_bytes(b"unrelated")
            # Stop before opening files in an unexpected directory.
            with (
                patch.object(Path, "read_bytes", side_effect=AssertionError),
                self.assertRaisesRegex(SystemExit, "inventory"),
            ):
                release.notice_files(root)

    def test_archive_reproducible_and_checked_before_smoke(self):
        wanted = {"ww": (b"entry", 0o755), "src/main.py": (b"source", 0o644)}
        with (
            TemporaryDirectory() as tmp,
            patch.object(check_release, "files", side_effect=lambda **kwargs: wanted.copy()),
            patch.object(check_release, "smoke") as smoke,
        ):
            root = Path(tmp)
            a, b = root / "one", root / "two"
            release.pack(a, wanted)
            release.pack(b, dict(reversed(wanted.items())))
            self.assertEqual(a.read_bytes(), b.read_bytes())
            changes = {
                "missing": {"ww": wanted["ww"]},
                "extra": {**wanted, "unrelated": (b"more", 0o644)},
                "mode": {**wanted, "ww": (b"entry", 0o644)},
                "changed": {**wanted, "ww": (b"ENTRY", 0o755)},
            }
            for name, files in changes.items():
                with self.subTest(name=name):
                    archive = root / name
                    release.pack(archive, files)
                    with self.assertRaises(SystemExit):
                        check_release.check(archive)
            raw = a.read_bytes()
            tar = gzip.decompress(raw)
            trailers = {
                "missing": raw[:-8],
                "checksum": raw[:-8] + bytes([raw[-8] ^ 1]) + raw[-7:],
                "unexpected": raw + b"junk",
                "short record": gzip.compress(tar[:-512]),
                "nonzero padding": gzip.compress(tar[:-1] + b"x"),
            }
            for name, damaged in trailers.items():
                b.write_bytes(damaged)
                with self.subTest(trailer=name), self.assertRaisesRegex(SystemExit, "Invalid archive"):
                    check_release.check(b)
            smoke.assert_not_called()
            check_release.check(a)
            smoke.assert_called_once()
            package, workspace = smoke.call_args.args
            self.assertEqual(package.parent, workspace.parent)
            self.assertNotEqual(package, workspace)
