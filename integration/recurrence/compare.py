#!/usr/bin/env python3
"""Map, replay and compare causal observers with identical states, inputs and outputs."""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "benchmarks"), str(ROOT)]

from run import environment, obtain

from integration.stream_fifo import run as fifo
from wirewitness.common import Error, canonical, digest, execute
from wirewitness.engine import Project
from wirewitness.spec import load_project, require
from wirewitness.tracking import Tracker
from wirewitness.validation import simulate

# The register model in cells_sim.v initializes every flip-flop to zero.
# The standalone check must include arbitrary encodings, even unused ones.
MAPPED_STEP = """read_verilog -sv -noautowire mapped.v
proc
expose ww_monitor/ww_memory
read_verilog -sv -noautowire step.sv
read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS +/ice40/cells_sim.v
prep -top ww_step -flatten
setattr -unset init w:*
select -assert-none a:init
memory_map
opt_clean
check -assert
sat -verify -seq 1 -prove outputs_ok 1
sat -verify -seq 2 -prove-skip 1 -prove state_ok 1
"""

# Keep the miter's initial condition. Remove the mapped DFF defaults only.
MAPPED_FIFO = """read_verilog -sv -noautowire mapped.v sfifo.v miter.sv
read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS +/ice40/cells_sim.v
hierarchy -check -top fifo_equiv
proc
setattr -unset init SB_DFF*/w:*
select -assert-none SB_DFF*/a:init
select -assert-any fifo_equiv/a:init
flatten
opt
memory_map
opt
techmap
opt
dffunmap
aigmap
setundef -anyseq
opt_clean
check -assert
write_aiger -zinit miter.aig
"""


def profiles(args, cache):
    cfg, src = load_project(fifo.HERE / "project.json")
    require(digest(src["sfifo.v"].encode()) == fifo.SOURCE["sha256"], "Wrong ZipCPU FIFO revision")
    for depth_bits in (3, 2, 4):
        params = {**cfg["parameters"], "LGFLEN": depth_bits}
        yield (
            f"fifo{1 << depth_bits}",
            Project({**cfg, "parameters": params}, src, seconds=args.timeout),
        )
    cfg, src = load_project(ROOT / "src/wirewitness/examples/phase.json")
    cfg.update(observed=["advance", "request"], candidates=[])
    yield "phase", Project(cfg, src, seconds=args.timeout)
    if args.ibex:
        meta = json.loads((ROOT / "benchmarks/sources.json").read_bytes())["ibex_counter"]
        cfg = json.loads((ROOT / "benchmarks/cases/ibex_counter.json").read_bytes())
        cfg.update(
            parameters={"CounterWidth": 4}, start="reachable", assume=["!we"], candidates=[], budget=0
        )
        src = {"ibex_counter.sv": obtain(meta, args.cache or cache)}
        yield "ibex", Project(cfg, src, seconds=args.timeout)


def build(project, recurrence, kernel, timeout):
    start = time.monotonic()
    model = Tracker(project, recurrence=recurrence, timeout=timeout)
    built = time.monotonic()
    model.certify(timeout=timeout)
    certified = time.monotonic()
    model.validate(timeout)
    checked = time.monotonic()
    with TemporaryDirectory(prefix="ww-proof-") as folder:
        bundle = Path(folder) / "observer"
        model.save(bundle)
        saved = time.monotonic()
        replay = Tracker.replay(project, bundle, timeout=timeout, eda=False)
        replayed = time.monotonic()
        require(
            replay.trees.kernel_hash == model.trees.kernel_hash == kernel
            and model.trees.transcript_hash == replay.trees.transcript_hash,
            "Native replay used different inputs or checker",
        )
    timing = {
        key: round((t1 - t0) * 1000, 3)
        for key, t0, t1 in (
            ("compile", start, built),
            ("native", built, certified),
            ("source_eda", certified, checked),
            ("save", checked, saved),
            ("replay", saved, replayed),
        )
    }
    return model, timing


