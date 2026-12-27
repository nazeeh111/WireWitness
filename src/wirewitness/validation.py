"""Optional independent EDA checks. Run only freshly generated jobs and trusted sources."""

from __future__ import annotations

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .attachment import check_attachment, check_qualified_ports
from .common import Error, Limit, execute, tool
from .hardware import wrapper_outputs
from .rtl import PRIMS
from .spec import require


def simulate(job, top, files, expect, timeout):
    execute([tool("iverilog"), "-g2012", "-s", top, "-o", "sim.out", *files], cwd=job, timeout=timeout)
    output = execute([tool("vvp"), "sim.out"], cwd=job, timeout=timeout)
    require(expect in output.splitlines(), f"{top} stopped without a passing replay")


def _verify_once(job, script, timeout, phase):
    try:
        log = execute([tool("yosys"), "-Q", "-p", script], cwd=job, timeout=timeout)
    except Limit:
        raise
    except Error as exc:
        raise Error(f"Yosys could not verify {phase}. {exc}") from exc
    require(
        log.count("SAT proof finished - no model found: SUCCESS!") == 1,
        f"Missing Yosys SAT proof for {phase}",
    )


def _interface(p):
    return (p["direction"], len(p["bits"]), p.get("offset", 0), p.get("upto", 0), p.get("signed", 0))


def _wiring(top, circuit, guard, width, *, masked=False, qualified=False):
    """Check actual instance connections independently of the Verilog emitter."""
    ports, cells, s = top["ports"], top["cells"], circuit.spec
    flags = wrapper_outputs(guard, masked, qualified, width)
    expected = {k: _interface(v) for k, v in circuit.ports.items()}
    expected.update({"ww_" + k: ("output", 1, 0, 0, 0) for k in flags})
    if not s.reset:
        expected["ww_clear"] = ("input", 1, 0, 0, 0)
    if masked:
        expected["ww_present"] = ("input", width, 0, 0, 0)
    require({k: _interface(v) for k, v in ports.items()} == expected, "Wrapper port shape changed")
    if qualified:
        ids = [bit for p in ports.values() for bit in p["bits"]]
        require(
            all(type(bit) is int for bit in ids) and len(set(ids)) == len(ids), "Aliased port bits"
        )
    observer_type = "ww_guard" if guard else "ww_monitor"

    def only(kind):
        matches = [c["connections"] for c in cells.values() if c["type"] == kind]
        require(len(matches) == 1, f"Wrapper must instantiate exactly one {kind}")
        return matches[0]

    dut, observer = only("ww_exposed"), only(observer_type)
    taps = dut.get("ww_taps", [])
    require(len(taps) == width, "Wrapper tap width changed")
    require(
        dut == {**{k: ports[k]["bits"] for k in circuit.ports}, "ww_taps": taps},
        "Wrapper rewired a DUT port",
    )
    other = [c for c in cells.values() if c["type"] not in ("ww_exposed", observer_type)]
    clear = ports[s.reset or "ww_clear"]["bits"]
    if s.reset and not s.active:
        require(
            len(other) == 1 and other[0]["type"] == "$_NOT_" and other[0]["connections"]["A"] == clear,
            "Missing inversion of active-low reset",
        )
        clear = other[0]["connections"]["Y"]
    else:
        require(not other, "Unexpected wrapper logic")
    require(
        observer
        == {
            "clk": ports[s.clock]["bits"],
            "clear": clear,
            "probe": taps,
            **({"present": ports["ww_present"]["bits"]} if masked else {}),
            **{k: ports["ww_" + k]["bits"] for k in flags},
        },
        "Wrapper observer wiring changed",
    )


