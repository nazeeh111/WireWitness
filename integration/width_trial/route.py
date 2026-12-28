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
    expected = 5 + a + 6 + b + b // 8 + (3 if installed else 0)
    return place(out, top, script, expected, "installed" if installed else "baseline")


def report_name(kind, seed):
    return f"placed-{kind}-{seed}.json"


def summarize(module, top, script, reports, expected):
    """Read actual graph contents and the three retained nextpnr reports."""
    counts = Counter(c["type"] for c in module["cells"].values())
    pins = sum(len(p["bits"]) for p in module["ports"].values())
    check(pins == expected, "Changed top-level interface")
    # Bind the observable graph, including net numbering. Source-location
    # attributes can depend on where the synthesis kit was installed.
    graph = {
        "ports": module["ports"],
        "cells": {k: [*primitive(v), v["connections"]] for k, v in module["cells"].items()},
    }
    routes = []
    for seed, record in zip(SEEDS, reports, strict=True):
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
        "graph": sha(json.dumps(graph, sort_keys=True, separators=(",", ":")).encode()),
        "routes": routes,
    }


def place(out, top, script, expected, kind):
    mapped = (out / "net.json").read_bytes()
    module = json.loads(mapped)["modules"][top]
    reports = []
    for seed in SEEDS:
        report = out / report_name(kind, seed)
        check(not report.exists() and not report.is_symlink(), "Stale placement report")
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
            report.name,
            "--pcf-allow-unconstrained",
            "--timing-allow-fail",
        )
        check(report.is_file() and not report.is_symlink(), "Missing placement report")
        reports.append(json.loads(report.read_bytes()))
        check((out / "net.json").read_bytes() == mapped, "Changed placement input")
    return summarize(module, top, script, reports, expected)


PROBE = ("m_ready", "m_valid", "s_ready", "s_valid")  # LSB first
OUTPUTS = ("valid", "alarm", "sticky")
LINK = """read_json baseline.json
design -stash source
read_verilog -sv monitor.sv
synth_ice40 -top ww_monitor -json monitor.json
design -copy-from source adapter
read_verilog -sv link.sv
hierarchy -check -top ww_attached
flatten -noscopeinfo
check -assert
write_json net.json
"""


def primitive(cell):
    # Only source locations and hierarchical names change during flattening.
    attrs = {k: v for k, v in cell["attributes"].items() if k not in ("src", "hdlname")}
    return cell["type"], cell["parameters"], cell["port_directions"], attrs


def structure(dut, monitor, linked):
    """Verify two injective net renamings anchored to the external port bits."""
    ports = linked["ports"]
    cells = linked["cells"]
    check(set(ports) == set(dut["ports"]) | {"ww_" + k for k in OUTPUTS}, "Added or missing port")
    names = set()
    for module in (dut, monitor, linked):
        check(
            all("init" not in net["attributes"] for net in module["netnames"].values()),
            "Unexpected initialization outside the mapped primitives",
        )

    def component(source, scope, pins):
        wires = {}

        def connect(left, right):
            for a, b in zip(left, right, strict=True):
                if isinstance(a, str):
                    check(a == b, "Changed mapped constant")
                else:
                    check(type(b) is int and wires.setdefault(a, b) == b, "Changed mapped connection")

        check(pins.keys() == source["ports"].keys(), "Missing mapped port")
        for name, port in source["ports"].items():
            connect(port["bits"], pins[name])
        for name, old in source["cells"].items():
            key = scope + "." + name
            names.add(key)
            new = cells[key]
            check(
                primitive(old) == primitive(new)
                and old["connections"].keys() == new["connections"].keys(),
                "Changed mapped primitive",
            )
            for pin, bits in old["connections"].items():
                connect(bits, new["connections"][pin])
        check(len(set(wires.values())) == len(wires), "Mapped nets became tied")
        return set(wires.values())

    def shape(port):
        return (
            port["direction"],
            len(port["bits"]),
            port.get("offset", 0),
            port.get("upto", 0),
            port.get("signed", 0),
        )

    for name, port in dut["ports"].items():
        check(shape(ports[name]) == shape(port), "Changed DUT port shape")
    for k, port in monitor["ports"].items():
        expected = "output" if k in OUTPUTS else "input"
        check(port["direction"] == expected, "Changed observer port direction")
    for k in OUTPUTS:
        check(shape(ports["ww_" + k]) == shape(monitor["ports"][k]), "Changed observer output")
    shared = []
    for k in ("clk", "rst", *PROBE):
        (bit,) = ports[k]["bits"]
        shared.append(bit)
    inputs = {"clk": shared[:1], "clear": shared[1:2], "probe": shared[2:]}
    outputs = {k: ports["ww_" + k]["bits"] for k in OUTPUTS}
    a = component(dut, "ww_subject", {k: ports[k]["bits"] for k in dut["ports"]})
    b = component(monitor, "ww_observer", {**inputs, **outputs})
    check(names == cells.keys(), "Unexpected primitive in linked design")
    check(len(set(shared)) == 6 and a & b == set(shared), "Unexpected interconnection")


