"""Narrow whole-module reader for residual Mealy monitor.sv, independent of the emitter."""

from __future__ import annotations

import re
from itertools import product

from residual_terms import BASE, at, cardinal, number, tape
from scan_terms import bit, expect, natural

CLAIMS = [
    "register-widths",
    "wired",
    "installed",
    "sampled-reset",
    "sticky-law",
    "counter",
    "registers",
    "pre-edge",
    "rtl-exact",
    "sticky-exact",
]
USE = """from std.Bool use beq, ◌||◌
from std.Nat use dec_le, ◌+◌
from residual use clear, sample, packed, packed-exact, epoch, gate, state"""


def vector(value, width):
    number(value, 1 << width)
    return tape(bit((value >> i) & 1) for i in reversed(range(width)))


def counter(fill, startup):
    def pattern(i):
        return "(" + "_ ∷ " * i + ("_" if i == fill else "[]") + ")"

    return "\n".join(
        [
            "abbrev stamp : List Word → Age",
            *[f"stamp {pattern(i)} = {vector(i, startup)}" for i in range(fill + 1)],
            "",
            "pub counter : (xs : List Word) (x : Word) →",
            "    (next-age (stamp xs) false ≡ stamp (x ∷ xs)) ×",
            "    ((a : Bool) → pins-out (stamp xs) false a ≡ gate (dec_le fill (length xs)) a)",
            *[f"counter {pattern(i)} x = (refl, λ a. refl)" for i in range(fill + 1)],
        ]
    )


def parse(raw, pins, fill, k, w, raw_delay):
    expect(
        len(raw) <= 16384
        and all(re.fullmatch(r"[a-zA-Z_$][a-zA-Z0-9_$.\[\]]*", p["net"]) for p in pins),
        "Unexpected monitor size or probe name",
    )
    header = (
        "// WireWitness. Sample the combinational outputs just before each rising edge.\n"
        f"// Target age {raw_delay}. Discard the first {fill} samples after clear.\n"
        "// Assert synchronous clear for at least one edge before use.\n"
        + "".join(f"// probe[{j}] = {p['net']}\n" for j, p in enumerate(pins))
        + "module ww_monitor (\n"
        "    input  wire clk,\n"
        "    input  wire clear,\n"
        f"    input  wire [{len(pins) - 1}:0] probe,\n"
        "    output wire valid,\n"
        "    output wire alarm,\n"
        "    output reg  sticky\n"
        ");\n"
    )
    text = raw.decode("ascii")
    expect(text.startswith(header), "Unexpected residual monitor header or pin order")
    lines = list(reversed(text[len(header) :].split("\n")))

    def take(pattern):
        m = re.fullmatch("    " + pattern, lines.pop())
        expect(m is not None, "Unsupported SystemVerilog line in residual monitor")
        return m

    def clear(prefix):
        return "(not c)" if prefix else "c"

    s = fill.bit_length()
    take(rf"reg \[{s - 1}:0\] fill;")
    if fill == 1:
        pol = take(r"always @\(posedge clk\) fill <= (!?)clear;")[1]
        step = f"({clear(pol)}, tt)"
    else:
        take(r"always @\(posedge clk\) begin")
        pol = take(r"    if \((!?)clear\) fill <= 0;")[1]
        top = take(rf"    else if \(fill < {s}'d(\d+)\) fill <= fill \+ 1'b1;")[1]
        take("end")
        step = (
            f"cond {clear(pol)} (pad startup false) "
            f"(cond (ge startup a {vector(int(top), s)}) a (inc startup a))"
        )
    valid = take(rf"assign valid = (!?)clear (&&|\|\|) \(fill >= {s}'d(\d+)\);")
    permit = f"{clear(valid[1])} {valid[2]} ge startup a {vector(int(valid[3]), s)}"
    terms = []

    def expr(token):
        arm = re.fullmatch(rf"{w + 1}'d(\d+)", token)
        if arm:
            value = int(arm[1])
            return f"({bit(value & 1)}, {vector(value >> 1, w)})"
        index = re.fullmatch(r"choice_(0|[1-9]\d?)", token)
        expect(index is not None, "Unknown choice or nonliteral leaf")
        return f"(mux-{number(int(index[1]), len(terms))} x)"

    while lines and lines[-1].startswith("    wire"):
        j = len(terms)
        expect(j < 40, "Oversized monitor decision DAG")
        m = take(rf"wire \[{w}:0\] choice_{j} = probe\[(\d+)\] \? (\S+) : (\S+);")
        tap = at("x", number(int(m[1]), len(pins)))
        terms.append(
            f"abbrev mux-{j} : Word → Bool × Data\nmux-{j} x = cond {tap} {expr(m[2])} {expr(m[3])}"
        )
    take(rf'(?:\(\* fsm_encoding = "none" \*\) )?reg \[{w - 1}:0\] code;')
    take(rf"reg \[{w}:0\] update;")
    take(r"always @\* begin")
    take(r"    case \(code\)")
    roots = [expr(take(rf"        {w}'d{j}: update = (\S+);")[1]) for j in range(k)]
    otherwise = expr(take(r"        default: update = (\S+);")[1])
    expect(otherwise == roots[0], "Expected default case to use code zero")
    take("    endcase")
    take("end")
    initial = take(rf"always @\(posedge clk\) code <= (!?)clear \? {w}'d(\d+) : update\[{w}:1\];")
    alarm = take(r"assign alarm = valid (&&|\|\|) update\[0\];")[1]
    take(r"always @\(posedge clk\) begin")
    rst = take(r"    if \((!?)clear\) sticky <= 1'b([01]);")
    setbit = take(r"    else if \((!?)alarm\) sticky <= 1'b([01]);")
    take("end")
    expect(lines == ["", "endmodule"], "Unexpected text in residual monitor")
    terms.append("abbrev pub update : Data → Word → Bool × Data")
    for value in range(1 << w):
        pat = vector(value, w).replace("tt", "_")
        terms.append(f"update {pat} x = {roots[value] if value < k else otherwise}")
    terms.extend(
        [
            "abbrev next-age : Age → Bool → Age",
            f"next-age a c = {step}",
            "abbrev next-code : Bool → Data → Data",
            f"next-code c d = cond {clear(initial[1])} {vector(int(initial[2]), w)} d",
            "abbrev pins-out : Age → Bool → Bool → Bool × Bool",
            f"pins-out a c b = let valid = {permit} in (valid, valid {alarm} b)",
            "abbrev latch : Bool → Bool → Bool → Bool",
            (
                f"latch c a b = cond {clear(rst[1])} {bit(int(rst[2]))} "
                f"(cond {'(not a)' if setbit[1] else 'a'} {bit(int(setbit[2]))} b)"
            ),
        ]
    )
    return "\n".join(terms)


