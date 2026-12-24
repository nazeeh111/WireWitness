#!/usr/bin/env python3
"""Check each iCE40 mapping of a WireWitness warm-window pair by induction."""

import argparse
import json
import re
import sys
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from wirewitness.common import Error, canonical, digest, execute, parse_json, tool
from wirewitness.spec import require

HERE = Path(__file__).resolve().parent
SAT = "sat -enable_undef -set-def-inputs -set-init-def"
PROVE = f"""{SAT} -verify -seq 1 -prove current_ok 1
{SAT} -verify -seq 2 -prove-skip 1 -prove step_ok 1
"""


@lru_cache(maxsize=1)
def cell_models():
    root = Path(execute([tool("yosys-config"), "--datdir"]).strip())
    return (root / "ice40/cells_sim.v").read_bytes()


def registers(gate):
    names = gate["netnames"]
    state = sorted(k for k in names if re.fullmatch(r"code|fill|ww_memory|past_[0-9]+", k))
    require("fill" in state, "Need a warm-window observer with visible fill")
    return state


def miter(top, gate):
    state = registers(gate)
    width = len(gate["ports"]["probe"]["bits"])
    lines = [
        f"module compare(input clk, clear, input [{width - 1}:0] probe, output current_ok, step_ok);",
        "wire [2:0] rtl, gate;",
    ]
    equal = ["rtl[2] == gate[2]"]
    for name in state:
        bits = len(gate["netnames"][name]["bits"])
        lines.append(f"wire [{bits - 1}:0] rtl_{name}, gate_{name};")
        if name.startswith("past_"):
            # History shifts even during clear. Only the low fill bits have been refilled.
            lines.append(f"wire [{bits - 1}:0] mask_{name} = ({bits}'d1 << rtl_fill) - 1'b1;")
            equal.append(f"(((rtl_{name} ^ gate_{name}) & mask_{name}) == 0)")
        else:
            equal.append(f"rtl_{name} == gate_{name}")
    for module, tag in ((top, "rtl"), ("mapped", "gate")):
        pins = ", ".join(f".{k}({tag}_{k})" for k in state)
        lines.append(
            f"{module} u_{tag}(.clk(clk), .clear(clear), .probe(probe), "
            f".valid({tag}[0]), .alarm({tag}[1]), .sticky({tag}[2]), {pins});"
        )
    lines.append("wire linked = " + " && ".join(equal) + ";")
    lines.append("""
reg compare_next, expected_sticky;
always @(posedge clk) begin
    compare_next <= clear || linked;
    expected_sticky <= !clear && (rtl[2] || rtl[1]);
end
assign current_ok = (!linked || rtl == gate) && (!clear || !(|rtl[1:0]) && !(|gate[1:0]));
assign step_ok = !compare_next || (linked && rtl[2] == expected_sticky);
endmodule""")
    exposed = " ".join(f"{m}/{k}" for m in (top, "mapped") for k in state)
    return (
        "\n".join(lines) + "\n",
        f"""read_json GATE_FILE
read_verilog -sv -noautowire source.sv
proc -noopt
expose {exposed}
read_verilog -sv -noautowire miter.sv
read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS cells_sim.v
hierarchy -simcheck -top compare
proc -noopt
setattr -unset init SB_DFF*/w:*
select -assert-none */a:init
flatten
memory_map
opt_clean
check -assert -noinit
""",
    )


def mutants(gate):
    def driver(netlist, port, pin):
        hits = [
            c
            for c in netlist["cells"].values()
            if c["connections"].get(pin) == gate["ports"][port]["bits"]
        ]
        require(len(hits) == 1, f"Need a direct {port} driver for fault injection")
        return hits[0]

    # A held-high sticky shows why the cell library's power-up zeros must be removed.
    broken = deepcopy(gate)
    ff = driver(broken, "sticky", "Q")["connections"]
    ff["D"] = ff["Q"]
    for pin in ff.keys() & {"E", "R", "S"}:
        ff[pin] = ["0"]
    yield (
        "frozen_sticky",
        broken,
        (
            "-seq 2 -set-at 1 clear 1 -set-at 1 rtl[2] 0 -set-at 1 gate[2] 1 "
            "-set-at 2 gate[2] 1 -prove-skip 1 -prove step_ok 1"
        ),
    )
    for port, value in (("valid", "1"), ("alarm", "0"), ("alarm", "x")):
        broken = deepcopy(gate)
        lut = driver(broken, port, "O")
        require(lut["type"] == "SB_LUT4", f"Expected {port} LUT for fault injection")
        lut["parameters"]["LUT_INIT"] = value * 16
        if port == "valid":
            inputs = "-set clear 1 -set gate[0] 1"
        else:
            effect = "-set-any-undef gate[1]" if value == "x" else "-set gate[1] 0"
            inputs = f"-set linked 1 -set rtl[1] 1 {effect}"
        yield f"{port}_{value}", broken, f"-seq 1 {inputs} -prove current_ok 1"


