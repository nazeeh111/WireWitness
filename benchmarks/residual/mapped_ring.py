"""Inductively check a compiled pulse ring in a Yosys iCE40 standalone map.

The proof expands the actual SB_RAM40_4K model supplied by Yosys. It reuses
the source queue invariant with each logical slot bound to a physical bit
and the read address recovered from the physical address bus.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import mapped

from wirewitness.common import ProcessFailure, canonical, digest, execute, tool
from wirewitness.spec import require

RAM = "memory.0.0"


def layout(gate):
    """Recover the permuted write index and the matching physical read index."""
    ports, nets, cells = gate["ports"], gate["netnames"], gate["cells"]
    clk = ports["clk"]["bits"]
    cursor = nets["cursor"]["bits"]
    require(
        2 <= len(cursor) <= 8
        and len(cursor) == len(set(cursor))
        and all(type(x) is int for x in cursor),
        "Invalid mapped cursor",
    )
    state = [*cursor, *nets["pending"]["bits"], *nets["warmed"]["bits"], *ports["sticky"]["bits"]]
    actual = []
    for name, cell in cells.items():
        kind, wires = cell["type"], cell["connections"]
        if kind == "SB_RAM40_4K":
            require(name == RAM, "Unexpected extra RAM")
            clocks = ("WCLK", "RCLK")
        elif kind in {"SB_CARRY", "SB_LUT4"}:
            clocks = ()
        else:
            require(re.fullmatch(r"SB_DFFE?(?:S[RS])?", kind), f"Unsupported primitive {kind}")
            actual.extend(wires["Q"])
            clocks = ("C",)
        require(all(wires[k] == clk for k in clocks), "Unexpected physical clock")
        for k, bits in wires.items():
            require(k in clocks or clk[0] not in bits, "Clock used as data")
            require(all(type(x) is int or x in ("0", "1") for x in bits), "Nonbinary primitive pin")
    require(
        len(state) == len(set(state)) and Counter(state) == Counter(actual),
        "Unexpected mapped registers",
    )
    require(RAM in cells and cells[RAM]["type"] == "SB_RAM40_4K", "Missing mapped RAM")
    ram = cells[RAM]
    params = ram["parameters"]
    require(
        int(params["READ_MODE"], 2) == int(params["WRITE_MODE"], 2) == 3,
        "Expected two-bit physical RAM ports",
    )
    pin = ram["connections"]
    require(all(pin[k] == ["1"] for k in ("RCLKE", "RE", "WCLKE", "WE")), "Disabled RAM port")
    wa, ra = pin["WADDR"], pin["RADDR"]
    require(
        len(wa) == len(ra) == 11 and Counter(x for x in wa if type(x) is int) == Counter(cursor),
        "Physical write address is not a cursor permutation",
    )
    require(
        all(type(x) is int or x == y == "0" for x, y in zip(wa, ra, strict=True)),
        "Mismatched RAM address padding",
    )
    bits = [wa.index(x) for x in cursor]
    read = [ra[i] for i in bits]
    lane = pin["RDATA"].index(nets["delayed"]["bits"][0])
    require(lane in (3, 11), "Unexpected physical signal lane")
    slots = []
    for index in range(1 << len(cursor)):
        # In mode 3 the low eight address bits pick the 16-bit cell-model
        # row. The high three select a bit in each group of eight lanes.
        address = sum((index >> i & 1) << pos for i, pos in enumerate(bits))
        slots.append((address & 255, (lane & 8) + (address >> 8)))
    require(len(set(slots)) == len(slots), "Aliased storage slots")
    return slots, read


def miter(step, slots):
    """Bind the existing resolver proof to the expanded physical RAM rows."""
    rows = sorted({r for r, _ in slots})
    old = (
        "    ww_monitor dut(\n"
        + "\n".join(f"        .\\memory[{i}] (store[{i}])," for i in range(len(slots)))
        + "\n"
    )
    require(step.count(old) == 1, "Changed source ring interface")
    lines = [
        *(f"    wire [15:0] row_{r};" for r in rows),
        *(f"    assign store[{i}] = row_{r}[{j}];" for i, (r, j) in enumerate(slots)),
        "    ww_monitor dut(",
        *(f"        .\\{RAM}.memory[{r}] (row_{r})," for r in rows),
    ]
    script = f"""read_json gate.json
