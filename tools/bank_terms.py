"""Strict reader of the cap-three, D=128 AXI write pulse bank."""

from __future__ import annotations

import re
from pathlib import Path

from access_terms import path
from residual_terms import number, tape
from scan_terms import bit, expect

BASE = Path(__file__).resolve().parents[1] / "theory/access"
CLAIMS = [
    "bank-taps",
    "first-law",
    "second-law",
    "triple-law",
    "triple-padding",
    "tail-wired",
    "bank-wired",
    "bank-widths",
    "bank-seed",
    "bank-rules",
    "bank-legal",
    "bank-ready",
    "counted",
    "stable",
    "age-law",
    "bank-reset",
    "bank-sticky",
    "bank-registers",
    "bank-pre-edge",
    "bank-timed",
    "bank-exact",
    "lockstep",
    "bank-all-clocks",
    "short-prices",
    "bank-admissible",
    "bank-optimal",
    "binary-counts",
    "bank-count",
    "bank-limits",
    "bank-cycle",
    "unsegmented-fit",
    "unsegmented-minimum",
]
HEADER = """// WireWitness. Sample before each rising edge, including idle clocks.
// A valid alarm at t reports the event at t - 128.
// Wait for 128 active edges after a sampled clear.
// Valid marks warm-up only. Use legal streams and clear across a rising edge.
// probe[0] = reg_wr_en
// probe[1] = s_axil_awready
// probe[2] = s_axil_wready
module ww_monitor (
    input wire clk, clear,
    input wire [2:0] probe,
    output wire valid, alarm,
    output reg sticky
);"""


def field(v, n):
    """MSB-first constants in probe comparisons and fill logic."""
    return tape(bit((v >> i) & 1) for i in reversed(range(n)))


def decode(text):
    """Extract the codebook masks and control constants. Check all connections."""
    expect(len(text) < 16384, "Oversized bank")
    body = iter(text.decode("ascii").split("\n"))

    def literal(line):
        expect(next(body, None) == line, f"Expected {line}")

    def read(pattern):
        m = re.fullmatch(pattern, next(body, ""))
        expect(m is not None, f"Expected {pattern}")
        return m.groups()

    def mask(width, label):
        prefix = f"        localparam [{width - 1}:0] {label} = {width}'h"
        (value,) = read(re.escape(prefix) + "([0-9a-fA-F]+);")
        expect(len(value) == (width + 3) // 4, "Wrong LUT width")
        raw = number(int(value, 16), 1 << width)
        return " ".join(bit((raw >> i) & 1) for i in range(width))

    for line in HEADER.split("\n"):
        literal(line)
    first, second = read(r"    wire candidate = probe == 3'd([0-7]) \|\| probe == 3'd([0-7]);")
    (c,) = read(r"    wire confirm = probe == 3'd([0-7]);")
    bindings = {
        "candidate-word": f"is-word x {field(int(first), 3)} || is-word x {field(int(second), 3)}",
        "confirm-word": f"is-word x {field(int(c), 3)}",
    }
    literal('    (* fsm_encoding = "none" *) reg [85:0] ww_memory;')
    literal("    wire [85:0] following;")
    literal("    reg [7:0] fill;")
    literal("    // Low bits hold the youngest block. SEND passes its oldest bit.")
    literal("    // Each function returns the next code followed by this outgoing bit.")
    # Only these three function bodies and this exact order of fields are supported.
    start = 0
    for i in range(44):
        b = 1 if i < 2 else 2
        name = f"advance_{min(i, 2)}"
        if i <= 2:
            literal(f"    function automatic [{b}:0] {name}(")
            resolve = ", input resolve" if i == 0 else ""
            literal(f"        input [{b - 1}:0] state, input feed{resolve});")
            bindings[f"send-{i}"] = mask(1 << b, "SEND")
            n = 1 << (b + 1 + (i == 0))
            for j in range(b):
                bindings[f"next-{i}-{j}"] = mask(n, f"NEXT_{j}")
            args = "state, resolve, feed" if i == 0 else "state, feed"
            data = ", ".join(f"NEXT_{j}[{{{args}}}]" for j in reversed(range(b)))
            carry = "SEND[state] && resolve" if i == 0 else "SEND[state]"
            literal("        " + name + " = {{" + data + "}, " + carry + "};")
            literal("    endfunction")
        group = "1 sample in 1 bit" if i < 2 else "3 samples in 2 bits"
        literal(f"    // Block {i} stores {group}.")
        literal(f"    wire carry_{i};")
        section = f"[{start + b - 1}:{start}]"
        link = "candidate, confirm" if i == 0 else f"carry_{i - 1}"
        literal(f"    assign {{following{section}, carry_{i}}} = {name}(ww_memory{section}, {link});")
        start += b
    expect(start == 86, "Wrong physical width")
    (en,) = read(r"    assign valid = !clear && \(fill >= 8'd([0-9]{1,3})\);")
    literal("    assign alarm = valid && carry_43;")
    literal("    always @(posedge clk) begin")
    (clear,) = read(r"        if \((!?)clear\) begin")
    literal("            fill <= 0;")
    literal("            ww_memory <= 0;")
    literal("            sticky <= 0;")
    literal("        end else begin")
    (limit,) = read(r"            if \(fill < 8'd([0-9]{1,3})\) fill <= fill \+ 1'b1;")
    literal("            ww_memory <= following;")
    (sticky,) = read(r"            if \((!?)alarm\) sticky <= 1;")
    literal("        end")
    literal("    end")
    literal("endmodule")
    expect(list(body) == [""], "Trailing data after segmented monitor")
    for tag, val in (("enable", en), ("limit", limit)):
        expect(int(val) < 256, "Truncated latency threshold")
        bindings[tag] = field(int(val), 8)
    bindings["clear"] = "not c" if clear else "c"
    bindings["sticky"] = "not hit" if sticky else "hit"
    return bindings


def numeral(n, *, width=72):
    """AnTT std.Binary digits are 1 and 2, in least significant order."""
    number(n, 1 << width)
    digits = []
    while n:
        n, digit = divmod(n - 1, 2)
        digits.append(f"b{digit + 1} (")
    return "".join(digits) + "b0" + ")" * len(digits)


def emit(controller, model, raw):
    """Quote the actual return cycle and the two binary width inequalities."""
    proof = model["pulse"]
    seed, cycle = proof["seed"], proof["cycle"]
    expect(len(seed) == 4 and len(cycle) == 3, "Expected a four-edge seed and a three-edge cycle")
    a, b, c = (number(i, 208) for i in cycle)
    states = number(proof["counts"][-1], 1 << 72)

    def source(i):
        return str(number(model["plant"]["moves"][number(i, 208)][0], 17))

    fields = {
        "controller": controller,
        **decode(raw),
        "states": numeral(states),
        "excess": numeral(states - (1 << 70) - 1),
        "room": numeral((1 << 71) - states),
        "state-a": source(a),
        "state-b": source(b),
        "state-c": source(c),
        "out": str(a),
        "back": str(b),
        "fire": str(c),
        "hold": str(number(proof["hold"], 208)),
        "entry": source(seed[0]),
        "seed": path(seed),
    }
    terms = "\n".join((BASE / name).read_text() for name in ("WriteBank.antt", "WriteCosts.antt"))
    for key, value in fields.items():
        marker = f"@{key}@"
        expect(terms.count(marker) == 1, f"Missing {key} in bank equations")
        terms = terms.replace(marker, value)
    expect("@" not in terms, "Incomplete bank equations")
    return terms
