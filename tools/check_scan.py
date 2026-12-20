#!/usr/bin/env python3
"""Reproduce the timelines, original captures and downloads in the scan demonstration."""

import argparse
import base64
import sys

from deps import ROOT

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.capture import options
from wirewitness.engine import Project, read_files
from wirewitness.scan import Scan
from wirewitness.scan_viewer import case, render
from wirewitness.spec import load_project, require
from wirewitness.viewer import archive

DIR = ROOT / "integration/axis_scan"
BUNDLES = ROOT / "docs/evidence/axis_scan"
PAGE = ROOT / "docs/scan.html"
CASES = (
    ("refill", "Spill detected", "failure", 6),
    ("empty", "Spill ruled out", "clear", 6),
    ("unresolved", "One reading missing", "ambiguous", None),
    ("bad_refill", "Conflicting capture", "inconsistent", None),
)


def check(update=False):
    project = Project(*load_project(DIR / "project.json"), seconds=360)
    settings = options(project.spec, "axis_bench.probe", skip=1, reset="axis_bench.probe.rst")
    records = []
    for name, label, status, at in CASES:
        source = (DIR / (name + ".vcd")).read_bytes()
        path = BUNDLES / name
        scan = Scan.replay(project, source, settings, path, anchor="reset", target=2, timeout=360)
        report = scan.report()
        claim = report["focus"]
        require(
            claim["sample"] == 2
            and claim["verdict"] == status
            and claim["decided_at"] == at
            and report["samples"] == 8
            and report["proof"] == "rattle",
            f"Unexpected diagnosis for {name}",
        )
        if status == "inconsistent":
            require(report["first_conflict"] == 6, "Wrong conflict position")
        elif status == "ambiguous":
            require(claim["single_reads"] == 5, "Expected five decisive readings")
        files = read_files(path, scan.binding)
        item = case(scan, files, label=label, capture=source)
        require(
            base64.b64decode(item["downloads"]["evidence.zip"]["data"]) == archive(files),
            "Stale experiment archive",
        )
        records.append(item)
        print(name, status, at, report["questions"], "native questions", flush=True)
    page = render(records)
    if update:
        PAGE.write_bytes(page)
    require(page == PAGE.read_bytes(), "Regenerate the capture report with --render")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--render", action="store_true", help="regenerate after checking all four bundles"
    )
    check(parser.parse_args().render)