def lut_cones(path, top):
    """Count mapped LUTs exclusive to each output group, following FF inputs too."""
    m = json.loads(path.read_bytes())["modules"][top]
    drivers = {}
    for name, cell in m["cells"].items():
        for pin, bits in cell["connections"].items():
            if cell["port_directions"][pin] == "output":
                for bit in bits:
                    check(type(bit) is int and bit not in drivers, "Conflicting mapped outputs")
                    drivers[bit] = name
    cones = {"data": set(), "other": set(), "monitor": set()}
    for name, port in m["ports"].items():
        if port["direction"] == "output":
            group = "data" if name == "m_data" else "monitor" if name.startswith("ww_") else "other"
            todo, seen = list(port["bits"]), cones[group]
            while todo:
                wire = todo.pop()
                if wire not in drivers or drivers[wire] in seen:
                    continue
                seen.add(drivers[wire])
                cell = m["cells"][drivers[wire]]
                for pin, bits in cell["connections"].items():
                    if cell["port_directions"][pin] == "input":
                        todo.extend(bits)
    luts = {k for k, cell in m["cells"].items() if cell["type"] == "SB_LUT4"}
    return {
        k + "_only": len(luts.intersection(here).difference(*(v for j, v in cones.items() if j != k)))
        for k, here in cones.items()
    }


def fixed(folder, widths, baseline):
    a, b = widths
    original = folder / "baseline.json"
    (folder / "net.json").rename(original)
    dut = json.loads(original.read_bytes())["modules"]["adapter"]
    # The stored adapter is already specialized. Keep all instance wiring.
    wrapper = (folder / "attached.sv").read_text()
    declaration = f"adapter #(.IN_BITS({a}), .OUT_BITS({b})) ww_subject"
    check(wrapper.count(declaration) == 1, "Different adapter specialization")
    (folder / "link.sv").write_text(wrapper.replace(declaration, "adapter ww_subject"))
    (folder / "link.ys").write_text(LINK)
    run(folder, "yosys", "-Q", "-s", "link.ys")
    monitor = json.loads((folder / "monitor.json").read_bytes())["modules"]["ww_monitor"]
    path = folder / "net.json"
    data = path.read_bytes()
    linked = json.loads(data)["modules"]["ww_attached"]
    structure(dut, monitor, linked)
    result = place(folder, "ww_attached", LINK, baseline["pins"] + 3, "fixed")
    result["observer"] = dict(Counter(c["type"] for c in monitor["cells"].values()))
    return result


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
        row["baseline"] = implementation(folder, pair, False)
        row["fixed"] = fixed(folder, pair, row["baseline"])
        (folder / "net.json").rename(folder / "fixed-net.json")
        (folder / "map.ys").rename(folder / "baseline-map.ys")
        row["installed"] = implementation(folder, pair, True)
        row["lut_cones"] = {
            "baseline": lut_cones(folder / "baseline.json", "adapter"),
            "fixed": lut_cones(folder / "fixed-net.json", "ww_attached"),
            "installed": lut_cones(folder / "net.json", "ww_attached"),
        }
        result["designs"][name] = row
        print(name, row["fixed"], row["lut_cones"], flush=True)
    (dest / "routes.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    main()
