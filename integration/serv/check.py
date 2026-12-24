#!/usr/bin/env python3
"""Independent simulation, short PDR and long placement on trusted SERV exports."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from run import HERE, PROJECTS, hash_file, require, save, trials

DUT = "serv_aligner.v"
METRICS = [
    "edges",
    "clears",
    "wraps",
    "stalls",
    "advances",
    "completions",
    "strays",
    "alarms",
    "cancelled",
]
PDR = """read_verilog -sv -noautowire {files} miter.sv
hierarchy -check -top serv_miter -chparam D 4 -chparam TEST {test}
proc
flatten
memory_map
opt_clean
check -assert
select -assert-any serv_miter/t:$dff
select -assert-none serv_miter/t:*latch* serv_miter/t:*ff* serv_miter/t:$dff %d %u
select -assert-none serv_miter/t:$dff serv_miter/r:CLK_POLARITY=1'1 %d serv_miter/r:CLK_POLARITY=1 %d
select -assert-none serv_miter/t:$dff serv_miter/w:clk %co1:+[$dff,CLK] %d
formalff -clk2ff -ff2anyinit
opt; techmap; opt; dffunmap; aigmap; setundef -anyseq; opt_clean
formalff -anyinit2ff -fine
check -assert
write_aiger -zinit -map miter.map miter.aig
"""


def execute(wd, *args, fault=False):
    job = subprocess.run(
        args,
        cwd=wd,
        timeout=480,
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "TMPDIR": ".", "HOME": "."},
    )
    require((job.returncode != 0) == fault, f"Unexpected {args[0]} result\n{job.stdout[-1000:]}")
    return job.stdout


def prove(wd, files, test=0, fault=False):
    (wd / "pdr.ys").write_text(PDR.format(files=" ".join(files), test=test))
    execute(wd, "yosys", "-q", "-s", "pdr.ys")
    signals = (wd / "miter.map").read_text().splitlines()
    outputs = [s.split()[3] for s in signals if s.startswith("output ")]
    widths = {
        "clk": 1,
        "rst": 1,
        "rearm": 1,
        "i_ibus_cyc": 1,
        "i_wb_ibus_ack": 1,
        "i_ibus_adr": 32,
        "i_wb_ibus_rdt": 32,
    }
    inputs = {(s.split()[3], int(s.split()[2])) for s in signals if s.startswith("input ")}
    require(
        outputs == ["mismatch"] and inputs == {(p, j) for p, n in widths.items() for j in range(n)},
        "Changed AIG interface",
    )
    header = (wd / "miter.aig").read_bytes().split(b"\n", 1)[0].split()
    require(len(header) == 6 and header[4] == b"1", "Unexpected output count or constraints")
    p = execute(wd, "yosys-abc", "-s", "-c", "read_aiger miter.aig; pdr")
    if fault:
        match = re.search(r"asserted in frame (\d+)", p)
        require(match and "Property proved." not in p, p[-1000:])
        return int(match[1])
    require("Property proved." in p and "Verification of invariant" in p, p[-1000:])
    return "proved"


def simulate(wd, files, test, delay, *, fault=False):
    execute(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "serv_tb",
        f"-Pserv_tb.TEST={test}",
        f"-Pserv_tb.D={delay}",
        "-o",
        "bench.vvp",
        *files,
        "miter.sv",
        "sim.sv",
    )
    p = execute(wd, "vvp", "bench.vvp", fault=fault)
    if fault:
        failure = re.search(r"pre-edge mismatch at (\d+)", p)
        require(failure, p[-1000:])
        return int(failure[1])
    values = next(line for line in p.splitlines() if line.startswith("PASS ")).split()[1:]
    return dict(zip(METRICS, map(int, values), strict=True))


def physical(wd, test, mapping):
    # Route one fixed netlist on three seeds. On the same binary cell
    # models, run the exact pressure schedule with an independent clear.
    script = (
        "read_verilog -sv monitor.sv; synth_ice40 -top ww_monitor -json ice.json; "
        "tee -o stats.json stat -json; write_verilog -noattr mapped.v"
    )
    execute(wd, "yosys", "-q", "-p", script)
    cells = json.loads((wd / "stats.json").read_bytes())["design"]["num_cells_by_type"]
    require(cells == mapping["cells"], "Standalone remap changed")
    sim = simulate(wd, ["-DREARM", DUT, "cells_sim.v", "mapped.v"], test, 64)
    routes = []
    for seed in (1, 7, 29):
        execute(
            wd,
            "nextpnr-ice40",
            "--hx8k",
            "--package",
            "ct256",
            "--json",
            "ice.json",
            "--freq",
            "48",
            "--seed",
            str(seed),
            "--report",
            "route.json",
            "--pcf-allow-unconstrained",
            "--timing-allow-fail",
        )
        r = json.loads((wd / "route.json").read_bytes())
        use = r["utilization"]
        clocks = r["fmax"]
        require(len(clocks) == 1, "Expected a single clock")
        freq = next(iter(clocks.values()))["achieved"]
        require(
            math.isfinite(freq) and freq > 0 and use["ICESTORM_RAM"]["used"] == mapping["ram"],
            "RAM or clock mismatch",
        )
        routes.append(
            {
                "seed": seed,
                "cells": use["ICESTORM_LC"]["used"],
                "ram": use["ICESTORM_RAM"]["used"],
                "io": use["SB_IO"]["used"],
                "mhz": round(freq, 3),
            }
        )
    return {"mapped": sim, "routes": routes}


def signatures(wd, test):
    """Collect pre-edge history, code at 6 and replies 6–9 directly from Icarus."""
    execute(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "serv_cuts",
        f"-Pserv_cuts.TEST={test}",
        "-o",
        "cuts.vvp",
        DUT,
        "monitor.sv",
        "attached.sv",
        "cuts.sv",
    )
    rows = [
        list(map(int, line.split()[1:]))
        for line in execute(wd, "vvp", "cuts.vvp").splitlines()
        if line.startswith("CUT ")
    ]
    validate(rows, test)
    return rows


def validate(rows, test):
    """Distinct response functions on common continuations force distinct states."""
    size = (16, 8, 24)[test]
    continuations = (1, 1, 2)[test]
    traces, tails, replies = {}, {}, {}
    for label, choice, prefix, code, sticky, suffix, reply in rows:
        require(
            sticky == int(test == 0) and choice in range(continuations), "Changed cut or continuation"
        )
        require(
            traces.setdefault(label, (prefix, code)) == (prefix, code), "Prefix changed with suffix"
        )
        require(tails.setdefault(choice, suffix) == suffix, "No common future readings")
        require((label, choice) not in replies and 0 <= reply < 16, "Invalid reply")
        replies[label, choice] = reply
    require(len(traces) == size and len(replies) == size * continuations, "Missing records")
    require(
        all(len(set(column)) == size for column in zip(*traces.values(), strict=True)),
        "Aliased prefix or code",
    )
    answers = {tuple(replies[k, j] for j in range(continuations)) for k in traces}
    require(len(answers) == size, "Indistinguishable replies")


def evaluate(wd, bundle, test, delay, summary):
    for file in ("monitor.sv", "attached.sv", "instrumented.sv"):
        shutil.copyfile(bundle / file, wd / file)
        require(hash_file(wd / file) == summary["sha256"][file], f"Changed {file}")
    direct = [DUT, "monitor.sv", "attached.sv"]
    data = {"simulation": {}, "faults": {}}
    for mode, files in (
        ("attached", direct),
        ("flat", ["-DFLAT", DUT, "monitor.sv", "instrumented.sv"]),
        ("restart", ["-DREARM", DUT, "monitor.sv"]),
    ):
        data["simulation"][mode] = simulate(wd, files, test, delay)
        if delay == 4:
            data.setdefault("pdr", {})[mode] = prove(wd, files, test)
    require(data["simulation"]["attached"] == data["simulation"]["flat"], "Changed flat attachment")
    if delay == 4:
        data["cuts"] = signatures(wd, test)
    if delay == 64:
        data.update(physical(wd, test, summary["mapping"]))
        require(data["mapped"] == data["simulation"]["restart"], "Changed mapped observer")
    wrapper = wd / "attached.sv"
    original = wrapper.read_text()
    for label, old, new in (
        ("address", ".i_ibus_adr(i_ibus_adr)", ".i_ibus_adr(~i_ibus_adr)"),
        ("aliased_tap", "o_wb_ibus_adr[2], i_ibus_adr[2]", "i_ibus_adr[2], i_ibus_adr[2]"),
    ):
        require(original.count(old) == 1, "Mutation site changed")
        wrapper.write_text(original.replace(old, new))
        result = {"edge": simulate(wd, direct, test, delay, fault=True)}
        if delay == 4:
            result["pdr_frame"] = prove(wd, direct, test, fault=True)
        data["faults"][label] = result
    wrapper.write_text(original)
    return data


def study(folder):
    stored = json.loads((folder / "results.json").read_bytes())
    require(
        all(hash_file(HERE / name) == v for name, v in stored["inputs"].items()), "Changed SERV input"
    )
    with TemporaryDirectory(dir=folder, ignore_cleanup_errors=True) as tmp:
        wd = Path(tmp)
        for f in (DUT, "sim.sv", "miter.sv", "cuts.sv"):
            shutil.copyfile(HERE / f, wd / f)
        library = Path(execute(wd, "yosys-config", "--datdir").strip()) / "ice40/cells_sim.v"
        shutil.copyfile(library, wd / "cells_sim.v")
        result = {
            "inputs": {
                f: hash_file(wd / f) for f in (DUT, "sim.sv", "miter.sv", "cuts.sv", "cells_sim.v")
            },
            "tools": {
                name: execute(wd, name, flag).splitlines()[0]
                for name, flag in (("iverilog", "-V"), ("yosys", "-V"), ("nextpnr-ice40", "--version"))
            },
            "protocol_pdr": prove(wd, ["-DRULES", DUT]),
            "profiles": {},
        }
        for key, name, d, _ in trials():
            if set(stored["trials"]) == {"stray-ram"} and key != "stray-ram":
                continue
            row = stored["trials"][key]
            if d is None or row["status"] == "limit":
                continue
            require(row["status"] == "replayed", "No replayed monitor")
            print("Checking", key, flush=True)
            result["profiles"][key] = evaluate(wd, folder / key, PROJECTS.index(name), d, row)
    require(not any(p.is_file() and p.stat().st_size for p in wd.rglob("*")), "Study files remain")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    out = args.folder / "hardware.json"
    require(not out.exists(), "Choose a fresh check directory")
    result = study(args.folder.resolve())
    save(out, result)
    print(f"SERV protocol passed. Checked {len(result['profiles'])} exported monitors.")