def fingerprint(gate):
    # Source locations include the local Yosys install path. Keep all other attributes.
    record = deepcopy(gate)
    for obj in (record, *record["cells"].values(), *record["netnames"].values()):
        obj.get("attributes", {}).pop("src", None)
    return digest(canonical(record))


def check_map(gate):
    ports = gate["ports"]
    inputs = {"clear", "clk", "probe"}
    require(set(ports) == inputs | {"sticky", "valid", "alarm"}, "Unexpected mapped ports")
    for name, info in ports.items():
        direction = "input" if name in inputs else "output"
        require(
            info["direction"] == direction and (len(info["bits"]) == 1 or name == "probe"),
            "Wrong observer port direction or width",
        )
    incoming = [bit for name in inputs for bit in ports[name]["bits"]]
    require(
        ports["probe"]["bits"]
        and len(set(incoming)) == len(incoming)
        and all(type(bit) is int for bit in incoming),
        "Observer inputs must be distinct wires",
    )
    actual = []
    for c in gate["cells"].values():
        kind, wires = c["type"], c["connections"]
        for pin, bits in wires.items():
            require(pin == "C" or bits != ports["clk"]["bits"], "Clock used as data")
            require(
                len(bits) == 1 and (type(bits[0]) is int or bits[0] in ("0", "1")),
                "Nonbinary or missing mapped connection",
            )
        if kind == "SB_LUT4":
            pins = {"I0", "I1", "I2", "I3", "O"}
            require(
                re.fullmatch("[01]{16}", c["parameters"].get("LUT_INIT", "")),
                "Expected binary LUT contents",
            )
        elif kind == "SB_CARRY":
            pins = {"I0", "I1", "CI", "CO"}
        else:
            require(
                re.fullmatch(r"SB_DFFE?(?:S[RS])?", kind) and wires.get("C") == ports["clk"]["bits"],
                "Unsupported mapped primitive or clock",
            )
            pins = {"C", "D", "Q"}
            if "E" in kind:
                pins.add("E")
            if kind.endswith(("SR", "SS")):
                pins.add(kind[-1])
            actual.extend(wires.get("Q", []))
        require(set(wires) == pins, f"Incomplete pin list for {kind}")
    expected = ports["sticky"]["bits"].copy()
    for name in registers(gate):
        expected.extend(gate["netnames"][name]["bits"])
    require(
        len(set(expected)) == len(expected) and Counter(expected) == Counter(actual),
        "Mapped state must cover the original registers exactly",
    )


def check_product(product, gate):
    """SAT advances every DFF together. Audit its clock and every bit in the relation."""
    clock = product["ports"]["clk"]["bits"]
    actual = []
    for cell in product["cells"].values():
        kind = cell["type"]
        for pin, wires in cell["connections"].items():
            require(pin == "CLK" or clock[0] not in wires, "Clock used as data")
        if "ff" in kind.lower() or "latch" in kind.lower():
            require(
                kind == "$dff"
                and cell["connections"]["CLK"] == clock
                and int(cell["parameters"]["CLK_POLARITY"], 2) == 1,
                "Expected one shared rising-edge clock",
            )
            actual.extend(cell["connections"]["Q"])

    def bits(name):
        return product["netnames"][name]["bits"]

    expected = bits("compare_next") + bits("expected_sticky")
    for side in ("rtl", "gate"):
        expected.append(bits(side)[2])  # sticky
        for name in registers(gate):
            expected.extend(bits(f"{side}_{name}"))
    require(
        len(set(expected)) == len(expected) and Counter(expected) == Counter(actual),
        "Observer registers must be distinct and cover every flip-flop",
    )


