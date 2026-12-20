#!/usr/bin/env python3
"""Check that coherent edits to the AXI frontier fail for the intended reason."""

import argparse
import os
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_horizon_quote import source, stage
from deps import check_source

from wirewitness.common import canonical, digest
from wirewitness.engine import read_files, read_record, write_files


def altered(bundle, folder, change, original, binding):
    if change == "deadline":
        # Two equal starting deadlines already violate the bundle profile.
        # Force that false claim through AnTT independently of the reader.
        return original.replace("starts delayed = (suc zero)", "starts delayed = zero")
    if change == "memory":
        return original.replace("falling old now = not now && old", "falling old now = not now")
    if change == "missing":
        # Keep the candidate value but forget to assert its known bit.
        # Merely filling an unknown with a Boolean cannot certify a verdict.
        return original.replace(
            "sample-3.0.1, true, sample-3.0.3", "sample-3.0.1, false, sample-3.0.3"
        )
    files = read_files(bundle, binding)
    model = read_record(files, "horizon.json")
    report = read_record(files, "report.json")
    frontier = model["frontier"]
    delayed = frontier["bands"][1]
    if change in ("rank", "reverse"):
        cell = [3, 2, 1] if change == "rank" else [2, 3, 1]
        delayed["ranks"][delayed["ranks"].index(cell)][2] = 0
    elif change == "loop":
        # Both new moves are legal. They still agree on the free wires,
        # but the two destinations no longer reproduce the starting pair.
        for i, (key, row) in enumerate((("bad", 13), ("clear", 9))):
            frontier["witnesses"][0][key][3] = row
            report["witnesses"][0]["paths"][i]["moves"][3] = row
    elif change == "event":
        frontier["witnesses"][0]["bad"][2] = 8
        report["witnesses"][0]["paths"][0]["moves"][2] = 8
    elif change == "price":
        delayed["charges"] = [[0, 3]]
        report["bands"][1].update(charges=delayed["charges"], cost=3)
    else:
        raise ValueError(change)
    files["horizon.json"] = canonical(model)
    files["report.json"] = canonical(report)
    write_files(folder / change, binding, files)
    return source(folder / change)[0]


def test(bundle, upstream, antt, keep):
    check_source(upstream)
    original, _, inputs = source(bundle)
    cases = {
        "original": None,
        "rank": "rank-accepted",
        "reverse": "rank-accepted",
        "deadline": "rank-accepted",
        "loop": "forever",
        "event": "conflict",
        "price": "priced",
        "missing": "decodes",
        "memory": "all-gates",
    }
    if keep:
        keep = keep.resolve()
        if keep.is_relative_to(bundle):
            raise SystemExit(
                "Preserve the input manifest. Choose a fresh directory outside the bundle"
            )
        keep.mkdir(parents=True)
    with nullcontext(keep) if keep else tempfile.TemporaryDirectory(prefix="ww-changed-horizon-") as d:
        folder = Path(d)
        project, _ = stage(folder, upstream, original)
        for change, claim in cases.items():
            text = original
            if claim:
                text = altered(bundle, folder, change, original, inputs["binding"])
                if text == original:
                    raise SystemExit(f"{change} never reached AnTT")
            (project / "src/Lib.antt").write_text(text)
            result = subprocess.run(
                [antt, "check", "--no-cache", "--arena-nodes", "4194304", "-j", "1", "src"],
                env={**os.environ, "ANTT_CACHE_DIR": str(folder / "cache")},
                cwd=project,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            log = result.stdout + result.stderr
            if keep:
                (folder / f"{change}.log").write_text(log)
                (folder / f"{change}.antt").write_text(text)
            if claim is None:
                if result.returncode or "0 rejected, 0 with holes" not in log:
                    raise SystemExit("Unchanged AXI quotation failed\n" + log[-1200:])
            elif result.returncode != 1 or f"TypeMismatch: in `{claim}`" not in log:
                raise SystemExit(f"Wrong outcome for {change} (expected {claim})\n" + log[:1200])
            print(
                change,
                digest(text.encode()),
                f"rejected at {claim}" if claim else "admitted",
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument(
        "--keep", type=Path, help="new directory for retained mutations and diagnostics"
    )
    args = parser.parse_args()
    test(args.bundle.resolve(), args.upstream.resolve(), args.antt, args.keep)
