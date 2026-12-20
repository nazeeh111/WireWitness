#!/usr/bin/env python3
"""Check registered channels at RTL and after mapping, then route their complete paths."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness.channel_rtl import emit

DEVELOPMENT = (1, 17, 61)
HELD_OUT = (23, 43, 89, 113, 167)
SEEDS = (*DEVELOPMENT, *HELD_OUT)
CASES = {"axis": 16, "any": 32, "requests": 256}
INFO = json.loads((ROOT / "integration/channel/results.json").read_bytes())


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def run(wd, *cmd):
    p = subprocess.run(
        cmd,
        cwd=wd,
        capture_output=True,
        check=False,
        timeout=240,
        text=True,
        env={**os.environ, "HOME": "."},
    )
    check(p.returncode == 0, f"{cmd[0]} failed\n" + (p.stdout + p.stderr)[-3000:])
    return (p.stdout or p.stderr).strip()


def load(name):
    base = ROOT / "docs/evidence/channel" / name / "bundle"
    table = json.loads((base / "channel.json").read_bytes())
    payload = (json.dumps(table, sort_keys=True, separators=(",", ":")) + "\n").encode()
    sources = {f: (base / f).read_bytes() for f in ("raw.sv", "channel.sv")}
    ref = INFO["experiments"][name]
    check(INFO["native_replay"] and sha256(payload).hexdigest() == ref["inputs"], "Table changed")
    for f, content in sources.items():
        check(sha256(content).hexdigest() == ref[f.replace(".", "_")], f"{f} changed")
    check(len(table["rows"]) == CASES[name], f"Unexpected {name} row count")
    check(table["raw"] == list(range(ref["raw_bits"])), "Expected a raw prefix")
    return table, sources


def prepare(wd, name, mode, table, sources):
    raw = mode in ("raw", "direct", "mux_raw")
    if mode in ("mux_raw", "mux"):
        # Only the choice of implementation changes. The code assignment
        # and event rows are the same as in the deployed LUT4 design.
        plain = emit({k: v for k, v in table.items() if k != "lut4"})
        sources = {f: plain[f].encode() for f in sources}
    nx, ny, ne = (len(table[key]) for key in ("sender", "side", "events"))
    nw = len(table["raw"]) if raw else table["width"]
    dims = {"NX": nx, "NY": ny, "NE": ne, "NW": nw, "NROWS": len(table["rows"])}
    flags = [f"-D{k}={n}" for k, n in dims.items()] + ["-D" + name.upper()]
    if raw:
        flags.append("-DRAW")
    if mode in ("hand", "direct"):
        flags.append("-D" + mode.upper())
    (wd / "registered.sv").write_bytes((HERE / "registered.sv").read_bytes())
    for f, content in sources.items():
        (wd / f).write_bytes(content)
    code = dict(table["encoder"])
    with (wd / "vectors.txt").open("w") as f:
        for x, y, ev in table["rows"]:
            msg = x >> (nx - nw) if raw else code[x]
            print(f"{x:0{nx}b}{y:0{ny}b}{ev:0{ne}b}{msg:0{nw}b}", file=f)
    return dims, flags


def simulate(wd, flags, cells, count):
    # The mapped netlist contains the same internal msg net as the RTL shell.
    source = (
        ["-DMAPPED", "-DNO_ICE40_DEFAULT_ASSIGNMENTS", cells, "mapped.v"]
        if cells
        else ["raw.sv", "channel.sv"]
    )
    run(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "registered_tb",
        "-o",
        "sim",
        "-DTEST",
        *flags,
        *source,
        "registered.sv",
    )
    check(f"PASS {count}" in run(wd, "vvp", "sim").splitlines(), "Incomplete registered simulation")


def synthesize(wd, flags, dims):
    cmd = f"read_verilog -sv {' '.join(flags)} raw.sv channel.sv registered.sv; "
    # Separate mapping forbids ABC from absorbing the sender into the receiver.
    cmd += "synth_ice40 -noflatten -top registered; "
    cmd += "setattr -mod -unset keep_hierarchy; flatten; write_json ice.json; "
    run(wd, "yosys", "-q", "-p", cmd + "write_verilog -noattr mapped.v")
    design = json.loads((wd / "ice.json").read_bytes())["modules"]["registered"]
    bits = {key: val["bits"] for key, val in design["netnames"].items()}
    expected = set()
    for d, q in (("x_in", "x"), ("y_in", "y"), ("e", "events")):
        expected.update(zip(bits[d], bits[q], strict=True))
    luts = Counter()
    for name, cell in design["cells"].items():
        kind = cell["type"]
        if kind == "SB_DFF":
            con = cell["connections"]
            check(con["C"] == bits["clk"], "Unexpected clock")
            expected.remove((con["D"][0], con["Q"][0]))
        elif kind == "SB_LUT4":
            part, _, _ = name.partition(".")
            check(part in ("tx", "rx"), f"Unpartitioned LUT {name}")
            luts[part] += 1
        else:
            check(kind == "$scopeinfo", f"Unexpected primitive {kind}")
    check(not expected and len(set(bits["msg"])) == dims["NW"], "Launch, capture or width changed")
    return {
        "tx_lut4": luts["tx"],
        "rx_lut4": luts["rx"],
        "ff": sum(dims[k] for k in ("NX", "NY", "NE")),
    }


def route(wd, width, split, seed):
    hooks = (HERE / "place_bus.py").read_text()
    (wd / "pre.py").write_text(hooks + f"\nseparate(ctx, {seed})\n")
    (wd / "post.py").write_text(hooks + f"\nmeasure(ctx, {width}, {split}, {seed})\n")
    flags = ["--pre-place", "pre.py"] if split else []
    for file in ("timing.json", "bus.json"):
        (wd / file).unlink(missing_ok=True)
    run(
        wd,
        "nextpnr-ice40",
        "--hx8k",
        "--package",
        "ct256",
        "--placer",
        "sa",
        "--freq",
        "48",
        "--timing-allow-fail",
        "--pcf-allow-unconstrained",
        "--json",
        "ice.json",
        "--report",
        "timing.json",
        "--seed",
        str(seed),
        *flags,
        "--post-route",
        "post.py",
        "-q",
    )
    report = json.loads((wd / "timing.json").read_bytes())
    bus = json.loads((wd / "bus.json").read_bytes())
    (clock,) = report["fmax"].values()
    check(clock["constraint"] == 48, "Missing clock target")
    (path,) = (c["path"] for c in report["critical_paths"] if c["from"] == c["to"])
    check(path[0]["type"] == "clk-to-q" and path[-1]["type"] == "setup", "Bad timing endpoints")
    period = round(sum(p["delay"] for p in path), 3)
    check(abs(period - 1000 / clock["achieved"]) < 0.002, "Unexpected critical path")
    crossing = sum(p["delay"] for p in path if p.get("net") in bus["nets"])
    if split:
        check(bus["min_dx"] >= 19, "Sender and receiver are too close")
    cells = report["utilization"]["ICESTORM_LC"]["used"]
    return [
        cells,
        bus["min_dx"],
        bus["pips"],
        bus["all_pips"],
        bus["max_ns"],
        round(crossing, 3),
        period,
    ]


def routes(wd, width):
    return {
        "free": route(wd, width, False, 1),
        "split": [route(wd, width, True, seed) for seed in SEEDS],
    }


def experiment(name, mode, cells):
    with tempfile.TemporaryDirectory(prefix="ww-map-") as tmp:
        wd = Path(tmp)
        dims, flags = prepare(wd, name, mode, *load(name))
        simulate(wd, flags, None, dims["NROWS"])
        stats = synthesize(wd, flags, dims)
        simulate(wd, flags, cells, dims["NROWS"])
        result = {"bits": dims["NW"], **stats, **routes(wd, dims["NW"])}
        print(name, mode, result, flush=True)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=1)
    args = parser.parse_args()
    check(not args.out.exists(), f"Use a fresh path, {args.out} already exists")
    with tempfile.TemporaryDirectory(prefix="ww-map-") as tmp:
        cells = Path(run(tmp, "yosys-config", "--datdir")) / "ice40/cells_sim.v"
        versions = {
            cmd: run(tmp, cmd, flag).splitlines()[0]
            for cmd, flag in (
                ("yosys", "-V"),
                ("iverilog", "-V"),
                ("vvp", "-V"),
                ("nextpnr-ice40", "--version"),
            )
        }
    summary = {
        "tools": versions,
        "target": "iCE40-HX8K-CT256, 48 MHz, sa, automatic IO",
        "free_seed": 1,
        "split_seeds": SEEDS,
        "held_out": HELD_OUT,
        "inputs": {
            "tables": {name: INFO["experiments"][name]["inputs"] for name in CASES},
            "rtl": {
                f: sha256((HERE / f).read_bytes()).hexdigest()
                for f in ("registered.sv", "place_bus.py")
            },
        },
        "columns": [
            "packed_lc",
            "min_dx",
            "bus_pips",
            "data_pips",
            "max_bus_ns",
            "critical_bus_ns",
            "critical_ns",
        ],
        "rtl_and_mapped_rows_per_design": CASES,
        "designs": {},
    }
    with ThreadPoolExecutor(max_workers=args.jobs) as jobs:
        runs = {}
        for name in CASES:
            modes = ["raw", "hand", "generated"]
            if name == "requests":
                modes += ["direct", "mux_raw", "mux"]
            runs[name] = {mode: jobs.submit(experiment, name, mode, cells) for mode in modes}
        for name, cases in runs.items():
            summary["designs"][name] = {mode: task.result() for mode, task in cases.items()}
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
