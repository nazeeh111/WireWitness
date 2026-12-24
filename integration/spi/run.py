"""Replay three registered SPI questions against unmodified Nandland RTL."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic_ns

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PIN = "535a1e9b8f7cd4129fc72620bf7e827711b8bd4c86858842b91b6ac40e28811f"
CASES = ("overdue", "idle_high", "last_pair")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def run(wd, *args, mutant=False, allow_limit=False):
    env = {**os.environ, "TMPDIR": "."} if args[0] == "yosys" else None
    job = subprocess.run(
        args, cwd=wd, text=True, capture_output=True, timeout=1500, check=False, env=env
    )
    if allow_limit and job.returncode == 3 and job.stderr.startswith("Limit reached"):
        raise SearchLimit(job.stderr.strip())
    if mutant:
        require(
            job.returncode != 0 and "Attached monitor mismatch" in job.stdout,
            "The delayed probe escaped detection or failed unexpectedly",
        )
    elif job.returncode:
        raise RuntimeError(f"{args!r}\n{job.stdout[-512:]}\n{job.stderr}")
    return job.stdout


class SearchLimit(Exception):
    """A failed bounded search has no proof and no verified implementation."""


def measured(wd, *args, **kw):
    """A single CLI invocation, including its child tools."""
    rss = sys.platform == "linux" and Path("/usr/bin/time").is_file()
    command = ["/usr/bin/time", "-q", "-f", "%M", "-o", "peak.kib", "--"] if rss else []
    start = monotonic_ns()
    output = run(wd, *command, *args, **kw)
    entry = {"elapsed_ns": monotonic_ns() - start}
    if rss:
        entry["peak_kib"] = int((wd / "peak.kib").read_text())
    return json.loads(output), entry


def simulate(wd, k, bundle=None, *, mutant=False):
    args = [
        "iverilog",
        "-g2012",
        "-s",
        "spi_tb",
        f"-Pspi_tb.K={k}",
        "-o",
        "sim.vvp",
        "SPI_Master.v",
        "hand.sv",
        "spi_tb.sv",
    ]
    if bundle:
        wrapper = bundle / "attached.sv"
        if mutant:
            text = wrapper.read_text()
            tap = ".probe({o_RX_DV, i_SPI_MISO})"
            require(text.count(tap) == 1, "Expected MISO on the first probe bit")
            wrapper = wd / "delayed.sv"
            wrapper.write_text(
                text.replace(tap, ".probe({o_RX_DV, delayed})").replace(
                    "ww_monitor ww_observer",
                    "reg delayed; always @(posedge i_Clk) delayed <= i_SPI_MISO;\n"
                    "    ww_monitor ww_observer",
                )
            )
        args.insert(1, "-DATTACHED")
        args.extend([bundle / "monitor.sv", wrapper])
    run(wd, *args)
    log = run(wd, "vvp", "sim.vvp", mutant=mutant)
    if not mutant:
        counts = next(line.split()[1:] for line in log.splitlines() if line.startswith("PASS "))
        return dict(zip(("edges", "replies", "valid", "alarms"), map(int, counts), strict=True))


def hand_map(wd, k):
    # Same standalone synth_ice40 pass as --synth. No DUT or testbench.
    run(
        wd,
        "yosys",
        "-Q",
        "-p",
        f"read_verilog -sv hand.sv; chparam -set K {k} hand; "
        "synth_ice40 -top hand -json hand.json; tee -o stats.json stat -json",
    )
    cells = read(wd / "stats.json")["design"]["num_cells_by_type"]
    return {
        "ff": sum(v for n, v in cells.items() if n.startswith("SB_DFF")),
        "lut4": cells.get("SB_LUT4", 0),
        "carry": cells.get("SB_CARRY", 0),
        "ram": sum(v for n, v in cells.items() if n.startswith("SB_RAM")),
        "cells": cells,
    }


def check_bundle(wd, k, bundle, built, replay, expected, observed, minimized):
    require(built == read(bundle / "report.json"), "CLI and report disagree")
    require(
        replay.get("mapping") is None and replay | {"mapping": built["mapping"]} == built,
        "Verified report differs from the build",
    )
    require(built["proof"] == "rattle" and built["status"] == "observable", "Missing verdict")
    require(
        built["binding"]["sources"] == {"SPI_Master.v": sha(wd / "SPI_Master.v")}, "Wrong RTL digest"
    )
    eda = built["eda"]
    require(
        eda["attachment"]["dut_ports"] == 10 and eda["dut_preservation"]["dut_output_bits"] == 12,
        "Missing DUT checks",
    )
    require(built["metrics"]["history_ff"] == expected["shift_bits"], "Unexpected history")
    require(simulate(wd, k, bundle) == observed, "Simulation counts changed")
    record = {
        key: built[key]
        for key in (
            "proof",
            "certificate_path",
            "mapping",
            "pins",
            "metrics",
            "method",
            "eda",
            "proof_questions",
        )
    }
    files = ["closed.ww", "monitor.sv", "attached.sv"]
    if minimized:
        require(eda["state_relation"] == "all_binary_transitions", "No state relation")
        memory = record["memory"] = built["memory"]
        require(
            all(memory[key] == expected[key] for key in ("data_bits", "data_states")),
            "Different minimum",
        )
        files += ["reference.sv", "relation.sv"]
        run(
            wd,
            "iverilog",
            "-g2012",
            "-s",
            "probes",
            f"-Pprobes.K={k}",
            "-o",
            "free.vvp",
            "probes.sv",
            "hand.sv",
            bundle / "monitor.sv",
        )
        count = memory["data_states"]
        require(
            f"DISTINCT {count}" in run(wd, "vvp", "free.vvp").splitlines(),
            "Incorrect response to distinguishing histories",
        )
        record["distinct_alarm_sequences"] = count
        if k == 1:
            simulate(wd, k, bundle, mutant=True)
            record["delayed_miso_rejected"] = True
    record["sha256"] = {f: sha(bundle / f) for f in files}
    record["kernel_sha256"] = read(bundle / "proof.json")["kernel_sha256"]
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="fresh output directory")
    parser.add_argument("--root", type=Path, default=ROOT, help="WireWitness source checkout")
    parser.add_argument(
        "--full-model", action="store_true", help="require joint proofs for both longer windows too"
    )
    parser.add_argument(
        "--counters",
        action="store_true",
        help="add the run-length follow-up, including a forced nonmatch",
    )
    args = parser.parse_args()
    protocol = read(HERE / "protocol.json")
    require(sha(HERE / "protocol.json") == PIN, "Protocol drift")
    up = protocol["upstream"]
    require(
        sha(HERE / "SPI_Master.v") == up["rtl_sha256"]
        and sha(HERE / "LICENSE") == up["notice_sha256"],
        "Source or notice drift",
    )
    out = args.out.resolve()
    out.mkdir(parents=True)
    files = ("SPI_Master.v", "LICENSE", "spi_tb.sv", "hand.sv", "probes.sv")
    for name in files:
        shutil.copyfile(HERE / name, out / name)
    results = {
        "protocol_sha256": PIN,
        "full_model_required": list(CASES) if args.full_model else ["last_pair"],
        "inputs": {name: sha(out / name) for name in files},
        "yosys": run(out, "yosys", "-V").splitlines()[0],
        "iverilog": run(out, "iverilog", "-V").splitlines()[0],
        "cases": {},
    }
    limits = []
    ww = [sys.executable, "-B", args.root.resolve() / "ww"]
    for k, name in enumerate(CASES):
        case = protocol["cases"][name]
        project = out / (name + ".json")
        cfg = protocol["base"] | case["project"]
        project.write_text(json.dumps(cfg, indent=2) + "\n")
        original = simulate(out, k)
        row = results["cases"][name] = {"simulation": original, "hand": hand_map(out, k)}
        variants = {"shift": [], "min": ["--min-data"]}
        if args.counters:
            variants["counter"] = ["--counter"]
        for implementation, build in variants.items():
            print(name, implementation, flush=True)
            bundle = out / (name + "-" + implementation)
            flags = ["--timeout", "180", "--json"]
            if name in results["full_model_required"]:
                flags.append("--full-model")
            minimized = implementation != "shift"
            try:
                info, building = measured(
                    out,
                    *ww,
                    "build",
                    project,
                    *flags,
                    *build,
                    "--synth",
                    "-o",
                    bundle,
                    allow_limit=True,
                )
            except SearchLimit as exc:
                row[implementation] = {"limit": str(exc), "exit_code": 3}
                limits.append(bundle.name)
                print(bundle.name, exc, flush=True)
                continue
            replay, replaying = measured(out, *ww, "verify", project, bundle, *flags)
            output = row[implementation] = check_bundle(
                out, k, bundle, info, replay, case["expected"], original, minimized
            )
            output["build"] = building
            output["replay"] = replaying
            if name in results["full_model_required"]:
                require(info["certificate_path"] == "optimum", "Joint verdict missing")
            if implementation == "counter":
                matched = "counter" in info["memory"]
                require(matched == (k < 2), "Unexpected recognition outcome")
                if "limit" not in row["min"]:
                    baseline = out / (name + "-min")
                    a = read(baseline / "experiment.json")
                    b = read(bundle / "experiment.json")
                    b["memory"].pop("counter", None)
                    require(a == b, "Changing implementation changed the state problem")
                    old = (baseline / "closed.ww").read_bytes().splitlines()[1:]
                    new = (bundle / "closed.ww").read_bytes().splitlines()[1:]
                    require(
                        new[: len(old)] == old and len(new) == len(old) + matched,
                        "Expected an extra arithmetic proof only for matched counters",
                    )
                    if not matched:
                        require(
                            sha(bundle / "monitor.sv") == sha(baseline / "monitor.sv"),
                            "Fallback hardware unexpectedly changed",
                        )
            if minimized and "limit" not in row["shift"]:
                baseline = read(out / (name + "-shift") / "experiment.json")["detector"]
                gate = read(bundle / "experiment.json")["detector"]
                require(gate == baseline, "Comparing different detector functions")
        (out / "results.json").write_text(json.dumps(results, sort_keys=True, indent=2) + "\n")
    if limits:
        print("No verdict for", ", ".join(limits), file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