read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS cells_sim.v
hierarchy -simcheck -top ww_monitor
proc -noopt
flatten
opt_clean
# Widen the proof to arbitrary binary power-up registers and RAM.
delete ww_monitor/t:$meminit*
setattr -unset init ww_monitor/w:*
select -assert-none ww_monitor/a:init ww_monitor/t:$meminit*
memory_share
opt_clean
memory_map
opt_expr
opt_clean
check -assert -noinit
select -assert-none ww_monitor/a:init
select -assert-none ww_monitor/t:*latch* ww_monitor/t:*ff* ww_monitor/t:$dff %d %u
select -assert-none ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %d ww_monitor/r:CLK_POLARITY=1 %d
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
select -module ww_monitor
select -assert-count {len(rows)} w:{RAM}.memory*
expose w:{RAM}.memory* w:warmed w:cursor w:read_slot w:pending w:delayed
select -clear
read_verilog -sv -noautowire mapped_step.sv
prep -top ww_step -flatten
check -assert -noinit
sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove outputs_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove state_ok 1
"""
    return step.replace(old, "\n".join(lines) + "\n"), script


def verify(wd, gate, step, *, controls=False, timeout=240):
    """Check one trusted standalone JSON module and its exported step.sv."""
    slots, read = layout(gate)
    ref, script = miter(step, slots)
    models = mapped.cell_models()
    (wd / "cells_sim.v").write_bytes(models)
    (wd / "mapped_step.sv").write_text(ref)
    (wd / "mapped.ys").write_text(script)

    def run(instance):
        _, bus = layout(instance)
        # Give the physical bus a name. Add no cells and change no pin.
        labeled = deepcopy(instance)
        nets = labeled["netnames"]
        require(
            "read_slot" not in nets or nets["read_slot"]["bits"] == bus, "Read address name conflict"
        )
        nets["read_slot"] = {"hide_name": 0, "bits": bus, "attributes": {}}
        (wd / "gate.json").write_bytes(canonical({"modules": {"ww_monitor": labeled}}))
        log = execute([tool("yosys"), "-Q", "-s", "mapped.ys"], cwd=wd, timeout=timeout)
        require("Resizing cell port" not in log, "Mapped port width mismatch")
        require(
            log.count("SAT proof finished - no model found: SUCCESS!") == 2,
            "Missing mapped queue checks",
        )

    faults = []
    if controls:
        pin = gate["cells"][RAM]["connections"]
        require(read != gate["netnames"]["cursor"]["bits"], "Read aliases write")
        lane = pin["RDATA"].index(gate["netnames"]["delayed"]["bits"][0])
        alias = deepcopy(gate)
        alias["cells"][RAM]["connections"]["RADDR"] = pin["WADDR"]
        wrong = deepcopy(gate)
        pending = gate["netnames"]["pending"]["bits"]
        if len(pending) == 1:
            require(pin["WDATA"][lane] != pending[0], "Need a confirmation gate for fault injection")
            wrong["cells"][RAM]["connections"]["WDATA"][lane] = pending[0]
        else:
            # A bypass can discard live pending bits before we expose them.
            # Complement the response at its driver to preserve the cone.
            drivers = [
                cell
                for cell in wrong["cells"].values()
                if cell["type"] == "SB_LUT4" and cell["connections"]["O"] == [pin["WDATA"][lane]]
            ]
            require(len(drivers) == 1, "Expected a single LUT driving the RAM write bit")
            params = drivers[0]["parameters"]
            params["LUT_INIT"] = f"{int(params['LUT_INIT'], 2) ^ 0xFFFF:016b}"
        for port, bad in (("RADDR", alias), ("WDATA", wrong)):
            try:
                run(bad)
            except ProcessFailure as exc:
                require("proof did fail" in str(exc), str(exc))
                faults.append(port)
            else:
                raise ValueError(f"Undetected RAM fault at {port}")
    run(gate)
    return {
        "gate": mapped.fingerprint(gate),
        "cells_sim_sha256": digest(models),
        "mapped_miter_sha256": digest(ref.encode()),
        "script_sha256": digest(script.encode()),
        "source_step_sha256": digest(step.encode()),
        "slots": len(slots),
        "after_sampled_clear": "inductive",
        "detected_faults": faults,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path, nargs="+")
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    results = []
    for bundle in args.bundle:
        with TemporaryDirectory() as tmp:
            wd = Path(tmp)
            source = (bundle / "monitor.sv").read_bytes()
            (wd / "monitor.sv").write_bytes(source)
            script = (
                "read_verilog -sv -noautowire monitor.sv; synth_ice40 -top ww_monitor -json ice.json"
            )
            execute([tool("yosys"), "-Q", "-p", script], cwd=wd, timeout=240)
            gate = json.loads((wd / "ice.json").read_bytes())["modules"]["ww_monitor"]
            result = verify(wd, gate, (bundle / "step.sv").read_text(), controls=args.controls)
            results.append({"monitor_sha256": digest(source), **result})
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