def verify(wd, top, gate, timeout=90, controls=False):
    """Check source.sv against one synth_ice40 JSON top in a disposable directory."""
    require(top in ("ww_monitor", "ww_reference"), "Unknown observer")
    check_map(gate)
    sv, preamble = miter(top, gate)
    (wd / "miter.sv").write_text(sv)
    (wd / "cells_sim.v").write_bytes(cell_models())

    def load(name, netlist):
        filename = name + ".json"
        (wd / filename).write_bytes(canonical({"modules": {"mapped": netlist}}))
        return preamble.replace("GATE_FILE", filename)

    script = load("gate", gate) + "write_json product.json\n" + PROVE
    maximum = None
    if "code" in registers(gate):
        # A linked pair at the all-ones code must exist even if reset makes it unreachable.
        maximum = (1 << len(gate["netnames"]["code"]["bits"])) - 1
        script += f"{SAT} -seq 1 -set linked 1 -set rtl[0] 1 -set rtl_code {maximum} -show gate_code\n"
    faults = []
    if controls:
        for label, broken, query in mutants(gate):
            # Deliberately let the all-X LUT through here to test strict SAT semantics.
            script += "design -reset\n" + load(label, broken) + f"{SAT} -falsify {query}\n"
            faults.append(label)
    (wd / "check.ys").write_text(script)
    log = execute([tool("yosys"), "-Q", "-s", "check.ys"], cwd=wd, timeout=timeout)
    require("Resizing cell port" not in log, "Observer port width mismatch")
    product = parse_json((wd / "product.json").read_text())["modules"]["compare"]
    check_product(product, gate)
    require(log.count("SAT proof finished - no model found: SUCCESS!") == 2, "Missing proof")
    if maximum is not None:
        require(log.count("SAT solving finished - model found:") == 1, "Missing highest code")
    require(
        log.count("SAT proof finished - model found: FAIL!") == len(faults),
        "Missing counterexample",
    )
    return {
        "source_sha256": digest((wd / "source.sv").read_bytes()),
        "cells_sim_sha256": digest(cell_models()),
        "miter_sha256": digest(sv.encode()),
        "queries_sha256": digest(script.encode()),
        "highest_linked_code": maximum,
        "mapped_top_sha256": fingerprint(gate),
        "cells": dict(Counter(c["type"] for c in gate["cells"].values())),
        "after_sampled_clear": "inductive",
        "detected_faults": faults,
    }


def synthesize(wd, top, timeout=90):
    require(top in ("ww_monitor", "ww_reference"), "Unknown observer")
    script = f"read_verilog -sv source.sv; synth_ice40 -top {top} -json ice.json"
    execute([tool("yosys"), "-Q", "-p", script], cwd=wd, timeout=timeout)
    return parse_json((wd / "ice.json").read_text())["modules"][top]


def prove(source, top="ww_monitor", *, timeout=90, controls=False):
    with TemporaryDirectory(prefix="ww-mapped-") as folder:
        wd = Path(folder)
        (wd / "source.sv").write_text(source)
        return verify(wd, top, synthesize(wd, top, timeout), timeout, controls)


def pair(folder, controls, expected=None):
    rows = {}
    for name, method in (("reference", "shift"), ("monitor", "encoded")):
        filename = f"{name}.sv"
        source = (folder / filename).read_bytes()
        if expected:
            require(digest(source) == expected["sha256"][filename], f"Changed {folder / filename}")
        row = prove(source.decode(), f"ww_{name}", controls=controls)
        if expected:
            require(
                row["cells"] == expected["maps"][method][0]["cells"],
                f"Different mapping cell counts for {folder / filename}",
            )
        rows[name] = row
    return rows


def study(folder):
    script = digest(Path(__file__).read_bytes())
    baseline = parse_json((HERE / "results.json").read_text())["study"]["results"]
    require(len(baseline) == len({case["name"] for case in baseline}) == 8, "Missing comparison")
    results = {}
    for case in baseline:
        name = case["name"]
        results[name] = pair(folder / name, True, case)
        print(f"Checked {name}, both mappings and eight faults", file=sys.stderr, flush=True)
    require(script == digest(Path(__file__).read_bytes()), "Proof driver changed during study")
    return {
        "yosys": execute([tool("yosys"), "-V"]).strip(),
        "script_sha256": script,
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("bundle", type=Path, nargs="?", help="trusted generated pair")
    target.add_argument("--study", type=Path, help="comparison folder from make memory-study")
    parser.add_argument("--controls", action="store_true", help="require four SAT faults per mapping")
    parser.add_argument(
        "--check", action="store_true", help="compare the study with mapped-results.json"
    )
    args = parser.parse_args()
    if args.check and not args.study:
        parser.error("--check needs --study")
    if args.study:
        results = study(args.study)
        if args.check:
            expected = parse_json((HERE / "mapped-results.json").read_text())
            require(results["script_sha256"] == expected["script_sha256"], "Changed proof driver")
            require(set(results["cases"]) == set(expected["cases"]), "Changed set of cases")
            for name, maps in results["cases"].items():
                require(set(maps) == set(expected["cases"][name]), f"Changed observers for {name}")
                for kind, row in maps.items():
                    require(
                        row == expected["cases"][name][kind],
                        f"Different mapped subject or fault checks for {name} {kind}",
                    )
            print("All mapped subjects and fault checks match.")
            return
    else:
        results = pair(args.bundle, args.controls)
    print(json.dumps(results, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (Error, OSError) as exc:
        raise SystemExit(str(exc)) from None