def _transition(module, ports, spec):
    """Find the backwards closure of DUT outputs and taps through register inputs."""
    drivers, flops, initial = {}, {}, {}
    for net in module["netnames"].values():
        init = net.get("attributes", {}).get("init")
        if init:
            require(len(init) == len(net["bits"]), "Initializer width changed")
            for wire, value in zip(net["bits"], reversed(init)):
                if type(wire) is int and value in "01":
                    require(initial.setdefault(wire, value) == value, "Conflicting initializers")
    for cell in module["cells"].values():
        kind, con = cell["type"], cell["connections"]
        if kind == "$scopeinfo":
            continue
        if kind in PRIMS:
            out = con["Y"][0]
        else:
            require(
                re.fullmatch(r"\$_DFF_P(?:[NP][01])?_", kind)
                and con["C"] == ports[spec.clock]["bits"],
                f"Unexpected register or clock on re-import ({kind})",
            )
            if "R" in con:
                require(
                    spec.reset
                    and con["R"] == ports[spec.reset]["bits"]
                    and (kind[-3] == "P") == bool(spec.active),
                    "Wrapper asynchronous reset changed",
                )
            out = con["Q"][0]
            flops[out] = (kind, initial.get(out), con["D"][0])
        require(out not in drivers, "Multiple transition drivers")
        drivers[out] = cell
    todo = [b for p in ports.values() if p["direction"] == "output" for b in p["bits"]]
    seen, live, logic = set(), {}, {}
    while todo:
        b = todo.pop()
        if b in seen or b not in drivers:
            continue
        seen.add(b)
        if b in flops:
            live[b] = flops[b]
            todo.append(live[b][2])
        else:
            cell = drivers[b]
            logic[f"ww_gate_{b}"] = {**cell, "attributes": {}}
            todo.extend(cell["connections"][k][0] for k in PRIMS[cell["type"]])
    return live, logic


def _cut(ports, logic, state, order):
    """Expose current state as free inputs and next state as outputs."""
    ports = dict(ports)
    if order:
        ports["ww_entry"] = {"direction": "input", "bits": list(order)}
        ports["ww_next"] = {"direction": "output", "bits": [state[x][2] for x in order]}
    return {
        "attributes": {},
        "ports": ports,
        "cells": logic,
        "netnames": {
            k: {"hide_name": 0, "bits": p["bits"], "attributes": {}} for k, p in ports.items()
        },
    }


def _compare(job, circuit, gate, taps, timeout):
    """One arbitrary transition, independent of the detector and window.

    Align every state bit feeding an output or tap transitively. An internal
    wire may have many aliases. Demand a bijection, then check the clock,
    asynchronous reset and known power-up bits before cutting the registers.
    """
    gold = circuit.module
    ports = {**gold["ports"], "ww_taps": taps}
    require(
        {k: _interface(v)[:4] for k, v in ports.items()}
        == {k: _interface(v)[:4] for k, v in gate["ports"].items()},
        "Exposed DUT dimensions differ",
    )
    gold_state, gold_logic = _transition(gold, ports, circuit.spec)
    gate_state, gate_logic = _transition(gate, gate["ports"], circuit.spec)
    pairs = set()
    for name in gold["netnames"].keys() & gate["netnames"].keys():
        x, y = gold["netnames"][name], gate["netnames"][name]
        if x["hide_name"] or y["hide_name"] or len(x["bits"]) != len(y["bits"]):
            continue
        pairs.update(
            (i, j) for i, j in zip(x["bits"], y["bits"]) if i in gold_state and j in gate_state
        )
    require(
        len(gold_state) == len(pairs) == len(gate_state)
        and {i for i, _ in pairs} == gold_state.keys()
        and {j for _, j in pairs} == gate_state.keys(),
        "Cannot match every live state bit of the exposed DUT",
    )
    require(
        all(gold_state[i][:2] == gate_state[j][:2] for i, j in pairs),
        "Register reset or initializer changed",
    )
    alignment = sorted(pairs)
    design = {
        "modules": {
            "ww_gold": _cut(ports, gold_logic, gold_state, [i for i, _ in alignment]),
            "ww_gate": _cut(gate["ports"], gate_logic, gate_state, [j for _, j in alignment]),
        }
    }
    (job / "transition.json").write_text(json.dumps(design))
    # Both sides see the same arbitrary Boolean inputs and current state.
    # $eqx in miter -equiv compares any remaining literal X values as well.
    script = (
        "read_json transition.json; hierarchy -check; "
        "miter -equiv -flatten ww_gold ww_gate ww_compare; "
        "hierarchy -top ww_compare; opt_merge; opt_clean; check -assert; "
        "sat -verify -enable_undef -set-def-inputs -prove trigger 0"
    )
    _verify_once(job, script, timeout, "DUT outputs, taps and next state")
    return {
        "state_bits": len(gold_state),
        "dut_output_bits": sum(
            len(p["bits"]) for p in gold["ports"].values() if p["direction"] == "output"
        ),
        "tap_bus_bits": len(taps["bits"]),
    }