def mapping(wd, top, rtl, timeout):
    (wd / "design.sv").write_text(rtl)
    script = (
        f"read_verilog -sv design.sv; synth_ice40 -top {top} -json ice.json; "
        "tee -o cells.json stat -json; write_verilog -noattr mapped.v"
    )
    execute(["yosys", "-Q", "-p", script], cwd=wd, timeout=timeout)
    cells = json.loads((wd / "cells.json").read_bytes())["design"]["num_cells_by_type"]
    return {
        "rtl_sha256": digest(rtl.encode()),
        "mapped_sha256": digest((wd / "mapped.v").read_bytes()),
        "lut4": cells.get("SB_LUT4", 0),
        "ff": sum(n for k, n in cells.items() if k.startswith("SB_DFF")),
        "carry": cells.get("SB_CARRY", 0),
        "ram": sum(n for k, n in cells.items() if k.startswith("SB_RAM")),
    }


def standalone(reference, rtl, timeout, off_domain):
    """Compare each mapped netlist to the *table* miter and table replay inputs."""
    with TemporaryDirectory(prefix="ww-mapped-") as folder:
        wd = Path(folder)
        row = mapping(wd, "ww_monitor", rtl, timeout)
        for f in ("replay_tb.sv", "step.sv"):
            (wd / f).write_text(reference[f])
        lib = (
            Path(execute(["yosys-config", "--datdir"], cwd=wd, timeout=timeout).strip())
            / "ice40/cells_sim.v"
        )
        simulate(
            wd,
            "ww_replay",
            ["-DNO_ICE40_DEFAULT_ASSIGNMENTS", lib, "mapped.v", "replay_tb.sv"],
            "WIREWITNESS STREAM PASS",
            timeout,
        )
        script = MAPPED_STEP
        if off_domain:
            script += "sat -seq 1 -set-at 1 memory 9 -set-at 1 clear 0 -show memory\n"
        (wd / "mapped.ys").write_text(script)
        log = execute(["yosys", "-Q", "-s", "mapped.ys"], cwd=wd, timeout=timeout)
        require(
            log.count("SAT proof finished - no model found: SUCCESS!") == 2, "Incomplete mapped miter"
        )
        if off_domain:
            require(
                "SAT solving finished - model found:" in log, "Unused state 9 was constrained away"
            )
        return {**row, "mapped_simulation": True, "mapped_step_checks": 2}


def route(wd, seed, timeout):
    command = (
        "nextpnr-ice40 --hx8k --package ct256 --json ice.json --asc layout.asc "
        f"--freq 48 --seed {seed} --report route.json "
        "--pcf-allow-unconstrained --timing-allow-fail"
    )
    execute(command.split(), cwd=wd, timeout=timeout)
    report = json.loads((wd / "route.json").read_bytes())
    require(len(report["fmax"]) == 1, "Expected one clock")
    packed = report["utilization"]["ICESTORM_LC"]["used"]
    mhz = round(next(iter(report["fmax"].values()))["achieved"], 3)
    require(packed > 0 and mhz > 0, "Incomplete routing estimate")
    return {
        "seed": seed,
        "logic_cells": packed,
        "mhz": mhz,
    }


def pdr(wd, timeout, mutant=False):
    for name in ("sfifo.v", "miter.sv"):
        (wd / name).write_bytes((fifo.HERE / name).read_bytes())
    (wd / "miter.ys").write_text(MAPPED_FIFO)
    execute(["yosys", "-Q", "-s", "miter.ys"], cwd=wd, timeout=timeout)
    log = execute(
        ["yosys-abc", "-s", "-c", "read_aiger miter.aig; lcorr; dc2; pdr"], cwd=wd, timeout=timeout
    )
    if mutant:
        found = re.search(r"asserted in frame (\d+)", log)
        require(found, "ABC missed the simultaneous-request fault")
        return int(found[1])
    require("Property proved." in log, "ABC did not prove mapped FIFO preservation and alarms")
    return "proved"


