"""Read the complete SERV D64 monitor and wrappers independently of the emitter.

Accept a fixed synchronous monitor and only the scalar gate language needed
for the exported DUT. Quote the phase register and tap cones. Other outputs
are outside the theorem and subject to separate hardware preservation checks.
"""

from __future__ import annotations

import re
from graphlib import TopologicalSorter

from bank_terms import field
from residual_terms import number, word
from scan_terms import bit, bits, expect

PINS = ("i_ibus_adr[2]", "o_wb_ibus_adr[2]", "o_wb_ibus_cyc")
PORTS = (
    ("input", 1, "clk"),
    ("input", 1, "rst"),
    ("input", 32, "i_ibus_adr"),
    ("input", 1, "i_ibus_cyc"),
    ("output", 32, "o_ibus_rdt"),
    ("output", 1, "o_ibus_ack"),
    ("output", 32, "o_wb_ibus_adr"),
    ("output", 1, "o_wb_ibus_cyc"),
    ("input", 32, "i_wb_ibus_rdt"),
    ("input", 1, "i_wb_ibus_ack"),
)


def shape(width):
    return "" if width == 1 else f"[{width - 1}:0] "


# Both named wrappers must forward all pins, with a shared clock and reset.
DECL = ",\n    ".join(
    [f"{d} wire {shape(w)}{n}" for d, w, n in PORTS]
    + [f"output wire ww_{n}" for n in ("valid", "alarm", "sticky")]
)
LINKS = ",\n        ".join(f".{n}({n})" for _, _, n in PORTS)
ATTACHED = f"""// Compile with the original RTL and monitor.sv. Use ww_attached as top.
module ww_attached (
    {DECL}
);
    serv_aligner ww_subject (
        {LINKS}
    );
    ww_monitor ww_observer (
        .clk(clk),
        .clear(rst),
        .probe({{@pins@}}),
        .valid(ww_valid),
        .alarm(ww_alarm),
        .sticky(ww_sticky)
    );
endmodule
"""
TAIL = f"""endmodule

// Compile this file and monitor.sv. Use ww_instrumented as top.
module ww_instrumented (
    {DECL}
);
    wire [2:0] ww_taps;
    ww_exposed dut (
        {LINKS},
        .ww_taps(ww_taps)
    );
    ww_monitor observer (.clk(clk), .clear(rst), .probe(ww_taps),
                         .valid(ww_valid), .alarm(ww_alarm), .sticky(ww_sticky));
endmodule
"""


def attached(raw):
    expect(len(raw) <= 2048, "Oversized SERV attachment")
    names = re.fullmatch(re.escape(ATTACHED).replace("@pins@", r"([^\n]+)"), raw.decode("ascii"))
    expect(names is not None, "Unexpected SERV attachment")
    order = names[1].split(", ")
    expect(len(order) == 3 and all(k in PINS for k in order), "Unknown probe")
    # The leftmost Verilog concatenation operand is the most significant.
    return "(" + ", ".join(f"w.{PINS.index(k)}" for k in reversed(order)) + ")"


def wires(n, width):
    return {n} if width == 1 else {f"{n}[{i}]" for i in range(width)}


def gate(expr):
    parts = expr.split(" ")
    if len(parts) == 1:
        return ("(not {})", [expr[1:]]) if expr.startswith("~") else ("{}", parts)
    if len(parts) == 3 and parts[1] in ("&", "^"):
        return ("({} && {})" if parts[1] == "&" else "(not (beq {} {}))", parts[::2])
    expect(len(parts) == 5 and parts[1::2] == ["?", ":"], "Unsupported SERV gate")
    return "(cond {} {} {})", parts[::2]