def check_preservation(job, circuit, rtl, timeout, taps, *, masked=False, qualified=False):
    """Re-import the actual generated wrapper and check its DUT and taps."""
    require(rtl in ("monitor.sv", "guard.sv"), "Unexpected observer file")
    script = (
        f"read_verilog -sv -noautowire {rtl} instrumented.sv; "
        "hierarchy -check -top ww_instrumented; proc; techmap; dffunmap; simplemap; "
        "check -assert; write_json reimport.json"
    )
    execute([tool("yosys"), "-Q", "-p", script], cwd=job, timeout=timeout)
    revised = json.loads((job / "reimport.json").read_text())["modules"]
    width = len(taps["bits"])
    _wiring(
        revised["ww_instrumented"],
        circuit,
        rtl == "guard.sv",
        width,
        masked=masked,
        qualified=qualified,
    )
    if qualified:
        check_qualified_ports(revised, width)
    return _compare(job, circuit, revised["ww_exposed"], taps, timeout)


def _reachable(graph):
    """Visit just the predicate, dropping a guard's inverse-witness logic."""
    live = {abs(graph["root"])}
    for i in range(len(graph["nodes"]) + 1, 1, -1):
        if i in live:
            node = graph["nodes"][i - 2]
            if isinstance(node, list):
                live.update(abs(j) for j in node)
    return {i: node for i, node in enumerate(graph["nodes"], 2) if i in live}


def _word_miter(circuit, record, guard, taps, *, reference=False, fixed_observations=False):
    """Build a second reference straight from the proof record.

    Compare against the two original guard images before they are merged
    for export. Drive the observer with free probes so even physically
    inconsistent words must produce the right flags.
    """
    graphs = (
        [record["classes"][k]["image"] for k in ("bad", "clear")] if guard else [record["detector"]]
    )
    cones = [_reachable(g) for g in graphs]
    oldest = {}
    for cone in cones:
        for term in cone.values():
            if isinstance(term, str):
                name, age = term.rsplit("@", 1)
                oldest[name] = max(int(age), oldest.get(name, 0))
    if fixed_observations:
        # A replacement trigger may read declared pins unused by the
        # reference. Derive their positions from the original project.
        spec = circuit.spec
        require(not guard and not spec.last and not spec.candidates, "Expected fixed current pins")
        bus = {label: 0 for label, _ in circuit.expand(spec.observed)}
        require(oldest.items() <= bus.items(), "Detector uses an unlisted pin")
        oldest = bus
    pins = sorted(oldest)
    expected = [circuit.wires(name)[0] for name in pins] or ["0"]
    require(
        all(len(circuit.wires(k)) == 1 for k in pins) and taps == expected,
        "Exported taps differ from the observer evidence",
    )
    width = max(1, len(pins))
    code = [
        f"module ww_word(input clk, clear, input [{width - 1}:0] probe, output equal);",
        "wire valid;",
    ]
    # One scalar register per retained age, independent of the generated
    # packed shift direction and naming.
    samples = {}
    for index, name in enumerate(pins):
        prev = f"probe[{index}]"
        samples[f"{name}@0"] = prev
        for age in range(1, oldest[name] + 1):
            reg = f"sample_{len(samples)}"
            code.append(f"reg {reg}; always @(posedge clk) {reg} <= {prev};")
            samples[f"{name}@{age}"] = prev = reg

    def value(refs, index):
        return refs[index] if index > 0 else f"(!{refs[-index]})"

    for number, (cone, graph) in enumerate(zip(cones, graphs, strict=True)):
        refs = {1: "1'b1"}
        for index, node in cone.items():
            if isinstance(node, str):
                refs[index] = samples[node]
            else:
                name = f"g{number}_{index}"
                a, b = (value(refs, x) for x in node)
                code.append(f"wire {name} = {a} && {b};")
                refs[index] = name
        code.append(f"wire class_{number} = {value(refs, graph['root'])};")
    if guard:
        # {bad, clear} determines exactly one valid flag mask.
        code += [
            "wire p, c, a, i;",
            "ww_guard subject(clk, clear, probe, valid, p, c, a, i);",
            "wire [3:0] flags = {p, c, a, i};",
            "assign equal = valid && (flags == (class_0 ?",
            "    (class_1 ? 4'b1010 : 4'b1100) : (class_1 ? 4'b0000 : 4'b0001)));",
        ]
    else:
        code += [
            "wire alarm, sticky;",
            ("ww_reference" if reference else "ww_monitor")
            + " subject(clk, clear, probe, valid, alarm, sticky);",
            "assign equal = valid && (alarm == class_0);",
        ]
    return "\n".join([*code, "endmodule", ""]), len(pins)