def extension(rtl, monitor, sizes):
    fill, w, k, n = sizes["fill"], sizes["smaller"] + 1, sizes["count"], sizes["pins"]
    expect(k <= 1 << w and w + n <= 6, "Invalid or oversized hardware proof")
    text = (BASE / "QuoteRTL.antt").read_text()
    slots = {
        "ages": f"abbrev startup : ℕ\nstartup = {natural(fill.bit_length())}\n"
        "abbrev Age : Type 0\nAge = Tape Bool startup",
        "resources": (
            "pub register-widths : (suc smaller + startup + suc zero ≡ "
            f"{natural(monitor['state_bits'])}) ×\n    (cells + startup + suc zero ≡ "
            f"{cardinal(sizes['cells'] + fill.bit_length() + 1)})\nregister-widths = (refl, refl)"
        ),
        "logic": parse(rtl, monitor["pins"], fill, k, w, monitor["delay"]),
        "wired": "\n".join(
            f"wired {tape(v[:w], '_')} {tape(v[w:], '_')} = refl"
            for v in product(("false", "true"), repeat=w + n)
        ),
        "fill": counter(fill, fill.bit_length()),
    }
    for key, value in slots.items():
        tag = "-- @" + key
        expect(text.count(tag) == 1, "Missing hardware quotation slot")
        text = text.replace(tag, value)
    return text


SHIFT_CLAIMS = ["shift-wiring", "bank-aligned", "replacement", "replacement-sticky"]


def legacy(raw, rtl, monitor):
    """The control shell must agree byte-for-byte. Lift the unreset shift and gate network."""
    expect(len(raw) <= 16384, "Oversized shift monitor")
    text = rtl.decode("ascii")
    head = text[: text.index("\n", text.index("    assign valid =")) + 1]
    tail = text[text.index("\n", text.index("    assign alarm =")) :]
    old = raw.decode("ascii")
    expect(old.startswith(head) and old.endswith(tail), "Shift implementation has a different shell")
    lines = list(reversed(old[len(head) : -len(tail)].split("\n")))
    pins = monitor["pins"]
    refs = {f"probe[{i}]": at("x", i) for i in range(len(pins))}
    refs.update({"1'b1": "true", "1'b0": "false"})

    def term(key):
        wire = key.removeprefix("~")
        expect(wire in refs, "Unbound net in shift implementation")
        return f"(not {refs[wire]})" if wire != key else refs[wire]

    data = []
    for j, p in enumerate(pins):
        depth = p["oldest"]
        if not depth:
            continue
        name = f"past_{j}"
        expect(lines.pop() == f"    reg [{depth - 1}:0] {name};", "Wrong shift width or order")
        prefix = f"    always @(posedge clk) {name} <= "
        tail = f"{{{name}[{depth - 2}:0], " if depth > 1 else ""
        suffix = "};" if depth > 1 else ";"
        expr = lines.pop()
        expect(expr.startswith(prefix + tail) and expr.endswith(suffix), "Unsupported shift or clock")
        src = expr[len(prefix + tail) : -len(suffix)]
        expect(re.fullmatch(r"~?probe\[\d+\]", src), "Unsupported sample source")
        for i in range(depth):
            refs[f"{name}[{i}]"] = at("b", len(data))
            data.append(term(src) if i == 0 else refs[f"{name}[{i - 1}]"])
    body = []
    while len(lines) > 1:
        m = re.fullmatch(r"    wire (gate_\d+) = (\S+) & (\S+);", lines.pop())
        expect(m is not None and m[1] not in refs and len(body) < 40, "Invalid shift AIG")
        key = f"g-{len(body)}"
        body.append(f"    let {key} = {term(m[2])} && {term(m[3])} in")
        refs[m[1]] = key
    alarm = re.fullmatch(r"    assign alarm = valid && (\S+);", lines.pop())
    expect(alarm is not None, "Unsupported shift alarm")
    terms = "\n".join(
        [
            "abbrev old-next : Bank → Word → Bank",
            f"old-next b x = {tape(data)}",
            "abbrev old-output : Bank → Word → Bool",
            "old-output b x =",
            *body,
            "    " + term(alarm[1]),
        ]
    )
    text = (BASE / "QuoteShift.antt").read_text()
    expect(text.count("-- @legacy") == 1, "Missing shift proof slot")
    return text.replace("-- @legacy", terms)
