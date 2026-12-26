"""One-step refinement of a standalone mapped ww_delay_store.

Recover word locations from the mapped write address and the cell's read
lanes. Expose the expanded Yosys RAM model and assert the full logical
write, hold, read and cursor equations for arbitrary binary contents.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from wirewitness.common import ProcessFailure, canonical, digest, execute, tool
from wirewitness.spec import integer, require

TOP = "ww_delay_store"
RAM = "memory.0.0"


def layout(gate, depth, width):
    """Reconstruct the physical slot and lane for each logical word bit."""
    integer(depth, "depth", 2, 512)
    integer(width, "width", 2, 16)
    address = (depth - 1).bit_length()
    ports = gate["ports"]
    shape = {"clk": 1, "clear": 1, "incoming": width, "word": width}
    require(set(ports) == set(shape), "Unexpected memory interface")
    for k, n in shape.items():
        port = ports[k]
        require(
            len(port["bits"]) == n
            and port["direction"] == ("output" if k == "word" else "input")
            and not any(port.get(flag) for flag in ("upto", "offset", "signed")),
            "Changed memory port width or orientation",
        )
    clk = ports["clk"]["bits"]
    cursor = gate["netnames"].get("cursor", {}).get("bits", [])
    wires = cursor + [b for p in ports.values() for b in p["bits"]]
    require(
        len(cursor) == address
        and all(type(x) is int for x in wires)
        and len(wires) == len(set(wires)),
        "Missing or aliased ring signals",
    )
    cells = gate["cells"]
    require(RAM in cells and cells[RAM]["type"] == "SB_RAM40_4K", "Expected a single iCE40 block RAM")
    state = []
    for name, cell in cells.items():
        kind, pins = cell["type"], cell["connections"]
        if name == RAM:
            clocks = ("RCLK", "WCLK")
        elif kind in ("SB_LUT4", "SB_CARRY"):
            clocks = ()
        else:
            require(re.fullmatch(r"SB_DFFE?(?:S[RS])?", kind), f"Unsupported cell {kind}")
            clocks = ("C",)
            state.extend(pins["Q"])
        require(all(pins.get(k) == clk for k in clocks), "Unexpected gate clock")
        for k, bits in pins.items():
            require(k in clocks or clk[0] not in bits, "Clock used as data")
            require(all(type(x) is int or x in ("0", "1") for x in bits), "Non-binary primitive pin")
    require(Counter(state) == Counter(cursor), "Unexpected mapped registers")
    ram = cells[RAM]
    p, pins = ram["parameters"], ram["connections"]
    mode = int(p["READ_MODE"], 2)
    require(0 <= mode <= 3 and int(p["WRITE_MODE"], 2) == mode, "Expected symmetric RAM modes")
    require(
        len(pins["RDATA"]) == len(pins["WDATA"]) == len(pins["MASK"]) == 16,
        "Malformed RAM data or mask width",
    )
    require(all(pins[k] == ["1"] for k in ("RCLKE", "WCLKE", "WE", "RE")), "Disabled RAM port")
    wa, ra = pins["WADDR"], pins["RADDR"]
    require(
        len(wa) == len(ra) == 11
        and Counter(x for x in wa if type(x) is int) == Counter(cursor)
        and all(type(x) is int or x == y == "0" for x, y in zip(wa, ra, strict=True)),
        "Invalid RAM address permutation or padding",
    )
    index = [wa.index(x) for x in cursor]
    require(max(index) < 8 + mode, "Write address aliases physical slots")
    read = [ra[j] for j in index]
    # In mode m each physical group of 2^m columns shares an I/O
    # pin. High address bits select a column within the group.
    group = 1 << mode
    data = pins["RDATA"]
    lanes = []
    for w in ports["word"]["bits"]:
        require(data.count(w) == 1, "Expected a direct RAM output")
        lane = data.index(w)
        require(lane % group == (group - 1) // 2, "Unexpected read lane")
        lanes.append(lane)
    slots = []
    for i in range(1 << address):
        physical = sum(((i >> j) & 1) << k for j, k in enumerate(index))
        slots.append((physical & 255, [(k // group) * group + (physical >> 8) for k in lanes]))
    require(
        len({(r, j) for r, cols in slots for j in cols}) == len(slots) * width, "Aliased storage bits"
    )
    return slots, read, lanes


def miter(slots, depth, width):
    a = (depth - 1).bit_length()
    rows = sorted({r for r, _ in slots})
    lines = [
        f"""module ww_step(
    input wire clk, clear,
    input wire [{width - 1}:0] incoming,
    input wire [{a - 1}:0] address,
    output wire ok
);
    wire [{a - 1}:0] cursor, read_slot;
    wire [{width - 1}:0] word;
    wire [{width - 1}:0] store [0:{len(slots) - 1}];"""
    ]
    lines.extend(f"    wire [15:0] row_{r};" for r in rows)
    for i, (r, cols) in enumerate(slots):
        bits = ", ".join(f"row_{r}[{k}]" for k in reversed(cols))
        lines.append(f"    assign store[{i}] = {{{bits}}};")
    lines.append(f"    {TOP} dut(")
    lines.extend(f"        .\\{RAM}.memory[{r}] (row_{r})," for r in rows)
    lines.append(f"""        .*
    );
    wire [{a - 1}:0] next = cursor == {depth - 1} ? 0 : cursor + 1;
    reg [{a - 1}:0] chosen, expected_cursor;
    reg [{width - 1}:0] expected_read, expected_slot;
    // One unconstrained address witnesses any omitted write or accidental
    // change to an unselected word. Clear must recover every old cursor.
    reg apply, active, apart;
    always @(posedge clk) begin
        apply <= clear || cursor < {depth};
        active <= !clear && cursor < {depth};
        apart <= read_slot == next && read_slot != cursor;
        chosen <= address;
        expected_cursor <= clear ? 0 : next;
        expected_slot <= cursor == address ? incoming : store[address];
        expected_read <= store[next];
    end
    assign ok = (!apply || cursor == expected_cursor) &&
        (!active || (apart && word == expected_read && store[chosen] == expected_slot));
