"""Paired iCE40 mapping and location-unconstrained routing of the actual DUTs."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

from measure import HERE, ROOT, inputs, sha

SEEDS = (1, 7, 29)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def run(wd, *cmd):
    p = subprocess.run(
        cmd,
        cwd=wd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=300,
        check=False,
    )
    if p.returncode:
        raise ValueError(f"Failed {cmd[0]}\n{p.stdout[-1200:]}")
    return p.stdout


def replay(widths, trial, out):
    """Regenerate the monitor and harness before sending either to synthesis."""
    project = inputs(out, *widths)
    verified = run(
        out,
        sys.executable,
        ROOT / "ww",
        "trial",
        project,
        "--replay",
        trial / "cube",
        "--json",
        "--timeout",
        "300",
    )
    r = json.loads(verified)
    check(r["proof"] == "rattle" and r.get("keep_pins") and r["eda"]["attachment"], "Missing checks")
    for name in ("monitor.sv", "attached.sv"):
        contents = (trial / "cube" / name).read_bytes()
        check(
            contents == (trial / "boolean" / name).read_bytes(), "Fault families changed monitor RTL"
        )
        (out / name).write_bytes(contents)


def implementation(out, widths, installed):
    a, b = widths
    top = "ww_attached" if installed else "adapter"
    extra = " monitor.sv attached.sv" if installed else ""
    params = "" if installed else f" -chparam IN_BITS {a} -chparam OUT_BITS {b}"
    script = (
        f"read_verilog -sv -defer axis_adapter.v adapter.sv{extra}\n"
        f"hierarchy -check -top {top}{params}\n"
        f"synth_ice40 -top {top} -json net.json\n"
    )
    (out / "map.ys").write_text(script)
    run(out, "yosys", "-Q", "-s", "map.ys")
    mapped = (out / "net.json").read_bytes()
    module = json.loads(mapped)["modules"][top]
    counts = Counter(c["type"] for c in module["cells"].values())
    pins = sum(len(p["bits"]) for p in module["ports"].values())
    expected = 5 + a + 6 + b + b // 8 + (3 if installed else 0)
    check(pins == expected, "Changed top-level interface")
    routes = []
    for seed in SEEDS:
        run(
            out,
            "nextpnr-ice40",
            "--hx8k",
            "--package",
            "ct256",
            "--json",
            "net.json",
            "--freq",
            "48",
            "--seed",
            str(seed),
            "--report",
            "placed.json",
            "--pcf-allow-unconstrained",
            "--timing-allow-fail",
        )
        record = json.loads((out / "placed.json").read_bytes())
        check((out / "net.json").read_bytes() == mapped, "Changed placement input")
        cells = record["utilization"]
        check(cells["SB_IO"]["used"] == pins, "Incorrect pin count")
        (clock,) = record["fmax"].values()
        check(clock["constraint"] == 48 and clock["achieved"] > 0, "Missing timing path")
        routes.append(
            {
                "seed": seed,
                "logic_cells": cells["ICESTORM_LC"]["used"],
                "global_buffers": cells["SB_GB"]["used"],
                "mhz": round(clock["achieved"], 3),
            }
        )
    return {
        "top": top,
        "pins": pins,
        "lut4": counts["SB_LUT4"],
        "flops": sum(n for k, n in counts.items() if k.startswith("SB_DFF")),
        "ram": sum(n for k, n in counts.items() if k.startswith("SB_RAM")),
        "script": sha(script.encode()),
        "routes": routes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    dest = args.out.resolve()
    dest.mkdir(exist_ok=False, parents=True)
    result = {
        "part": "hx8k-ct256",
        "target_mhz": 48,
        "yosys": run(dest, "yosys", "-V").strip(),
        "nextpnr": run(dest, "nextpnr-ice40", "--version").strip(),
        "driver": sha((HERE / "route.py").read_bytes()),
        "designs": {},
    }
    for pair in ((8, 64), (64, 8)):
        name = f"{pair[0]}x{pair[1]}"
        folder = dest / name
        replay(pair, args.study.resolve() / name, folder)
        row = {
            "hashes": {
                n: sha((folder / n).read_bytes())
                for n in ("adapter.sv", "axis_adapter.v", "attached.sv", "monitor.sv")
            }
        }
        for label in ("baseline", "installed"):
            row[label] = implementation(folder, pair, label == "installed")
            print(name, label, row[label], flush=True)
        result["designs"][name] = row
    (dest / "routes.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