def flattened(raw):
    """Consume each declaration and assignment. Never insert identifiers as AnTT."""
    expect(len(raw) <= 32768, "Oversized SERV bit netlist")
    text = raw.decode("ascii")
    ports = (*PORTS, ("output", 3, "ww_taps"))
    header = "module ww_exposed(" + ", ".join(n for _, _, n in ports) + ");\n"
    inputs, outputs, regs = set(), set(), {"ctrl_misal", *wires("lower_hw", 16)}
    for mode, width, name in ports:
        for kind in (mode, "wire"):
            header += f"  {kind} {shape(width)}{name};\n"
        (inputs if mode == "input" else outputs).update(wires(name, width))
    expect(text.startswith(header) and text.endswith(TAIL), "Wrong SERV wrapper or ports")
    lines = iter(text[len(header) : -len(TAIL)].split("\n"))
    nets = set(outputs)
    seen = set()
    regdecl = set()
    gates = {}
    for line in lines:
        decl = re.fullmatch(r"  wire (?:\[(31|15):0\] )?(_[0-9]{1,6}_|ack_en|ibus_rdt_concat);", line)
        if decl:
            expect(not gates and decl[2] not in seen, "Late or duplicate SERV net")
            seen.add(decl[2])
            nets.update(wires(decl[2], int(decl[1]) + 1 if decl[1] else 1))
        elif line in ("  reg ctrl_misal;", "  reg [15:0] lower_hw;"):
            expect(not gates and line not in regdecl, "Late or duplicate SERV register")
            regdecl.add(line)
        elif line == "  always @(posedge clk)":
            stmt = re.fullmatch(r"    (\S+) <= (.+);", next(lines, ""))
            expect(stmt and stmt[1] in regs and stmt[1] not in gates, "Wrong SERV register")
            gates[stmt[1]] = gate(stmt[2])
        elif line:
            stmt = re.fullmatch(r"  assign (\S+) = (.+);", line)
            expect(stmt and stmt[1] in nets and stmt[1] not in gates, "Wrong SERV driver")
            gates[stmt[1]] = gate(stmt[2])
    expect(len(regdecl) == 2 and outputs | regs <= gates.keys(), "Undriven SERV port or register")
    literals = {"1'h0": "false", "1'h1": "true"}
    available = inputs | gates.keys() | literals.keys()
    for _, args in gates.values():
        expect(set(args) <= available, "Undriven SERV operand")
    # Only the combinational graph must be acyclic. Register reads
    # denote the old value, independently of textual assignment order.
    TopologicalSorter({k: a for k, (_, a) in gates.items() if k not in regs}).prepare()

    leaves = {
        **literals,
        "rst": "c",
        "ctrl_misal": "x.0",
        "i_ibus_adr[2]": "x.1",
        "i_ibus_adr[1]": "x.2",
        "i_wb_ibus_ack": "x.3",
        "i_ibus_cyc": "x.4",
    }
    budget = 96

    def expand(net):
        nonlocal budget
        budget -= 1
        expect(budget >= 0, "SERV cone exceeds quotation limit")
        if net in leaves:
            return leaves[net]
        expect(net not in regs and net in gates, "Unmodelled SERV input")
        fmt, args = gates[net]
        return fmt.format(*(expand(a) for a in args))

    fmt, args = gates["ctrl_misal"]
    phase = fmt.format(*(expand(a) for a in args))
    taps = "(" + ", ".join(expand(f"ww_taps[{i}]") for i in range(3)) + ")"
    visible = "(" + ", ".join(expand(net) for net in PINS) + ")"
    return {"phase": phase, "taps": taps, "visible": visible}


MONITOR = """// WireWitness. Sample before every rising edge, including idle clocks.
// A valid alarm at t reports the event at t - 64.
// Sample clear high first. Wait for 64 active edges before valid.
// The ring is deliberately uninitialized. Warm-up masks old storage.
// probe[0] = i_ibus_adr[2]
// probe[1] = o_wb_ibus_adr[2]
// probe[2] = o_wb_ibus_cyc
module ww_monitor (
    input wire clk, clear,
    input wire [2:0] probe,
    output wire valid, alarm,
    output reg sticky
);
    wire [1:0] candidate;
    assign candidate[0] = @lo@;
    assign candidate[1] = @hi@;
    reg [1:0] pending;
    reg warmed;
    reg [5:0] cursor;
    // One clock resolves the candidate. Another clocks the RAM output.
    // A nonzero distance below the depth keeps both ports distinct.
    wire [5:0] read_slot = cursor - 6'd@distance@;
    (* ram_style = "block" *) reg memory [0:63];
    reg delayed;
    always @(posedge clk) begin
        // Even a clear edge may overwrite an old slot. No pre-clear
        // word is live in the next epoch.
        memory[cursor] <= (pending == 2'd@a@ && (@first@)) || (pending == 2'd@b@ && (@second@));
        delayed <= memory[read_slot];
    end
    assign valid = @mask@clear && warmed;
    assign alarm = valid && @alarm@delayed;
    always @(posedge clk) begin
        pending <= candidate;
        if (@clear@clear) begin
            cursor <= 0;
            warmed <= 0;
            sticky <= 0;
        end else begin
            cursor <= cursor + 1'b@stride@;
            if (cursor == 6'd@stop@) warmed <= 1;
            if (@latch@alarm) sticky <= 1;
        end
    end
endmodule
"""


def monitor(raw):
    expect(len(raw) <= 2048, "Oversized SERV monitor")
    masks = ("lo", "hi", "first", "second")
    polarities = {"mask": "c", "alarm": "d", "clear": "c", "latch": "hit"}
    rules = {
        **dict.fromkeys(masks, r"probe == 3'd[0-7](?: \|\| probe == 3'd[0-7]){0,7}"),
        **dict.fromkeys(polarities, "!?"),
        "a": "[0-3]",
        "b": "[0-3]",
        "stride": "[01]",
        "distance": "[0-9]{1,2}",
        "stop": "[0-9]{1,2}",
    }
    pattern = re.escape(MONITOR)
    for k, regex in rules.items():
        pattern = pattern.replace(f"@{k}@", f"(?P<{k}>{regex})")
    m = re.fullmatch(pattern, raw.decode("ascii"))
    expect(m is not None, "Unsupported SERV monitor wiring, clock or equation")
    return {
        **{
            k: " || ".join("equals x " + bits(int(t[-1]), 3) for t in m[k].split(" || "))
            for k in masks
        },
        **{k: f"not {v}" if m[k] else v for k, v in polarities.items()},
        **{k: word(int(m[k]), 2) for k in ("a", "b")},
        **{k: field(number(int(m[k]), 64), 6) for k in ("distance", "stop")},
        "stride": bit(int(m["stride"])),
    }
