#!/usr/bin/env python3
"""Make coherent changes to the public evidence. The emitted AnTT claims must fail."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from deps import check_source
from scan_bundle import source

from wirewitness.common import canonical
from wirewitness.engine import read_files, read_record, write_files

AXIS = ROOT / "docs/evidence/axis_scan"


def forged(path, change):
    bundle = AXIS / ("bad_refill" if change == "conflict" else "refill")
    raw = json.loads((bundle / "manifest.json").read_bytes())
    binding = raw["binding"]
    files = read_files(bundle, binding)
    report = read_record(files, "report.json")
    scan = read_record(files, "scan.json")
    focus = report["focus"]
    detail = scan["detail"]
    if change == "clock":
        # Keep the relative delay unchanged. The absolute decision
        # column must itself be linked to the mathematical verdict.
        focus["decided_at"] = 5
        files["timeline.csv"] = files["timeline.csv"].replace(b"failure,6,4", b"failure,5,4")
    elif change == "opponent":
        detail["failure"][2] = detail["clear"][2]
    elif change == "polarity":
        for obj in (focus, detail):
            obj["nearest"][0]["failure_if"] ^= 1
    elif change == "omission":
        for obj in (focus, detail):
            obj["nearest"].pop()
            obj["single_reads"] -= 1
    elif change == "conflict":
        report["first_conflict"] = 5
    else:
        raise ValueError(change)
    files["scan.json"] = canonical(scan)
    files["report.json"] = canonical(report)
    write_files(path, binding, files)
    text, claims, _ = source(path)
    original, heads, _ = source(bundle)
    if original == text or heads != claims:
        raise SystemExit(f"Mutation {change} did not reach the intended claim")
    return text


def test(upstream):
    check_source(upstream)
    with tempfile.TemporaryDirectory(prefix="ww-changed-scan-") as d:
        folder = Path(d)
        config = {"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}}
        (folder / "antt-project.json").write_text(json.dumps(config))
        (folder / "src").mkdir()
        for change in (None, "clock", "opponent", "polarity", "omission", "conflict"):
            text = forged(folder / change, change) if change else source(AXIS / "refill")[0]
            (folder / "src/Lib.antt").write_text(text)
            p = subprocess.run(
                ["antt", "check", "--no-cache", "--arena-nodes", "4194304", "-j", "1", "src"],
                cwd=folder,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            log = p.stdout + p.stderr
            if not change:
                if p.returncode or "0 rejected, 0 with holes" not in log:
                    raise SystemExit("Unchanged scan failed\n" + log[-1200:])
                print("Unchanged scan admitted", flush=True)
            elif p.returncode != 1 or "TypeMismatch:" not in log:
                raise SystemExit(f"Expected a type mismatch for {change}\n" + log[-1200:])
            else:
                print(f"{change} rejected by AnTT", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    test(parser.parse_args().upstream.resolve())