def integrated(table, arithmetic, args):
    baseline = (fifo.HERE / "baseline.sv").read_text()
    source = (fifo.HERE / "sfifo.v").read_text()
    require(table["attached.sv"] == arithmetic["attached.sv"], "Changed FIFO wiring")
    wrapper = "\n" + table["attached.sv"]
    designs = {
        "bare": "`define WW_BARE\n" + baseline,
        "hand": "`define WW_COUNTER\n" + baseline,
        "table": table["monitor.sv"] + wrapper,
        "recurrence": arithmetic["monitor.sv"] + wrapper,
    }
    rows = {}
    counts = None
    for name, rtl in designs.items():
        print("  integrated", name, flush=True)
        if name != "bare":
            observed = fifo.simulate(fifo.HERE, rtl, args.timeout)
            require(
                observed.get("cycles") == 286547
                and observed.get("both_full") == 631
                and observed.get("both_empty") == 671
                and (counts is None or observed == counts),
                f"{name} queue coverage or results disagree",
            )
            counts = observed
        with TemporaryDirectory(prefix="ww-fifo-") as folder:
            wd = Path(folder)
            row = rows[name] = mapping(wd, "ww_attached", source + "\n" + rtl, args.timeout)
            if args.route:
                row["routes"] = [route(wd, seed, args.timeout) for seed in (1, 2, 3)]
            if args.pdr and name != "bare":
                row["mapped_pdr"] = pdr(wd, args.timeout)
    # With both requests high the full FIFO can only read. Suppress its decrement.
    op = "(up ^ down)"
    require(designs["recurrence"].count(op) == 1, "Missing or ambiguous fault site")
    wrong = designs["recurrence"].replace(op, op + " && probe != 2'b11")
    fault = fifo.simulate(fifo.HERE, wrong, args.timeout, "Alarm disagreement")
    if args.pdr:
        with TemporaryDirectory(prefix="ww-fault-") as folder:
            wd = Path(folder)
            mapping(wd, "ww_attached", source + "\n" + wrong, args.timeout)
            fault["mapped_counterexample_frame"] = pdr(wd, args.timeout, mutant=True)
    result = {"designs": rows, "simulation": counts, "hold_on_both": fault}
    if args.route:
        result["route_target"] = {
            "part": "iCE40-HX8K-CT256",
            "target_mhz": 48,
            "pin_constraints": False,
            "timing_allow_fail": True,
        }
    return result


def ibex(project, rtl, timeout):
    """Exercise the configured source, then deliberately violate its write prohibition."""
    with TemporaryDirectory(prefix="ww-ibex-") as folder:
        wd = Path(folder)
        (wd / "dut.sv").write_text(project.sources["ibex_counter.sv"])
        (wd / "monitor.sv").write_text(rtl)
        execute(
            [
                "iverilog",
                "-g2012",
                "-s",
                "ibex_live",
                "-o",
                "sim",
                "dut.sv",
                "monitor.sv",
                HERE / "ibex_live.sv",
            ],
            cwd=wd,
            timeout=timeout,
        )
        log = execute(["vvp", "sim"], cwd=wd, timeout=timeout)
        require(
            "IBEX ACTIVE PASS cycles=33953 resets=676 wraps=807" in log.splitlines()
            and "IBEX EXCLUDED LOAD current=15 inc=1 gold=1 alarm=0" in log.splitlines(),
            "Incomplete Ibex coverage or missing assumption failure",
        )
        return [line for line in log.splitlines() if line.startswith("IBEX ")]


