"""Read one of the emitted counter templates into Boolean AnTT expressions.

The reader has no dependency on arithmetic discovery or the HDL emitter.
Only bounded literals and fixed identifiers enter proof terms. All additions,
boundary decisions, guards, priorities and carry bits reduce in AnTT.
"""

from __future__ import annotations

import json
import re

from stream_terms import boolean, expect


def bits(n, width):
    return [boolean(n >> j & 1) for j in range(width)]


def vector(values):
    return "(" + ", ".join(values) + ")"


class Wires:
    """Consume generated lines in order. Reject unfamiliar syntax or extra logic."""

    def __init__(self, lines, pins):
        self.lines = iter(lines)
        self.pins = pins
        size = 1 << pins
        top = (1 << size) - 1
        self.signals = {"1'b0": (0, "false"), "1'b1": (top, "true")}
        for j in range(pins):
            mask = sum(1 << w for w in range(size) if w >> j & 1)
            self.signals[f"probe[{j}]"] = mask, f"(probe-{j} w)"
            self.signals[f"!probe[{j}]"] = mask ^ top, f"(not (probe-{j} w))"
        self.params = {}
        self.used = set()
        line = self.pop()
        while line.startswith("    localparam "):
            match = re.fullmatch(
                rf"    localparam \[{size - 1}:0\] words_([a-f0-9]{{1,4}}) = {size}'h\1;", line
            )
            expect(match, "Unexpected command mask")
            mask = int(match[1], 16)
            expect(f"{mask:x}" == match[1] and 0 < mask <= top, "Invalid command literal")
            label = f"words_{mask:x}[probe]"
            expect(all(value != mask for value, _ in self.signals.values()), "Redundant command mask")
            self.signals[label] = mask, f"(address w {' '.join(bits(mask, size))})"
            self.params[label] = mask
            line = self.pop()
        self.register = line

    def pop(self):
        line = next(self.lines, None)
        expect(line is not None, "Truncated arithmetic monitor")
        return line

    def take(self, text):
        expect(self.pop() == text, "Unexpected arithmetic wiring or reset")

    def wire(self, name):
        line = self.pop()
        intro = f"    wire {name} = "
        expect(line.startswith(intro) and line.endswith(";"), "Unexpected arithmetic wire")
        return line[len(intro) : -1]

    def signal(self, token):
        expect(token in self.signals, "Expected one literal, probe or command mask")
        if token in self.params:
            self.used.add(token)
        return self.signals[token]

    def home(self, expr, pulse):
        start = "1'b0" if pulse else "clear"
        parts = expr.split(" || ")
        expect(len(parts) <= 2 and parts[0] == start, "Wrong clear path")
        if len(parts) == 1:
            return 0, "false"
        value = self.signal(parts[1])
        expect(value[0], "Invalid wipe command")
        return value

    def finish(self, clock):
        self.take(clock)
        self.take("        if (clear) sticky <= 0;")
        self.take("        else if (decision) sticky <= 1;")
        self.take("endmodule")
        expect(next(self.lines, None) is None, "Extra logic after the monitor")
        expect(set(self.params) == self.used, "Unused command mask")


def strip(expr, suffix):
    expect(expr.endswith(suffix), "Unexpected arithmetic guard")
    return expr[: -len(suffix)]


def compare(q, literal, width, *, reverse=False):
    """Unsigned less-than by adding one higher comparison bit at a time."""
    result = "false"
    for j, bit in enumerate(bits(literal, width)):
        a, b = f"{q}.{j}", bit
        result = f"(high-less {b if reverse else a} {a if reverse else b} {result})"
    return result


def interval(test, n, m):
    if n == 1 + (1 << (m - 1)) and test == "top && !low_bits":
        return n - 1, n - 1, "(top && not low)"
    same = re.fullmatch(rf"ww_memory == {m}'d([0-9]{{1,2}})", test)
    if same:
        x = int(same[1])
        expect(x < n and same[1] == str(x), "Out-of-bounds decision")
        expect(x != n - 1 or x != 1 << (m - 1), "Expected split upper endpoint")
        literals = [f"q.{j}" if bit == "true" else f"not q.{j}" for j, bit in enumerate(bits(x, m))]
        return x, x, "(" + " && ".join(literals) + ")"
    pair = re.fullmatch(rf"ww_memory >= {m}'d([0-9]{{1,2}}) && ww_memory <= {m}'d([0-9]{{1,2}})", test)
    expect(pair, "Unexpected alarm interval")
    lo, hi = map(int, pair.groups())
    expect(lo < hi < n and (str(lo), str(hi)) == pair.groups(), "Bad alarm bounds")
    return lo, hi, f"(not {compare('q', lo, m)} && not {compare('q', hi, m, reverse=True)})"


def alarm(wires, n, m):
    expr = wires.wire("decision")
    bands = []
    terms = []
    if expr != "1'b0":
        expect(expr.startswith("(") and expr.endswith(")"), "Missing decision parentheses")
        for chunk in expr[1:-1].split(") || ("):
            signal, _, test = chunk.partition(" && ")
            mask, command = wires.signal(signal)
            lo, hi, condition = interval(test, n, m)
            expect(mask and len(bands) < 3 and (not bands or bands[-1][1] < lo), "Invalid event bands")
            bands.append([lo, hi, mask])
            terms.append(f"({command} && {condition})")
    return bands, " || ".join(terms) or "false"