def check_observer(job, circuit, rtl, record, timeout, taps, *, fixed_observations=False):
    """Check all probe histories at the decision edge with no DUT assumptions."""
    require(rtl in ("monitor.sv", "guard.sv", "reference.sv"), "Unexpected observer file")
    text, pins = _word_miter(
        circuit,
        record,
        rtl == "guard.sv",
        taps["bits"],
        reference=rtl == "reference.sv",
        fixed_observations=fixed_observations,
    )
    (job / "word.sv").write_text(text)
    count = circuit.spec.last + 1
    reset = circuit.spec.start == "reset"
    steps = count + int(reset)
    clear = "-set clear 0" + (" -set-at 1 clear 1" if reset else "")
    script = (
        f"read_verilog -sv -noautowire {rtl} word.sv; prep -top ww_word -flatten; "
        "sat -verify -enable_undef -set-def-inputs -set-init-def "
        f"-seq {steps} {clear} -prove-skip {steps - 1} -prove equal 1"
    )
    _verify_once(job, script, timeout, "the exported observer on all probe words")
    return {"pin_bits": pins, "samples": count, "word_bits": pins * count}


def check_eda(
    files, sources, timeout=120, *, circuit=None, observer=None, pins=None, fixed_observations=False
):
    """Re-run, never merely parse the producer's logs or execute bundle scripts."""
    result = {}
    with TemporaryDirectory(prefix="ww-audit-") as directory:
        job = Path(directory)
        for k, v in files.items():
            (job / k).write_text(v)
        if "source_tb.sv" in files:
            paths = []
            for i, text in enumerate(sources.values()):
                paths.append(f"src{i}.sv")
                (job / paths[-1]).write_text(text)
            extra = ["monitor.sv", "instrumented.sv"] if "monitor.sv" in files else []
            simulate(
                job,
                "ww_source_replay",
                ["source_tb.sv", *paths, *extra],
                "WIREWITNESS SOURCE PASS",
                timeout,
            )
            if extra:
                result["integration_replay"] = True
            result["source_replay"] = True
        if "monitor.sv" in files or "guard.sv" in files:
            rtl = "guard.sv" if "guard.sv" in files else "monitor.sv"
            simulate(job, "ww_replay", [rtl, "replay_tb.sv"], "WIREWITNESS MONITOR PASS", timeout)
            result["guard_replay" if rtl == "guard.sv" else "monitor_replay"] = True
            execute(
                [
                    tool("iverilog"),
                    "-g2012",
                    "-s",
                    "ww_instrumented",
                    "-o",
                    "integrated.out",
                    rtl,
                    "instrumented.sv",
                ],
                cwd=job,
                timeout=timeout,
            )
            result["integration_elaborated"] = True
            require(circuit is not None, "Missing original DUT for preservation check")
            require(observer is not None, "Missing observer evidence for hardware comparison")
            # Link the exported DUT and record through the exact same tap bus
            # used by the bounded property miter, with no DUT assumptions here.
            taps = json.loads(files["miter.json"])["modules"]["ww_exposed"]["ports"]["ww_taps"]
            result["dut_preservation"] = check_preservation(job, circuit, rtl, timeout, taps)
            if "memory" in observer:
                require(
                    rtl == "monitor.sv" and {"relation.sv", "reference.sv"} <= files.keys(),
                    "Missing memory reference or state relation",
                )
                result["window_equivalence"] = check_observer(
                    job, circuit, "reference.sv", observer, timeout, taps
                )
                result["state_relation"] = "all_binary_transitions"
            else:
                result["observer_equivalence"] = check_observer(
                    job, circuit, rtl, observer, timeout, taps, fixed_observations=fixed_observations
                )
            if "attached.sv" in files:
                require(pins is not None, "Missing pin map for source attachment")
                result["attachment"] = check_attachment(
                    circuit,
                    pins,
                    sources,
                    files[rtl],
                    files["attached.sv"],
                    guard=rtl == "guard.sv",
                    timeout=timeout,
                )
            log = execute([tool("yosys"), "-Q", "-s", "check.ys"], cwd=job, timeout=timeout)
            expected = files["check.ys"].count("sat -verify")
            require(
                expected > 0
                and log.count("SAT proof finished - no model found: SUCCESS!") == expected,
                "Yosys did not report every expected SAT proof",
            )
            result["yosys_sat_checks"] = expected
    return result


