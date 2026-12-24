#!/usr/bin/env python3
"""Rebuild fixed-latency AXI-Lite observers and compare with an event queue."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic_ns

ROOT = Path(__file__).resolve().parents[2]
AXI = ROOT / "integration/axil_write"
sys.path[:0] = [str(AXI), str(ROOT / "src")]

import check_observer as observer
import check_spaced as queue
from check_observer import require, save, sha

from wirewitness.validation import ice40

# Controls, overlap with the general table method, then long shift lines.
SHORT = [(1, 1), (4, 3), (6, 3), (7, 3), (8, 3), (8, 8), (10, 10), (16, 3), (32, 3)]
LONG = [(d, cap) for d in (64, 128) for cap in (1, 3, 8, 10)]
QUICK = [(4, 3), (128, 3)]
SEEDS = (1, 7, 29)
SUBJECTS = ("horizon.json", "closed.ww", "monitor.sv", "attached.sv", "step.sv", "step.ys")
# One fresh parent per measurement. Linux reports KiB, Darwin bytes.
# The largest child high-water mark is not a sum over processes.
MEASURE = """
import resource, subprocess, sys
subprocess.run(sys.argv[1:], check=True, timeout=900)
rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
print(rss if sys.platform == "darwin" else (rss * 1024))
"""


def read(path):
    return json.loads(path.read_bytes())


def run(args):
    start = monotonic_ns()
    p = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            MEASURE,
            sys.executable,
            "-B",
            ROOT / "ww",
            "horizon",
            AXI / "payload.json",
            *args,
            "--timeout",
            "480",
            "--json",
        ],
        text=True,
        capture_output=True,
        check=False,
        timeout=960,
    )
    elapsed = monotonic_ns() - start
    require(not p.returncode, f"{args} failed\n{p.stderr[-3000:]}")
    report, rss = p.stdout.rstrip().rsplit("\n", 1)
    return json.loads(report), {"elapsed_ns": elapsed, "peak_child_bytes": int(rss)}


def hardware(bundle, delay):
    """Simulate and, where tractable, directly compare with the original DUT."""
    with tempfile.TemporaryDirectory() as tmp:
        wd = Path(tmp)
        for name in (observer.DUT, observer.MITER, observer.TB):
            shutil.copyfile(AXI / name, wd / name)
        for name in ("monitor.sv", "attached.sv"):
            shutil.copyfile(bundle / name, wd / name)
        # The original four-clock tails can be cancelled before they deliver
        # a positive response on a long pipeline. Preserve the coverage gate.
        tb = wd / observer.TB
        marker = "        // Blocked offers"
        source = tb.read_text()
        require(source.count(marker) == 1, "Stimulus insertion point changed")
        tb.write_text(
            source.replace(marker, "        reset_all; target; repeat (D+1) tick(0);\n" + marker)
        )
        result = {"testbench": sha(tb)}
        direct = [observer.DUT, "monitor.sv", "attached.sv"]
        modes = {"attached": direct, "independent_clear": ["-DRESTART", observer.DUT, "monitor.sv"]}
        for label, names in modes.items():
            counts, _ = observer.simulate(wd, delay, names)
            result[label] = {"sim": counts}
            if delay in (1, 4, 10):
                result[label]["pdr"] = observer.prove(wd, delay, names)
        if delay in (4, 10):
            result["integrated"] = observer.map_device(wd, direct, "ww_attached")
            result["mapped_pdr"] = observer.prove(wd, delay, [observer.DUT, "mapped.v"], library=True)
        return result


def count(d):
    # Choose k pulse locations after removing the two mandatory zeroes
    # between consecutive ones. No recurrence or observer imports.
    return 1 + sum(math.comb(d - 2 * (k - 1), k) for k in range(1, (d + 2) // 3 + 1))


def widths(d, cap):
    # Enumerate feasible coverage slices with each integer storage budget.
    costs = [(k, (count(k) - 1).bit_length()) for k in range(1, cap + 1)]
    seen = {0: {0}}
    for budget in range(1, d + 1):
        parts = {n + k for k, price in costs for n in seen.get(budget - price, ()) if n + k <= d}
        if d in parts:
            return budget
        seen[budget] = parts
    raise ValueError("Unit partition missing")


def profile(base, bundle, d, cap, route):
    report, build = run(
        [
            "--from-horizon",
            base,
            "--implement",
            str(d),
            "--pulse-block",
            str(cap),
            "--synth",
            "-o",
            bundle,
        ]
    )
    replay, check = run(["--replay", bundle])
    require(
        report == read(bundle / "report.json") and replay == {**report, "mapping": None},
        "Changed report on native replay",
    )
    require(
        report["proof"] == "rattle"
        and report["monitor"]["pulse_scope"] == "reportable_events"
        and report["bands"][report["monitor"]["band"]]["cost"] == 2,
        "Wrong deployment contract",
    )
    proof = read(bundle / "proof.json")
    # Replaying the stored frontier must not replace or skip any of its obligations.
    before = (base / "closed.ww").read_bytes().splitlines()[1:]
    after = (bundle / "closed.ww").read_bytes().splitlines()[1:]
    first = next(
        i for i, q in enumerate(proof["questions"]) if q["label"].startswith("Resolve each pulse")
    )
    require(first > 0 and before[:first] == after[:first], "Changed frontier proof prefix")
    m = report["monitor"]
    stats = {
        "delay": d,
        "cap": cap,
        "states": m["minimum_states"],
        "minimum_bits": m["minimum_bits"],
        "data_bits": m["data_bits"],
        "registers": m["state_bits"],
        "obligations": len(proof["questions"]),
        "pulse_gates": sum(q["gates"] for q in proof["questions"][first:]),
        "pulse_leaves": sum((len(t) + 2) // 3 for t in proof["trees"][first:]),
        "checker_sha256": proof["kernel_sha256"],
        "mapping": report["mapping"],
        "eda": report["eda"],
        "compile": build,
        "replay": check,
        "sha256": {name: sha(bundle / name) for name in SUBJECTS},
        "queue": queue.check(bundle, controls=d in (4, 10)),
        "controller": hardware(bundle, d),
    }
    if route and (d, cap) in LONG:
        stats["routes"] = []
        for seed in SEEDS:
            actual = ice40((bundle / "monitor.sv").read_text(), route=True, seed=seed, timeout=240)
            stats["routes"].append(actual.pop("route"))
            require(actual == stats["mapping"], "Unexpected map before routing")
    return stats


def inputs():
    files = [
        observer.DUT,
        observer.MITER,
        observer.TB,
        "payload.json",
        "check_spaced.py",
        "check_observer.py",
    ]
    return {name: sha(AXI / name) for name in files}


def verify(data, cases, route):
    require(data["inputs"] == inputs() and data["protocol_pdr"] == "proved", "Different protocol")
    profiles = data["profiles"]
    require(set(profiles) == {f"d{d}cap{k}" for d, k in cases}, "Incomplete pulse sweep")
    for name, p in profiles.items():
        d, cap = p["delay"], p["cap"]
        q, hw = p["queue"], p["controller"]
        require(
            name == f"d{d}cap{cap}"
            and q["delay"] == d
            and p["states"] == str(count(d))
            and p["minimum_bits"] == (count(d) - 1).bit_length()
            and sum(q["partition"]) == d
            and all(1 <= k <= cap for k in q["partition"])
            and sum((count(k) - 1).bit_length() for k in q["partition"])
            == p["data_bits"]
            == widths(d, cap)
            and p["registers"] == p["data_bits"] + d.bit_length() + 1,
            f"Bad memory bound at {name}",
        )
        require(
            q["monitor_sha256"] == p["sha256"]["monitor.sv"]
            and p["sha256"]["attached.sv"] == queue.ATTACHED
            and p["eda"]["block_relation"] == "all_binary_transitions"
            and p["eda"]["dut_preservation"]["dut_output_bits"] == 74
            and p["eda"]["yosys_step_checks"] == 2
            and q["queue_refinement"]["outcome"] == "proved",
            f"Missing refinement at {name}",
        )
        for label in ("attached", "independent_clear"):
            require(
                hw[label]["sim"]["alarms"] > 0 and hw[label]["sim"]["cancelled"] > 0,
                f"Missing alarm or cancellation at {name}",
            )
            if d in (1, 4, 10):
                require(hw[label]["pdr"] == "proved", f"Missing direct PDR at {name}")
        if d in (4, 10):
            require(
                hw["mapped_pdr"] == "proved"
                and len(q["mutations"]) == 3
                and all(c["outcome"] == "counterexample" for c in q["mutations"].values()),
                f"Missing controls at {name}",
            )
        if route and (d, cap) in LONG:
            require(
                [r["seed"] for r in p["routes"]] == list(SEEDS)
                and all(r["clock_mhz"] for r in p["routes"]),
                f"Missing routes at {name}",
            )


def compare(recorded, fresh, route):
    # Hardware, transcript, counts and logical outcomes must agree. Timing
    # and process measurements vary, as can the identity of a local checker.
    for name, p in fresh["profiles"].items():

        def stable(row):
            return {
                k: v
                for k, v in row.items()
                if k not in ("compile", "replay", "checker_sha256", "routes")
            }

        target = recorded["profiles"][name]
        require(stable(target) == stable(p), f"Different hardware or proof at {name}")
        if route and "routes" in target:
            require(
                [t["logic_cells"] for t in target["routes"]]
                == [t["logic_cells"] for t in p["routes"]],
                f"Different placed logic at {name}",
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="new directory for bundles and results")
    mode.add_argument("--audit", action="store_true", help="check the archived results")
    mode.add_argument("--compare", type=Path, help="compare a fresh study with the archive")
    parser.add_argument("--base", type=Path, default=ROOT / "build/legal-data/axil_d4-legal")
    parser.add_argument(
        "--quick", action="store_true", help="only D4 and D128 with three-sample blocks"
    )
    parser.add_argument("--route", action="store_true", help="also place and route D64 and D128")
    args = parser.parse_args()
    cases = QUICK if args.quick else SHORT + LONG
    if args.out:
        require(args.base.is_dir(), "Build the D4 observer first with make access-study")
        args.out.mkdir(parents=True)
        results = {"inputs": inputs(), "protocol_pdr": queue.protocol(), "profiles": {}}
        for d, k in cases:
            name = f"d{d}cap{k}"
            print(f"Checking {name}", flush=True)
            p = results["profiles"][name] = profile(args.base, args.out / name, d, k, args.route)
            print(p["data_bits"], "data bits,", p["mapping"]["lut4"], "LUT4", flush=True)
            save(args.out / "results.json", results)
        verify(results, cases, args.route)
    else:
        archive = read(Path(__file__).with_name("pulse-results.json"))
        verify(archive, SHORT + LONG, True)
        require(
            all(
                v["checker_sha256"] == archive["tools"]["checker_sha256"]
                for v in archive["profiles"].values()
            ),
            "Unexpected historical checker",
        )
        if args.compare:
            fresh = read(args.compare / "results.json")
            verify(fresh, cases, args.route)
            compare(archive, fresh, args.route)
    print("Pulse counts, partitions and controller results agree.")


if __name__ == "__main__":
    main()