def read_arithmetic(model, lines, pins, pulse):
    """Parse the fixed wiring and independently recover the descriptor."""
    table = model["machine"]["table"]
    n = len(table)
    expect(
        1 <= pins <= 4 and n >= 3,
        "Arithmetic quotation requires 1 to 4 pins and at least three states",
    )
    expect(
        all([r[0] for r in row] == list(range(1 << pins)) for row in table),
        "Incomplete arithmetic table",
    )
    wires = Wires(lines, pins)
    m = (n - 1).bit_length()
    last = n - 1
    split = last == 1 << (m - 1)
    expect(
        wires.register != f"    reg [{m - 1}:0] ww_memory, next_state;",
        "Unexpected recurrence metadata on a table implementation",
    )
    expect(wires.register == f"    reg [{m - 1}:0] ww_memory;", "Expected arithmetic register width")
    clock = "    always @(posedge clk or posedge clear)" if pulse else "    always @(posedge clk)"
    if split:
        wires.take(f"    wire top = ww_memory[{m - 1}];")
        wires.take(f"    wire low_bits = |ww_memory[{m - 2}:0];")
        home = strip(wires.wire("restart"), " || (top == low_bits)")
        up = wires.signal(strip(wires.wire("up"), " && low_bits"))
        down = wires.signal(wires.wire("down"))
        wires.take("    wire advance = restart || (up ^ down);")
        wrap = carry = False
    else:
        u = wires.wire("up")
        wrap = " && " not in u
        if wrap:
            expect(n == 1 << m, "A modular register requires a power-of-two state count")
        else:
            u = strip(u, f" && ww_memory < {m}'d{last}")
        up = wires.signal(u)
        item = wires.pop()
        carry = item == f"    wire [{m}:0] step = {{1'b0, ww_memory}} + {{{m}'d0, up}};"
        if carry:
            expect(wrap and up[0], "Invalid carry extraction")
            down = (0, "false")
        else:
            expect(item.startswith("    wire down = "), "Missing direction")
            d = strip(item[len("    wire down = ") :], ";")
            down = wires.signal(d if wrap else strip(d, " && ww_memory != 0"))
    if carry:
        wires.take(f"    wire decision = step[{m}];")
        bands, decision = [[last, last, up[0]]], f"sum-{m - 1}.1"
    else:
        wires.take(f"    wire [{m - 1}:0] step = ww_memory + (down ? -{m}'d1 : {m}'d1);")
        bands, decision = alarm(wires, n, m)
        expect(not (wrap and not down[0] and bands == [[last, last, up[0]]]), "Expected carry logic")
    wires.take("    assign valid = !clear;")
    wires.take("    assign alarm = valid && decision;")
    if split:
        wires.take("    // Zero and unused codes restart the upper bits. Only zero may launch a step.")
        wires.take(
            clock + (" if (clear) ww_memory <= 0; else" if pulse else "") + " if (advance) begin"
        )
        wires.take(f"        if (restart) ww_memory[{m - 1}:1] <= 0;")
        wires.take(f"        else ww_memory[{m - 1}:1] <= step[{m - 1}:1];")
        wires.take(f"        if ({home}) ww_memory[0] <= 0;")
        line = strip(wires.pop(), ");")
        prefix = (
            "        else ww_memory[0] <= !ww_memory[0] && !(top && low_bits) && (top || low_bits || "
        )
        expect(
            line.startswith(prefix) and wires.signal(line[len(prefix) :]) == up, "Wrong low-bit launch"
        )
        wires.take("    end")
    else:
        wires.take(clock)
        if pulse:
            wires.take("        if (clear) ww_memory <= 0;")
        prefix = "        else if (" if pulse else "        if ("
        action = strip(wires.pop(), ") ww_memory <= 0;")
        expect(action.startswith(prefix), "Invalid clear priority")
        home = action[len(prefix) :]
        if n < 1 << m:
            home = strip(home, f" || ww_memory > {m}'d{last}")
        wires.take(
            f"        else ww_memory <= step[{m - 1}:0];"
            if carry
            else "        else if (up != down) ww_memory <= step;"
        )
    wipe = wires.home(home, pulse)
    wires.finish(clock)
    masks = [up[0], down[0], wipe[0], *[segment[2] for segment in bands]]
    declared = list(wires.params.values())
    expect(declared == list(dict.fromkeys(k for k in masks if k in declared)), "Wrong mask order")
    parsed = {"wrap": wrap, "up": up[0], "down": down[0], "wipe": wipe[0], "bands": bands}
    expect(
        json.dumps(parsed, sort_keys=True) == json.dumps(model["recurrence"], sort_keys=True),
        "Arithmetic monitor disagrees with recurrence metadata",
    )
    return up[1], down[1], wipe[1], decision, wrap, carry, bool(wires.params)


