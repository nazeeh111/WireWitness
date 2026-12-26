"""Measure complete five-sample filters with fixed I/O and fixed boundary flops.

Use only trusted local RTL and a fresh verified export of marginal.json.
Yosys maps the actual wrapper. ABC PDR checks the mapped cells with sampled
reset. nextpnr estimates fixed-endpoint resource use and clock frequency.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import subprocess
import tempfile
from collections import Counter
from copy import deepcopy
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = (
    "installed.sv",
    "installed_miter.sv",
    "installed_hand.sv",
    "installed_sites.py",
    "installed.pcf",
)
AGES = {1: (1, 2, 3, 4), 2: (1, 3), 3: (2,), 5: ()}
ECHO = """module ww_monitor(
    input wire clk, clear,
    input wire [2:0] probe,
    output wire valid, alarm, sticky
);
    assign valid = !clear;
    assign alarm = probe[1];
    assign sticky = probe[0];
endmodule
"""


PDR = """read_json model.json
read_verilog -sv -defer -noautowire @flags@ installed_miter.sv prim_filter.sv
read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS +/ice40/cells_sim.v
hierarchy -simcheck -top installed_miter
proc -noopt
setattr -unset init SB_DFF*/w:*
select -assert-count 1 */a:init
flatten
opt
async2sync
formalff -clk2ff -ff2anyinit
opt
memory_map
techmap
opt
dffunmap
aigmap
setundef -anyseq
opt_clean
formalff -anyinit2ff -fine
check -assert
write_aiger -zinit -map compared.map compared.aig
"""


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(wd, *args):
    task = subprocess.run(
        args,
        cwd=wd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
        timeout=180,
        env={**os.environ, "HOME": ".", "TMPDIR": "."},
    )
    need(task.returncode == 0, f"{args[0]} failed\n{task.stdout[-2000:]}")
    return task.stdout


def verify_inputs(source, bundle, checked):
    report = json.loads((bundle / "report.json").read_bytes())
    results = json.loads((checked / "results.json").read_bytes())
    need(
        report["complete"]
        and report["proof"] == "rattle"
        and (report["delay"], report["history"]) == (0, 4),
        "Replay the four marginal plans first",
    )
    need(
        sha(source / "prim_filter.sv")
        == "a93454041ca882103395f8b1ce418591368de67b6e60edd395a8a158494c554a",
        "Unexpected original RTL",
    )
    need([p["name"] for p in report["points"]] == [f"s{k}" for k in AGES], "Missing plan")
    hashes = {k: sha(HERE / k) for k in (*FILES, "installed.py")}
    hashes["prim_filter.sv"] = sha(source / "prim_filter.sv")
    hashes["marginal.json"] = sha(source / "marginal.json")
    for row in report["points"]:
        name = row["name"]
        taps = ["enable_i", "filter_i", "filter_o"] + [
            f"stored_vector_q[{j - 1}]" for j in AGES[row["states"]]
        ]
        need([p["net"] for p in row["pins"]] == taps, "Unexpected tap layout")
        for part in ("monitor.sv", "instrumented.sv"):
            f = name + "-" + part
            hashes[f] = sha(bundle / f)
            need(
                hashes[f] == results[name]["sha256"][part]
                and results[name]["abc"]["instrumented"] == "proved",
                "Need the checked wrapper",
            )
    return hashes


def route(wd, seed):
    log = run(
        wd,
        "nextpnr-ice40",
        "--hx8k",
        "--package",
        "ct256",
        "--json",
        "placed.json",
        "--pcf",
        "installed.pcf",
        "--seed",
        str(seed),
        "--freq",
        "48",
        "--timing-allow-fail",
        "--report",
        "route.json",
        "--pre-place",
        "before.py",
        "--post-route",
        "after.py",
        "-q",
    )
    need(log.count("Fixed seven endpoints") == 2, "Missing nextpnr endpoint check")
    report = json.loads((wd / "route.json").read_bytes())
    (clock,) = report["fmax"].values()
    (path,) = (p["path"] for p in report["critical_paths"] if p["from"] == p["to"])
    usage = report["utilization"]
    need(
        clock["constraint"] == 48
        and clock["achieved"] > 0
        and path[0]["type"] == "clk-to-q"
        and path[-1]["type"] == "setup"
        and abs(sum(p["delay"] for p in path) - 1000 / clock["achieved"]) < 0.002,
        "Unexpected clock report",
    )
    need(usage["SB_IO"]["used"] == 8 and usage["ICESTORM_RAM"]["used"] == 0, "Unexpected pins or RAM")
    return {
        "seed": seed,
        "lc": usage["ICESTORM_LC"]["used"],
        "mhz": round(clock["achieved"], 3),
        "critical_from": path[0]["from"]["loc"],
        "critical_to": path[-1]["to"]["loc"],
    }


def compare(wd, bank, original, fault):
    data = deepcopy(bank)
    if fault:
        # Pin one capture register low. This must be visible at the output.
        pin = "value" if original else "alarm"
        (ff,) = (
            c
            for c in data["cells"].values()
            if c["connections"].get("Q") == data["ports"][pin]["bits"]
        )
        ff["connections"]["D"] = ["0"]
    (wd / "model.json").write_text(json.dumps({"modules": {"installed": data}}))
    (wd / "proof.ys").write_text(PDR.replace("@flags@", "-DORIGINAL" if original else ""))
    run(wd, "yosys", "-q", "-s", "proof.ys")
    ports = (wd / "compared.map").read_text().splitlines()
    for kind, expected in [("input", {"clk", "rst_n", "raw", "enable"}), ("output", {"mismatch"})]:
        names = {line.split()[3] for line in ports if line.startswith(kind + " ")}
        need(names == expected, f"Unexpected comparison ports {kind} {names}")
    header = (wd / "compared.aig").read_bytes().split(b"\n", 1)[0].split()
    need(len(header) == 6 and header[4] == b"1", "Expected one unconstrained check")
    log = run(wd, "yosys-abc", "-s", "-c", "read_aiger compared.aig; pdr")
    if fault:
        m = re.search(r"asserted in frame (\d+)", log)
        need(m and "Property proved." not in log, log[-800:])
        return int(m[1])
    need("Property proved." in log and "Verification of invariant" in log, log[-800:])
    return "proved"


def count(bank, kind, retained, width):
    cells = Counter(x["type"] for x in bank["cells"].values())
    nets = bank["netnames"]
    flags = {"value", "ready", "alarm", "seen"}
    need(set(bank["ports"]) == flags | {"clk", "raw", "rst_n", "enable"}, "Unexpected pads")
    endpoint_ff = {(pin, bank["ports"][pin]["bits"][0]) for pin in flags}
    incoming = [
        (j, nets[j]["bits"][0], bank["ports"][pad]["bits"][0])
        for j, pad in (("rst_ni", "rst_n"), ("filter_i", "raw"), ("enable_i", "enable"))
    ]
    regs = {}
    for c in bank["cells"].values():
        name, w = c["type"], c["connections"]
        if name == "$scopeinfo":
            continue
        need(
            name in ("SB_LUT4", "SB_CARRY") or name.startswith("SB_DFF"), "Unknown mapped cell " + name
        )
        for port, bits in w.items():
            need(len(bits) == 1 and (type(bits[0]) is int or bits[0] in ("0", "1")), "Unknown logic")
            need(port == "C" or bits != bank["ports"]["clk"]["bits"], "Clock used as data")
        if name.startswith("SB_DFF"):
            need("N" not in name and w["C"] == bank["ports"]["clk"]["bits"], "Wrong clock")
            regs[w["Q"][0]] = c
    for name, q, d in incoming:
        ff = regs[q]
        need(ff["type"] == "SB_DFF" and ff["connections"]["D"] == [d], "Unregistered launch " + name)
    need(all(regs[q]["type"] == "SB_DFF" for _, q in endpoint_ff), "Missing capture")
    tap = nets.get("unit.ww_taps", {})
    if retained:
        bits = tap["bits"]
        need(len(set(bits)) == width and int(tap["attributes"]["keep"], 2) == 1, "Missing kept bus")
        need(bits[:2] == nets["enable_i"]["bits"] + nets["filter_i"]["bits"], "Moved inputs")
        need([bits[2]] == regs[nets["value"]["bits"][0]]["connections"]["D"], "Moved filter output")
        need(all(bit in regs for bit in bits[3:]), "Missing paid register")
    result = {
        "ff": len(regs),
        "lut4": cells["SB_LUT4"],
        "carry": cells["SB_CARRY"],
        "tap_name": bool(tap),
    }
    if retained and kind in ("sync", "async"):
        (history,) = (v["bits"] for k, v in nets.items() if k.endswith(".shifted.history"))
        dut = [nets[f"unit.dut.stored_vector_q_reg[{i}]"]["bits"][0] for i in range(4)]
        need(all(x in regs for x in dut + history) and len(history) == 4, "Missing history")
        result["same_q"] = sum(a == b for a, b in zip(dut, history, strict=True))
    return result


def case(wd, bundle, kind, flow, seeds):
    original = kind == "original"
    shift = kind in ("sync", "async")
    retained = flow != "flat" and not original
    baseline = original or kind == "echo"
    width = 0
    if original:
        read = "-DORIGINAL prim_filter.sv"
    else:
        size = 5 if shift or baseline else int(kind[-1])
        width = 3 + len(AGES[size])
        (wd / "instrumented.sv").write_bytes((bundle / f"s{size}-instrumented.sv").read_bytes())
        if baseline:
            (wd / "monitor.sv").write_text(ECHO)
            read = "monitor.sv instrumented.sv"
        elif kind.startswith("s") and not shift:
            (wd / "monitor.sv").write_bytes((bundle / f"s{size}-monitor.sv").read_bytes())
            read = "monitor.sv instrumented.sv"
        else:
            number = {"sync": 6, "async": 7}.get(kind, size)
            read = f"-DMANUAL={number} -DWIDTH={width} installed_hand.sv instrumented.sv"
    script = f"read_verilog -sv -noautowire {read} installed.sv; hierarchy -check -top installed; "
    if retained:
        script += "setattr -set keep 1 ww_instrumented/w:ww_taps; "
        if shift:
            script += (
                "setattr -set keep 1 ww_monitor/w:*shifted.history ww_exposed/w:stored_vector_q_reg*; "
            )
    if flow == "split":
        script += (
            "synth_ice40 -top installed -noflatten; setattr -mod -unset keep_hierarchy; flatten; "
        )
    else:
        script += "synth_ice40 -top installed; "
    run(wd, "yosys", "-q", "-p", script + "check -assert; write_json placed.json")
    bank = json.loads((wd / "placed.json").read_bytes())["modules"]["installed"]
    metrics = count(bank, kind, retained, width)
    proof = compare(wd, bank, baseline, False)
    fault = compare(wd, bank, baseline, True)
    routes = [route(wd, s) for s in seeds]
    need(len({v["lc"] for v in routes}) == 1, "Placed size differs by seed")
    return {
        **metrics,
        "pdr": proof,
        "fault_frame": fault,
        "routes": routes,
        "lc": routes[0]["lc"],
        "median_mhz": statistics.median(v["mhz"] for v in routes),
    }


def cases():
    plans = [f"s{k}" for k in AGES]
    for flow in ("flat", "split"):
        yield flow, "original"
        yield flow, "echo"
    for flow in ("flat", "keep", "split"):
        for kind in [*plans, "sync", "async"]:
            yield flow, kind
    for k in AGES:
        yield "flat", f"hand{k}"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("bundle", type=Path, help="Generated marginal allocation")
    cli.add_argument("checked", type=Path, help="check_marginal.py output on this bundle")
    cli.add_argument("--out", type=Path, required=True, help="New directory for measurements")
    cli.add_argument("--source", type=Path, default=HERE, help="Path to integration/filters")
    cli.add_argument("--seed", type=int, action="append", help="One nextpnr seed. Repeat to add more")
    cli.add_argument("--only", action="append", choices=[a + "-" + b for a, b in cases()])
    args = cli.parse_args()
    inputs = verify_inputs(args.source, args.bundle, args.checked)
    seeds = args.seed or [1, 7, 29]
    need(len(set(seeds)) == len(seeds) and min(seeds) > 0, "Use distinct positive seeds")
    args.out.mkdir(parents=True)
    rows = {}
    with tempfile.TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as temp:
        wd = Path(temp)
        for k in FILES:
            (wd / k).write_bytes((HERE / k).read_bytes())
        for name, flag in (("before", False), ("after", True)):
            (wd / (name + ".py")).write_text(
                (HERE / "installed_sites.py").read_text() + f"\nconstrain(ctx,{flag})\n"
            )
        (wd / "prim_filter.sv").write_bytes((args.source / "prim_filter.sv").read_bytes())
        versions = {
            cmd: run(wd, cmd, flag).splitlines()[0]
            for cmd, flag in [("yosys", "-V"), ("nextpnr-ice40", "--version")]
        }
        models = Path(run(wd, "yosys-config", "--datdir").strip()) / "ice40/cells_sim.v"
        inputs["cells_sim.v"] = sha(models)
        for flow, kind in cases():
            key = f"{flow}-{kind}"
            if args.only and key not in args.only:
                continue
            row = case(wd, args.bundle, kind, flow, seeds)
            rows[key] = row
            print(
                key,
                row["ff"],
                row["lut4"],
                row["lc"],
                row["median_mhz"],
                row["tap_name"],
                row.get("same_q"),
                row["fault_frame"],
                flush=True,
            )
    results = {"inputs": inputs, "versions": versions, "seeds": seeds, "rows": rows}
    (args.out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
