#!/usr/bin/env python3
"""Replay the three channels, then test their generated hardware against the original RTL."""

import argparse
import json
import shutil
import subprocess
import sys
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from run import obtain

from wirewitness.common import canonical, digest
from wirewitness.engine import read_files
from wirewitness.spec import require

SKID = ["s_axis_tvalid", "m_axis_tvalid", "genblk1.temp_m_axis_tvalid_reg"]
REFILL = ["genblk1.store_axis_temp_to_output && genblk1.temp_m_axis_tvalid_reg"]
STORES = [
    "mem_valid && !mem_instr && !mem_ready && high && write",
    "mem_valid && !mem_instr && mem_ready && high && partial",
]


def check_bundle(name, out, replay):
    bundle = ROOT / "docs/evidence/channel" / name / "bundle"
    project = out / (name + ".json")
    send, also = (["high", "mem_wstrb"], STORES) if name == "requests" else (SKID, REFILL)
    cfg = json.loads(project.read_bytes())
    extra = {"axis": ["min-inputs"], "requests": ["lut4"]}.get(name, [])
    binding = json.loads((bundle / "manifest.json").read_bytes())["binding"]
    expected = {
        "netlist": binding["netlist"],  # Only CLI replay reimports the design.
        "project": digest(canonical(cfg)),
        "sources": {f: digest((out / f).read_bytes()) for f in cfg["sources"]},
        "channel": digest(canonical([send, also, *extra])),
    }
    data = read_files(bundle, expected)
    if replay:
        cmd = [sys.executable, "-B", ROOT / "ww", "encode", project, "--send", *send]
        for expr in also:
            cmd.extend(["--also", expr])
        cmd.extend("--" + key for key in extra)
        cmd.extend(["--replay", bundle, "--timeout", "540", "--json"])
        report = json.loads(subprocess.check_output(cmd, cwd=out))
        require(report["binding"] == expected and report["proof"] == "rattle", "Replay failed")
        if name == "axis":
            require(
                report["sender_minimum"] == 3 and report["sender_inputs"] == SKID,
                "Expected all three local inputs at the minimum crossing width",
            )
        if name == "requests":
            require(
                report["lut4"]
                == {
                    "sender": {"lut4": 3, "depth": 2},
                    "receiver": {"lut4": 4, "depth": 2},
                    "raw": {"lut4": 5, "depth": 2},
                },
                "Expected the shared-predicate implementation",
            )
    record = json.loads(data["channel.json"])
    for file in ("channel.sv", "raw.sv"):
        (out / file).write_bytes(data[file])
    return record


def simulate(name, out):
    cpu = name == "requests"
    sources = (
        ["picorv32.v", ROOT / "benchmarks/pico_bus.sv", "requests.sv"] if cpu else ["axis_register.v"]
    )
    bench = HERE / ("requests_tb.sv" if cpu else "axis_tb.sv")
    cmd = ["iverilog", "-g2012", "-s", "channel_tb", "-o", "sim"]
    if name == "any":
        cmd.append("-DANY")
    subprocess.run(cmd + sources + ["channel.sv", "raw.sv", bench], cwd=out, check=True, timeout=120)
    process = subprocess.run(
        ["vvp", "sim"], cwd=out, text=True, timeout=120, capture_output=True, check=False
    )
    log = process.stdout + process.stderr
    (out / "simulation.log").write_text(log)
    require(process.returncode == 0, f"Simulation failed for {name}\n{log[-700:]}")
    require("CHANNEL PASS" in log.splitlines(), f"Incomplete {name} simulation")
    if cpu:
        bad = subprocess.run(
            ["vvp", "sim", "+wrong_region"],
            cwd=out,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
        failure = bad.stdout + bad.stderr
        (out / "wrong_region.log").write_text(failure)
        require(
            bad.returncode != 0 and "Encoded mismatch at CPU phase 1" in failure,
            "Wrong high-address tap was missed or failed for a different reason",
        )

    def rows(prefix):
        return [
            list(map(int, line.split()[1:])) for line in log.splitlines() if line.startswith(prefix)
        ]

    return rows("ROW "), rows("CPU ")


def bounds(rows, clique, nbits):
    # A different common receiver word may witness each pair of sender words.
    edges = {
        tuple(sorted((x, z)))
        for (x, y, e, _), (z, w, f, _) in combinations(rows, 2)
        if y == w and e != f
    }
    require(set(combinations(clique, 2)) <= edges, "Missing lower-bound witness")
    require(
        any(x == z and e != f for (x, _, e, _), (z, _, f, _) in combinations(rows, 2)),
        "This sample never needs side information",
    )
    raw = min(mask.bit_count() for mask in range(1 << nbits) if all((x ^ z) & mask for x, z in edges))
    return {"raw_bits": raw, "clique": clique, "encoded_bits": (len(clique) - 1).bit_length()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/channel-integration")
    parser.add_argument("--cache", type=Path, default=ROOT / "build/upstream")
    parser.add_argument(
        "--simulation-only",
        action="store_true",
        help="skip native CLI replay for trusted development bundles only",
    )
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    meta = json.loads((ROOT / "benchmarks/sources.json").read_bytes())
    summary = {"native_replay": not args.simulation_only, "sources": {}, "experiments": {}}
    if args.simulation_only:
        print("Development simulation only. Native replay skipped.", flush=True)
    for name, count, clique in [
        ("axis", 16, [0, 6]),
        ("any", 32, [0, 1, 6, 7]),
        ("requests", 256, [15, 16, 17, 31]),
    ]:
        directory = out / name
        directory.mkdir()
        cpu = name == "requests"
        source = meta["picorv32" if cpu else "axis_register"]
        file = Path(source["file"]).name
        (directory / file).write_text(obtain(source, args.cache))
        summary["sources"][file] = source["sha256"]
        examples = ROOT / "src/wirewitness/examples"
        if cpu:
            shutil.copyfile(examples / "requests.sv", directory / "requests.sv")
        cfg = name + ".json"
        shutil.copyfile((examples if cpu else HERE) / cfg, directory / cfg)
        record = check_bundle(name, directory, not args.simulation_only)
        rows, trace = simulate(name, directory)
        codes = dict(record["encoder"])
        require(
            len(rows) == count and sorted(row[:3] for row in rows) == sorted(record["rows"]),
            f"{name} RTL and projected table disagree",
        )
        require(all(codes[x] == code for x, _, _, code in rows), "Sender code mismatch")
        result = bounds(rows, clique, len(record["sender"]))
        require(
            result["raw_bits"] == len(record["raw"]) and result["encoded_bits"] == record["width"],
            f"{name} width mismatch",
        )
        if cpu:
            observed = [row[1:] for row in trace]
            require(len(trace) == 18 and all(row in rows for row in observed), "Unexpected CPU trace")
            require(bounds(observed, clique, 5) == result, "CPU trace does not witness both bounds")
            result.update(cpu_rows=len(trace), cpu_samples=trace, wrong_region_rejected=True)
        print(
            f"{name}  {count} rows  {result['raw_bits']} raw bits  {result['encoded_bits']} encoded",
            flush=True,
        )
        summary["experiments"][name] = {
            "rows": count,
            "inputs": digest(canonical(record)),
            "channel_sv": digest((directory / "channel.sv").read_bytes()),
            "raw_sv": digest((directory / "raw.sv").read_bytes()),
            **result,
        }
    (out / "results.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