def ice40(text: str, *, top="ww_monitor", route=False, seed=1, timeout=180):
    """Map standalone RTL. Optional unconstrained-pin P&R estimates, never measurements on silicon."""
    with TemporaryDirectory(prefix="ww-ice-") as directory:
        wd = Path(directory)
        (wd / "top.sv").write_text(text)
        script = (
            f"read_verilog -sv top.sv; synth_ice40 -top {top} -json ice.json; "
            "tee -o stats.json stat -json"
        )
        execute([tool("yosys"), "-Q", "-p", script], cwd=wd, timeout=timeout)
        stats = json.loads((wd / "stats.json").read_text())["design"]["num_cells_by_type"]
        result = {
            "lut4": stats.get("SB_LUT4", 0),
            "ff": sum(v for k, v in stats.items() if k.startswith("SB_DFF")),
            "carry": stats.get("SB_CARRY", 0),
            "ram": sum(v for k, v in stats.items() if k.startswith("SB_RAM")),
            "cells": stats,
        }
        if route:
            execute(
                [
                    tool("nextpnr-ice40"),
                    "--hx8k",
                    "--package",
                    "ct256",
                    "--json",
                    "ice.json",
                    "--asc",
                    "layout.asc",
                    "--freq",
                    "48",
                    "--seed",
                    str(seed),
                    "--report",
                    "report.json",
                    "--pcf-allow-unconstrained",
                    "--timing-allow-fail",
                ],
                cwd=wd,
                timeout=timeout,
            )
            report = json.loads((wd / "report.json").read_text())
            result["route"] = {
                "part": "iCE40-HX8K-CT256",
                "target_mhz": 48,
                "seed": seed,
                "pin_constraints": False,
                "logic_cells": report["utilization"]["ICESTORM_LC"]["used"],
                "clock_mhz": {k: round(v["achieved"], 3) for k, v in report.get("fmax", {}).items()},
                "unconstrained_io": True,
            }
    return result
