#!/usr/bin/env python3
"""Compare four existing Horizon bundles with the unmodified OpenTitan filter."""
# SPDX-License-Identifier: Apache-2.0

import argparse
import hashlib
import json
import os
import subprocess
from collections import Counter
from itertools import product
from pathlib import Path

BENCH = Path(__file__).with_name("filter_window_tb.sv").resolve()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def expected(enabled, delay):
    """Count binary input histories. Enable is independent of storage."""
    counts = Counter(
        dict.fromkeys(
            ["runs", "samples", "decisions", "rises", "falls", "bypassed", "reports", "canceled"], 0
        )
    )
    for state, length in [*[(None, i) for i in range(6)], *[(s, 5) for s in range(16)]]:
        prefix = "" if state is None else str(state >> 3) * 4 + f"{state & 7:03b}"
        copies = 1 if enabled else 2**length
        for tail in product("01", repeat=length):
            raw = prefix + "".join(tail)
            counts["runs"] += copies
            counts["samples"] += copies * len(raw)
            counts["decisions"] += copies * max(0, len(raw) - (1 if delay else 3))
            value = "0"
            for t in range(3, len(raw)):
                word = raw[t - 3 : t + 1]
                if word == "1111" and value == "0":
                    counts["rises"] += copies
                    if not enabled and t >= len(prefix):
                        counts["bypassed"] += copies // 2
                    counts["canceled" if delay and t + 1 == len(raw) else "reports"] += copies
                    value = "1"
                if word == "0000" and value == "1":
                    counts["falls"] += copies
                    value = "0"
    return counts


def check(root, bundles, dest, name, delay):
    enabled = name == "enabled"
    key = name + str(delay)
    bundle = bundles / key
    case = json.loads((root / "benchmarks/horizon/protocol.json").read_bytes())["cases"][name]
    source = root / case["file"]
    source_sha = sha(source.read_bytes())
    pins = (root / "benchmarks/horizon/sources.txt").read_text().splitlines()
    if f"{source_sha}  {case['file']}" not in pins:
        raise ValueError("The OpenTitan RTL differs from the pinned input")
    project = json.dumps(case["project"], sort_keys=True, separators=(",", ":")) + "\n"
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    report = json.loads((bundle / "report.json").read_bytes())
    binding, monitor = report["binding"], report["monitor"]
    rtl = ["monitor.sv", "instrumented.sv"] + (["attached.sv"] if enabled else [])
    hashes = {f: sha((bundle / f).read_bytes()) for f in ["report.json", *rtl]}
    if any(hashes[f] != manifest["files"][f] for f in hashes):
        raise ValueError(f"{key}: mismatched manifest")
    if not (
        binding == manifest["binding"]
        and binding["project"] == sha(project.encode())
        and binding["sources"] == {source.name: source_sha}
        and report["event"] == "!stored_value_q && update_stored_value && filter_i"
        and report["reset"] == {"active": 0, "signal": "rst_ni"}
        and case["project"]["parameters"] == {"AsyncOn": 0, "Cycles": 4}
        and report["semantics"] == "sliding_window"
        and report["lookback"] == "finite"
        and report["sampling_phase"] == "before_rising_edge"
        and report["implement"] == monitor["delay"] == delay
        and monitor["kind"] == "window"
        and monitor["valid"] == "warm"
        and monitor.get("previous_samples", 0) == (0 if delay else 3)
        and report["assume"] == (["enable_i"] if enabled else [])
    ):
        raise ValueError(f"{key}: unexpected project or implementation")

    folder = dest / key
    folder.mkdir()

    def run(log, command, failure=False):
        result = subprocess.run(
            command,
            cwd=folder,
            env={**os.environ, "HOME": "."},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=240,
            check=False,
        )
        (folder / log).write_text(result.stdout)
        if result.returncode != int(failure):
            raise RuntimeError(f"Unexpected exit in {folder / log}\n{result.stdout}")
        return result.stdout

    run(
        "compile.log",
        [
            "iverilog",
            "-g2012",
            "-s",
            "filter_window_tb",
            "-o",
            "sim",
            f"-Pfilter_window_tb.ENABLED={int(enabled)}",
            f"-Pfilter_window_tb.DELAY={delay}",
            *(["-DALSO_ATTACHED"] if enabled else []),
            source,
            *(bundle / f for f in rtl),
            BENCH,
        ],
    )
    text = run("simulation.log", ["vvp", "sim"])
    (line,) = [s for s in text.splitlines() if s.startswith("PASS ")]
    actual = {k: int(v) for k, v in (item.split("=") for item in line.split()[1:])}
    want = expected(enabled, delay)
    if actual != dict(want):
        raise ValueError(f"{key}: wrong coverage {actual} vs {want}")
    if not enabled:
        log = run("gated.log", ["vvp", "sim", "+gate"], failure=True)
        if "alarm mismatch en=0 expected=1 got=0" not in log:
            raise ValueError(f"{key}: wrong negative control failure")
    print(key, line, flush=True)
    return {"counts": actual, "sha256": hashes, "gated_alarm_rejected": None if enabled else True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", type=Path, help="parent of bypass0, bypass1, enabled0, enabled1")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="WireWitness source checkout")
    parser.add_argument("--out", type=Path, required=True, help="fresh results directory")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    results = {}
    for profile, delay in product(("bypass", "enabled"), (0, 1)):
        results[profile + str(delay)] = check(
            args.root.resolve(), args.bundles.resolve(), args.out, profile, delay
        )
    (args.out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")