def evaluate(name, project, table, arithmetic, args):
    require(
        table.monitor.table == arithmetic.monitor.table
        and table.record["machine"]["support"] == arithmetic.record["machine"]["support"]
        and table.cost == arithmetic.cost
        and table.monitor.pins == arithmetic.monitor.pins,
        "Expected identical ranked tables and pins",
    )
    original, new = table.hardware(), arithmetic.hardware()
    require(original["monitor.sv"] != new["monitor.sv"], "Unchanged implementation")
    result = {
        "binding": project.binding,
        "event": project.spec.event,
        "assume": list(project.spec.assume),
        "parameters": project.spec.parameters,
        "cost": table.cost,
        "pins": [p["net"] for p in table.monitor.pins],
        "states": len(table.monitor.table),
        "rules": len(table.monitor.rules),
        "machine_sha256": digest(canonical(table.record["machine"])),
        "update": arithmetic.record["recurrence"],
    }
    if name.startswith("fifo"):
        require(
            result["pins"] == ["i_rd", "i_wr"]
            and table.cost == 1
            and result["states"] == int(name[4:]) + 1
            and table.report()["memory"]["minimal_for_pins"],
            "FIFO observer contract changed",
        )
    for label, rtl in (("table", original), ("recurrence", new)):
        result[label] = standalone(original, rtl["monitor.sv"], args.timeout, name == "fifo8")
    print(" ", name, result["table"]["lut4"], "to", result["recurrence"]["lut4"], "LUT4", flush=True)
    if name == "fifo8":
        result["fifo"] = integrated(original, new, args)
    if name == "ibex":
        result["simulation"] = ibex(project, new["monitor.sv"], args.timeout)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/recurrence.json")
    parser.add_argument(
        "--route", action="store_true", help="route all four FIFO designs at seeds 1, 2, 3"
    )
    parser.add_argument(
        "--pdr", action="store_true", help="check the mapped FIFO and its mutation with ABC"
    )
    parser.add_argument("--ibex", action="store_true", help="include the pinned four-bit Ibex counter")
    parser.add_argument("--cache", type=Path, help="optional Ibex source cache")
    parser.add_argument(
        "--timeout", type=int, default=1200, help="seconds per analysis or external check"
    )
    args = parser.parse_args()
    require(
        args.timeout > 0 and not args.out.exists() and not args.out.is_symlink(),
        "Use a positive timeout and fresh output path",
    )
    files = [Path(__file__)]
    files.extend(
        fifo.HERE / f
        for f in ("run.py", "baseline.sv", "fifo_tb.sv", "miter.sv", "sfifo.v", "project.json")
    )
    files.extend(ROOT / "src/wirewitness/examples" / f for f in ("phase.json", "phase.sv"))
    if args.ibex:
        files.extend(
            [
                HERE / "ibex_live.sv",
                ROOT / "benchmarks/sources.json",
                ROOT / "benchmarks/cases/ibex_counter.json",
            ]
        )

    def inputs():
        return {f.relative_to(ROOT).as_posix(): digest(f.read_bytes()) for f in files}

    with TemporaryDirectory(prefix="ww-study-") as folder:
        tools = environment(Path(folder), args.route)
        tools.pop("experiment_format", None)
        if args.pdr:
            tools["abc"] = execute(
                ["yosys-abc", "-s", "-c", "version"], timeout=args.timeout
            ).splitlines()[-1]
        results = {
            "format": "wirewitness.recurrence/1",
            "tools": tools,
            "inputs": inputs(),
            "cases": {},
        }
        # Validate all requested source pins before the first expensive mapping.
        projects = list(profiles(args, Path(folder)))
        for name, project in projects:
            print(name, flush=True)
            models, timings = zip(
                *(build(project, flag, tools["kernel"], args.timeout) for flag in (False, True)),
                strict=True,
            )
            require(
                len(models[1].problems) == len(models[0].problems) + 1,
                "Expected one extra recurrence question",
            )
            require(
                models[0].recurrence is None and models[1].recurrence, "Wrong observer implementations"
            )
            row = evaluate(name, project, *models, args)
            for key, model, ms in zip(("table", "recurrence"), models, timings, strict=True):
                if key == "recurrence":
                    q = model.problems[-1]
                    require(set(q.seeds[2:]) == {2}, "Recurrence miter must have free inputs")
                    row["miter"] = {**q.summary(), "leaves": (len(model.trees[-1]) + 2) // 3}
                row[key].update(
                    wall_ms=ms,
                    native_questions=len(model.problems),
                    native_replayed=True,
                    source_step_checks=model.eda["yosys_step_checks"],
                    closed_sha256=model.trees.transcript_hash,
                )
            results["cases"][name] = row
    require(results["inputs"] == inputs(), "A study input changed during verification")
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(results, f, indent=2, sort_keys=True)
        f.write("\n")
    print("Saved", args.out)


if __name__ == "__main__":
    try:
        main()
    except (Error, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