def register_logic(add, m, n, pulse, parsed):
    """Unroll a single full-adder chain. No next register values are proposed here."""
    up, down, wipe, decision, wrap, carry, _ = parsed
    split = n - 1 == 1 << (m - 1)
    home = "false" if pulse else "clear"
    home += " || " + wipe
    if n < (1 << m) and not split:
        home += " || " + compare("q", n - 1, m, reverse=True)
    if split:
        add(f"    let top = q.{m - 1} in")
        add("    let low = " + " || ".join(f"q.{j}" for j in range(m - 1)) + " in")
        add(f"    let home = {home} in")
        add("    let restart = home || not (xor-bit top low) in")
        add(f"    let up = {up} && low in")
        add(f"    let down = {down} in")
        add("    let advance = restart || xor-bit up down in")
    else:
        if not wrap:
            up += " && " + compare("q", n - 1, m)
            down += " && (" + " || ".join(f"q.{j}" for j in range(m)) + ")"
        add(f"    let home = {home} in")
        add(f"    let up = {up} in")
        if not carry:
            add(f"    let down = {down} in")
    # Unit step uses 00...01 or 11...11. A carry monitor adds 00...0u.
    add("    let sum-0 = full-adder q.0 " + ("up" if carry else "true") + " false in")
    for j in range(1, m):
        add(f"    let sum-{j} = full-adder q.{j} {'false' if carry else 'down'} sum-{j - 1}.1 in")
    step = [f"sum-{j}.0" for j in range(m)]
    if split:
        add(f"    let launch = not home && not q.0 && not (top && low) && (top || low || {up}) in")
        update = vector(["launch", *[f"cond restart false {s}" for s in step[1:]]])
        following = f"cond advance {update} q"
    else:
        increment = vector(step)
        if not carry:
            increment = f"(cond (xor-bit up down) {increment} q)"
        following = f"cond home (encode m0) {increment}"
    if pulse:
        following = f"cond clear (encode m0) ({following})"
    add(f"    ({decision}, {following})")


def quote(terms, model, wires, pins, pulse):
    """Include unused rank codes when comparing decisions, updates and clear."""
    table = model["machine"]["table"]
    n = len(table)
    m = (n - 1).bit_length()
    parsed = read_arithmetic(model, wires, pins, pulse)
    add = terms.add
    expect(terms.letters == list(range(1 << pins)), "Missing reading")
    for j in range(pins):
        add(f"\nabbrev probe-{j} : Reading → Bool")
        for w in terms.letters:
            add(f"probe-{j} r{w} = {bits(w, pins)[j]}")
    if parsed[-1]:
        labels = [f"d{w}" for w in terms.letters]
        add("\nabbrev address : Reading → " + "Bool → " * len(labels) + "Bool")
        for w in terms.letters:
            add(f"address r{w} {' '.join(labels)} = d{w}")
    add("\nabbrev pub Rank : Type 0")
    add("Rank = " + " × ".join(["Bool"] * m))
    add("\nabbrev pub encode : Code → Rank")
    for i in range(n):
        add(f"encode m{i} = {vector(bits(i, m))}")
    add("\nabbrev pub register : Rank → Reading → Bool → Bool × Rank")
    add("register q w clear =")
    register_logic(add, m, n, pulse, parsed)
    add("\nabbrev expected : " + "Bool → " * m + "Reading → Bool × Rank")
    for q in range(1 << m):
        answer = f"(report m{q} w, encode (advance-code m{q} w))" if q < n else "(false, encode m0)"
        add(f"expected {' '.join(bits(q, m))} w = {answer}")
    fields = " ".join(f"q.{j}" for j in range(m))
    labels = [f"b{j}" for j in range(m)]
    add(f"""
abbrev pub reference-row : Rank → Reading → Bool × Rank
reference-row q w = expected {fields} w

abbrev reference : Rank → Reading → Bool → Bool × Rank
reference q w clear =
    let t = reference-row q w in
    (t.0, cond clear (encode m0) t.1)

pub all-codes : (q : Rank) (w : Reading) (clear : Bool) →
    register q w clear ≡ reference q w clear
all-codes q w clear = check {fields} w clear
  where
    check : ({" ".join(labels)} : Bool) (w : Reading) (clear : Bool) →
        register {vector(labels)} w clear ≡ reference {vector(labels)} w clear""")
    for q in range(1 << m):
        for w in terms.letters:
            for c in (0, 1):
                add(f"    check {' '.join(bits(q, m))} r{w} {boolean(c)} = refl")
    add("""
pub all-edges : (h : Rank × Bool) (clear : Bool) (w : Reading) →
    arithmetic-edge (encode m0) register h clear w ≡ table-edge (encode m0) register reference-row h clear w
all-edges = edge-equivalence (encode m0) register reference-row all-codes

abbrev pub encoded-machine : Mealy Rank Reading
encoded-machine = register-machine (encode m0) register

pub case-agreement : (m : Code) (w : Reading) →
    reaction encoded-machine (encode m) w ≡ (report m w, encode (advance-code m w))""")
    for q in range(n):
        add(f"case-agreement m{q} w = all-codes (encode m{q}) w false")
    terms.claims.extend(["all-codes", "all-edges"])
