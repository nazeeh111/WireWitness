#!/usr/bin/env python3
"""Check the actual table quotation, then require specific false reset claims to fail."""

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_track import source
from deps import check_source


def test(bundle, upstream):
    check_source(upstream)
    record = (bundle / "track.json").read_bytes()
    hardware = (bundle / "monitor.sv").read_bytes()
    item = b"4'd14: {decision, next_state} = 4'd0;"
    if hardware.count(item) != 1:
        raise SystemExit("Expected the vector filter's final zero-input case")
    corrupt = hardware.replace(item, item.replace(b"4'd0;", b"4'd8;"))
    good, names = source(record, hardware)
    damaged, same = source(record, corrupt)
    if names != same or good == damaged:
        raise SystemExit("Expected a changed table value in the same AnTT claims")
    faults = (ROOT / "tests/restart_faults.antt").read_text()
    expected = {
        "case-agreement",
        "pretend-reset",
        "forget-sticky",
        "pulse-left-sticky",
        "valid-during-clear",
        "missed-is-safe",
        "spurious-is-safe",
    }
    with tempfile.TemporaryDirectory(prefix="ww-restart-") as folder:
        wd = Path(folder)
        (wd / "src").mkdir()
        config = {"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}}
        (wd / "antt-project.json").write_text(json.dumps(config))
        for changed, text in enumerate((good, damaged + faults)):
            (wd / "src/Lib.antt").write_text(text)
            run = subprocess.run(
                ["antt", "check", "--no-cache", "--arena-nodes", "4194304", "-j", "1", "src"],
                cwd=wd,
                capture_output=True,
                text=True,
                timeout=360,
                check=False,
            )
            log = run.stdout + run.stderr
            if not changed:
                if run.returncode or "0 rejected, 0 with holes" not in log:
                    raise SystemExit("Unchanged vector filter failed\n" + log[-1200:])
                print("Original asynchronous monitor admitted", flush=True)
            else:
                mismatch = set(re.findall(r"TypeMismatch:[^\n]*?in `([a-z-]+)`", log))
                if run.returncode != 1 or mismatch != expected or "0 with holes" not in log:
                    raise SystemExit(f"Expected seven named errors, found {mismatch}\n" + log[-1200:])
                print("AnTT rejected", ", ".join(sorted(mismatch)))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    args = p.parse_args()
    test(args.bundle, args.upstream.resolve())
