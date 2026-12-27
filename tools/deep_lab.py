#!/usr/bin/env python3
"""Package and replay the installed two-lane OpenTitan filter experiment."""

import argparse
import tempfile
from pathlib import Path

from allocation_lab import HERE, ROOT, materialize, unpack

from wirewitness import allocation_viewer
from wirewitness.allocation import MAX_FILES, Allocation
from wirewitness.common import canonical, digest, parse_json
from wirewitness.engine import Project, manifest, read_files
from wirewitness.spec import load_project, require

DEEP = ROOT / "integration/erasures/deep"
PAGE = ROOT / "docs/deep.html"
EXPERIMENT = "delayed-input.zip"


def sources():
    return {
        "project.json": (DEEP / "project.json").read_bytes(),
        "README.md": (DEEP / "replay.md").read_bytes(),
        **{k: (HERE / k).read_bytes() for k in ("prim_filter.sv", "LICENSE", "NOTICE")},
        "WIREWITNESS-LICENSE.txt": (ROOT / "LICENSE").read_bytes(),
        "WIREWITNESS-NOTICE.txt": (ROOT / "docs/evidence/NOTICE").read_bytes(),
    }


def check(files, study):
    curve = study["curves"]["e1"]
    report = parse_json(files["report.json"].decode())
    proof = parse_json(files["proof.json"].decode())
    require(
        set(files) == set(curve["sha256"]) | {"proof.json", "report.json"}
        and all(digest(files[k]) == h for k, h in curve["sha256"].items())
        and all(
            report[k] == curve[k]
            for k in ("binding", "cuts", "points", "proof", "questions", "status")
        )
        and proof["kernel_sha256"] == curve["kernel_sha256"]
        and report["eda"] == curve["validation"]
        and report["mapping"] == study["mapping"]["standalone"]["e1"]
        and (report["delay"], report["history"], report["control"]["erasures"]) == (127, 7, 1),
        "Published evidence must come from the measured one-erasure curve",
    )
    return report


def build(base, path, study):
    subject = Project(*load_project(base / "project.json"), seconds=600)
    obj = Allocation.replay(subject, path, timeout=600)
    files = read_files(path, subject.binding, max_files=MAX_FILES)
    check({k: v for k, v in files.items() if k != "report.html"}, study)
    return allocation_viewer.render(obj, files, project=sources())


def extract(study):
    names = set(study["curves"]["e1"]["sha256"]) | {"proof.json", "report.json"}
    data, items = unpack(PAGE, EXPERIMENT, sources(), names)
    files = {k: items["evidence/" + k] for k in names}
    report = check(files, study)
    require(
        items["evidence/manifest.json"] == canonical(manifest(report["binding"], files))
        and data["report"] == report
        and data["captures"] is None
        and data["transcript"] == digest(files["closed.ww"])
        and set(data["downloads"]) == {EXPERIMENT, "b96-monitor.sv", "b127-monitor.sv"}
        and all(
            data["downloads"][key] == allocation_viewer._download(files[key])
            for key in data["downloads"]
            if key != EXPERIMENT
        ),
        "Displayed experiment differs from the evidence",
    )
    return data, items


def compare_short(items, folder):
    """Both filters have the same price rows. Their other proof obligations differ."""
    receipt = parse_json((ROOT / "docs/evidence/erasure-quotes.json").read_text())
    inputs = receipt["quotes"]["filter"]["inputs"]
    short = (folder / "closed.ww").read_bytes()
    long = items["evidence/closed.ww"]

    def matrices(raw):
        return [line for line in raw.splitlines() if line.startswith(b"0 0 515 ")]

    rows = matrices(short)
    require(
        digest(short) == inputs["closed.ww"]
        and inputs["binding"] != parse_json(items["evidence/report.json"].decode())["binding"]
        and short != long
        and rows == matrices(long)
        and [len(row) for row in rows] == [1515, 1595],
        "Expected identical price matrices on two distinct filter subjects",
    )
    print("Matched both price matrices on the four- and 128-stage filters")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", type=Path, help="the measured Linux deep study directory")
    mode.add_argument("--render", action="store_true", help="regenerate the shell offline")
    mode.add_argument("--replay", action="store_true", help="reconstruct the full download")
    mode.add_argument("--compare-short", type=Path, help="replayed four-stage filter bundle")
    args = parser.parse_args()
    study = parse_json((DEEP / "results.json").read_text())["data"]
    if args.build:
        PAGE.write_bytes(build(args.build, args.build / "e1", study))
    data, items = extract(study)
    if args.compare_short:
        compare_short(items, args.compare_short)
    if args.render:
        PAGE.write_bytes(allocation_viewer.page(data))
    if args.replay:
        with tempfile.TemporaryDirectory(prefix="ww deep ") as tmp:
            root = Path(tmp)
            materialize(root, items)
            require(
                build(root, root / "evidence", study) == PAGE.read_bytes(), "Different deep report"
            )
    print(PAGE.name, len(items), "files,", data["downloads"][EXPERIMENT]["sha256"])


if __name__ == "__main__":
    main()