endmodule
""")
    script = f"""read_json gate.json
read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS cells_sim.v
hierarchy -simcheck -top {TOP}
proc -noopt
flatten
opt_clean
delete {TOP}/t:$meminit*
setattr -unset init {TOP}/w:*
select -assert-none {TOP}/a:init {TOP}/t:$meminit*
memory_share
opt_clean
memory_map
opt_expr
opt_clean
check -assert -noinit
select -assert-none {TOP}/a:init
select -assert-none {TOP}/t:*latch* {TOP}/t:*ff* {TOP}/t:$dff %d %u
select -assert-none {TOP}/t:$dff {TOP}/r:CLK_POLARITY=1'1 %d {TOP}/r:CLK_POLARITY=1 %d
select -assert-none {TOP}/t:$dff {TOP}/w:clk %co1:+[$dff,CLK] %d
select -module {TOP}
select -assert-count {len(rows)} w:{RAM}.memory*
expose w:{RAM}.memory* w:cursor w:read_slot
select -clear
read_verilog -sv -noautowire miter.sv
prep -top ww_step -flatten
check -assert -noinit
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove ok 1
"""
    return "\n".join(lines), script


def verify(gate, depth, width, *, controls=False, timeout=300):
    """Check a fresh Yosys JSON module. Inputs and hardware tools must be trusted."""
    slots, _, lanes = layout(gate, depth, width)
    text, script = miter(slots, depth, width)
    root = Path(execute([tool("yosys-config"), "--datdir"]).strip())
    models = (root / "ice40/cells_sim.v").read_bytes()
    faults = []
    with TemporaryDirectory() as tmp:
        wd = Path(tmp)
        (wd / "cells_sim.v").write_bytes(models)
        (wd / "miter.sv").write_text(text)
        (wd / "mapped.ys").write_text(script)

        def run(instance):
            _, bus, _ = layout(instance, depth, width)
            labeled = deepcopy(instance)
            nets = labeled["netnames"]
            require("read_slot" not in nets, "Mapped name collision")
            nets["read_slot"] = {"bits": bus, "attributes": {}, "hide_name": 0}
            (wd / "gate.json").write_bytes(canonical({"modules": {TOP: labeled}}))
            log = execute([tool("yosys"), "-Q", "-s", "mapped.ys"], cwd=wd, timeout=timeout)
            require(
                "Resizing cell port" not in log
                and log.count("SAT proof finished - no model found: SUCCESS!") == 1,
                "Mapped step or port width check failed",
            )

        run(gate)
        if controls:
            alias = deepcopy(gate)
            miswire = deepcopy(gate)
            pin = alias["cells"][RAM]["connections"]
            pin["RADDR"] = pin["WADDR"]
            data = miswire["cells"][RAM]["connections"]["WDATA"]
            i, j = lanes[:2]
            data[i], data[j] = data[j], data[i]
            for key, mutant in [("RADDR", alias), ("WDATA", miswire)]:
                try:
                    run(mutant)
                except ProcessFailure as exc:
                    require("proof did fail" in str(exc), str(exc))
                    faults.append(key)
                else:
                    raise ValueError(f"Missed mapped mutation {key}")
    # As in the other mapped experiments, remove platform-specific source paths.
    record = deepcopy(gate)
    for obj in (record, *record["cells"].values(), *record["netnames"].values()):
        obj.get("attributes", {}).pop("src", None)
    return {
        "gate_sha256": digest(canonical(record)),
        "depth": depth,
        "width": width,
        "slots": len(slots),
        "cells_sim_sha256": digest(models),
        "miter_sha256": digest(text.encode()),
        "script_sha256": digest(script.encode()),
        "detected_faults": faults,
    }


def prove(monitor, depth, width, *, controls=False, timeout=300):
    """Synthesize the store alone, preserving all bits of its external word."""
    script = f"read_verilog -sv -noautowire monitor.sv; synth_ice40 -top {TOP} -json gate.json"
    with TemporaryDirectory() as tmp:
        wd = Path(tmp)
        (wd / "monitor.sv").write_text(monitor)
        execute([tool("yosys"), "-Q", "-p", script], cwd=wd, timeout=timeout)
        gate = json.loads((wd / "gate.json").read_bytes())["modules"][TOP]
    result = verify(gate, depth, width, controls=controls, timeout=timeout)
    return {
        "monitor_sha256": digest(monitor.encode()),
        "synthesis_sha256": digest(script.encode()),
        **result,
    }
