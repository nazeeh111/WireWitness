"""Recover a guarded unit-step update from a complete causal observer.

Only state numbers, observation words and event bits enter discovery.
The returned order maps rank to the original state. Relabel both table
and support before applying causal.induction. Replay needs the relabeled
machine and a descriptor, with no graph search or ordering heuristic.
"""

from __future__ import annotations

from itertools import groupby

from .obligations import Network
from .reach import Transition
from .spec import integer, require


def complete(table, pins):
    if (
        type(pins) is not int
        or not 1 <= pins <= 4
        or not isinstance(table, list)
        or not 3 <= len(table) <= 128
    ):
        return False
    for row in table:
        if not isinstance(row, list) or len(row) != 1 << pins:
            return False
        for j, rule in enumerate(row):
            if not isinstance(rule, list) or len(rule) != 3 or any(type(k) is not int for k in rule):
                return False
            word, alarm, dest = rule
            if word != j or alarm not in (0, 1) or not 0 <= dest < len(table):
                return False
    return True


def discover(table, pins):
    """Try one path from reset, or a power-of-two cycle. Reject every unmatched rule."""
    if not complete(table, pins):
        return None
    last = len(table) - 1
    words = range(1 << pins)
    wipe = {w for w in words if all(row[w][2] == 0 for row in table)}
    links = [set() for _ in table]
    for i, row in enumerate(table):
        for w, _, j in row:
            if j != i and w not in wipe:
                links[i].add(j)
                links[j].add(i)
    wrap = len(links[0]) == 2
    if wrap and len(table) & last:
        return None
    order = [0]
    while len(order) < len(table):
        options = links[order[-1]].difference(order)
        if len(order) == 1 and wrap:
            # Prefer the direction of the first non-holding command.
            # State numbering must not reverse a unidirectional ring.
            first = next((d for _, _, d in table[0] if d), None)
            if first is None:
                return None
            options = {first}
        if len(options) != 1:
            return None
        order.extend(options)
    rank = {v: k for k, v in enumerate(order)}
    rows = [table[i] for i in order]
    up = {w for w in words if rank[rows[0][w][2]] == 1}
    if wrap:
        down = {w for w in words if rank[rows[0][w][2]] == last}
    else:
        down = {w for w in words if rank[rows[last][w][2]] == last - 1}
    if not wrap and not (up - down):
        # No word could leave the first two ranks, so a reset run
        # would never visit the complete path.
        return None
    alarms = []
    for q, row in enumerate(rows):
        for w, _, target in row:
            a = int(w in up and (wrap or q < last))
            b = int(w in down and (wrap or q > 0))
            d = 0 if w in wipe else (q + a - b) % len(rows)
            if d != rank[target]:
                return None
        alarms.append(sum(y << w for w, y, _ in row))
    bands = []
    for value, indices in groupby(range(len(table)), key=alarms.__getitem__):
        segment = list(indices)
        if value:
            bands.append([segment[0], segment[-1], value])
    if len(bands) > 3:
        return None

    def mask(values):
        return sum(1 << v for v in values)

    return order, {
        "wrap": wrap,
        "up": mask(up),
        "down": mask(down),
        "wipe": mask(wipe),
        "bands": bands,
    }


def ordered(machine, order):
    """Reindex the simulation relation and all destinations. Reset retains index zero."""
    size = len(machine["table"])
    require(sorted(order) == list(range(size)) and order[0] == 0, "Invalid rank assignment")
    rank = {v: k for k, v in enumerate(order)}
    return {
        "support": [machine["support"][i] for i in order],
        "table": [[[w, b, rank[d]] for w, b, d in machine["table"][i]] for i in order],
    }


def validate(table, pins, desc):
    """Check shape only. The proposed arithmetic still needs a native proof."""
    require(complete(table, pins), "Arithmetic lowering needs complete probe words")
    require(
        isinstance(desc, dict) and set(desc) == {"wrap", "up", "down", "wipe", "bands"},
        "Malformed recurrence",
    )
    last = len(table) - 1
    require(
        type(desc["wrap"]) is bool and (not desc["wrap"] or not (last & len(table))),
        "A modular update requires a power-of-two state count",
    )
    limit = (1 << (1 << pins)) - 1
    for field in ("up", "down", "wipe"):
        integer(desc[field], field, 0, limit)
    bands = desc["bands"]
    require(isinstance(bands, list) and len(bands) <= 3, "Too many event ranges")
    previous = -1
    for segment in bands:
        require(isinstance(segment, list) and len(segment) == 3, "Malformed event range")
        lo, hi, mask = segment
        integer(lo, "first rank", previous + 1, last)
        previous = integer(hi, "last rank", lo, last)
        integer(mask, "event words", 1, limit)


def overflow(last, desc):
    """Reuse the carry output when a wrapping increment is exactly the event."""
    return desc["wrap"] and not desc["down"] and desc["bands"] == [[last, last, desc["up"]]]


def body(table, pins, desc, *, async_clear=False):
    """Portable declarations and clocked logic inside the existing ww_monitor interface."""
    validate(table, pins, desc)
    last = len(table) - 1
    m = last.bit_length()
    topbit = m - 1
    special = last == 1 << topbit
    use_carry = overflow(last, desc)
    constants = {}

    def signal(mask):
        size = 1 << pins
        all_words = (1 << size) - 1
        if mask in (0, all_words):
            return "1'b1" if mask else "1'b0"
        for i in range(pins):
            col = sum(1 << x for x in range(size) if x >> i & 1)
            if mask in (col, col ^ all_words):
                return f"probe[{i}]" if mask == col else f"!probe[{i}]"
        name = f"words_{mask:x}"
        constants[name] = f"    localparam [{size - 1}:0] {name} = {size}'h{mask:x};"
        return f"{name}[probe]"

    def interval(lo, hi):
        if special and lo == hi == last:
            return "top && !low_bits"
        if lo == hi:
            return f"ww_memory == {m}'d{lo}"
        return f"ww_memory >= {m}'d{lo} && ww_memory <= {m}'d{hi}"

    up = signal(desc["up"])
    down = signal(desc["down"])
    home = "1'b0" if async_clear else "clear"
    if desc["wipe"]:
        home += f" || {signal(desc['wipe'])}"
    terms = [f"({signal(mask)} && {interval(lo, hi)})" for lo, hi, mask in desc["bands"]]
    decision = " || ".join(terms) or "1'b0"
    lines = [*constants.values(), f"    reg [{topbit}:0] ww_memory;"]
    if special:
        # Let H be the high bit and L the disjunction of low bits.
        # HL = 00 is zero, 01 is every interior rank, 10 the upper limit,
        # and 11 unused. At zero both directions may be requested but
        # only an upward step can be taken. Unused ranks return to zero.
        lines += [
            f"    wire top = ww_memory[{topbit}];",
            f"    wire low_bits = |ww_memory[{topbit - 1}:0];",
            f"    wire restart = {home} || (top == low_bits);",
            f"    wire up = {up} && low_bits;",
            f"    wire down = {down};",
            "    wire advance = restart || (up ^ down);",
        ]
    else:
        if not desc["wrap"]:
            up += f" && ww_memory < {m}'d{last}"
            down += " && ww_memory != 0"
            if len(table) != 1 << m:
                home += f" || ww_memory > {m}'d{last}"
        lines.append(f"    wire up = {up};")
        if not use_carry:
            lines.append(f"    wire down = {down};")
    if use_carry:
        lines.append(f"    wire [{m}:0] step = {{1'b0, ww_memory}} + {{{m}'d0, up}};")
        decision = f"step[{m}]"
    else:
        lines.append(f"    wire [{topbit}:0] step = ww_memory + (down ? -{m}'d1 : {m}'d1);")
    lines += [
        f"    wire decision = {decision};",
        "    assign valid = !clear;",
        "    assign alarm = valid && decision;",
    ]
    clock = (
        "    always @(posedge clk or posedge clear)" if async_clear else "    always @(posedge clk)"
    )
    if special:
        lines += [
            "    // Zero and unused codes restart the upper bits. Only zero may launch a step.",
            clock
            + (" if (clear) ww_memory <= 0; else" if async_clear else "")
            + " if (advance) begin",
            f"        if (restart) ww_memory[{topbit}:1] <= 0;",
            f"        else ww_memory[{topbit}:1] <= step[{topbit}:1];",
            f"        if ({home}) ww_memory[0] <= 0;",
            f"        else ww_memory[0] <= !ww_memory[0] && !(top && low_bits) && (top || low_bits || {up});",
            "    end",
        ]
    else:
        lines += [
            clock,
            *(["        if (clear) ww_memory <= 0;"] if async_clear else []),
            f"        {'else ' if async_clear else ''}if ({home}) ww_memory <= 0;",
            f"        else ww_memory <= step[{topbit}:0];"
            if use_carry
            else "        else if (up != down) ww_memory <= step;",
        ]
    lines += [
        clock,
        "        if (clear) sticky <= 0;",
        "        else if (decision) sticky <= 1;",
    ]
    return lines


def problem(table, pins, desc):
    """A universal one-edge miter, including unused memory codes, clear and sticky.

    Build the proposal as gated arithmetic. Independently expand the reference
    by rows with default next memory and decision equal to zero.
    """
    validate(table, pins, desc)
    last = len(table) - 1
    m = last.bit_length()
    names = [
        "clear",
        "sticky",
        *(f"probe[{i}]" for i in range(pins)),
        *(f"rank[{i}]" for i in range(m)),
    ]
    g = Network(dict.fromkeys(names, 2))
    clear, sticky, *bits = (g.wire[key] for key in names)
    probes, q = bits[:pins], bits[pins:]
    inv, land, xor = g.inv, g.land, g.xor

    def any_of(refs):
        return inv(g.all(inv(x) for x in refs))

    def mux(test, hit, miss):
        return g.nand(g.nand(test, hit), g.nand(inv(test), miss))

    words = [Transition.matches(g, probes, i) for i in range(1 << pins)]
    codes = [Transition.matches(g, q, i) for i in range(1 << m)]

    def lookup(mask):
        return any_of(x for j, x in enumerate(words) if mask >> j & 1)

    up, down = lookup(desc["up"]), lookup(desc["down"])
    home = any_of((clear, lookup(desc["wipe"])))
    special = last == 1 << (m - 1)
    if not desc["wrap"] and not special:
        up = land(up, any_of(codes[:last]))
        down = land(down, inv(codes[0]))
        home = any_of((home, *codes[last + 1 :]))
    if overflow(last, desc):
        following = []
        carry = up
        for bit in q:
            following.append(land(inv(home), xor(bit, carry)))
            carry = land(bit, carry)
        decision = carry
    else:
        # Add 1 or the m-bit representation of -1. Bit 0 always toggles on a step.
        step, carry = [inv(q[0])], q[0]
        for bit in q[1:]:
            flip = xor(bit, down)
            step.append(xor(flip, carry))
            carry = g.nand(g.nand(bit, down), g.nand(flip, carry))
        if special:
            top, low_bits = q[-1], any_of(q[:-1])
            restart = any_of((home, inv(xor(top, low_bits))))
            advance = any_of((restart, xor(land(up, low_bits), down)))
            low = g.all([inv(home), inv(q[0]), g.nand(top, low_bits), any_of((top, low_bits, up))])
            following = [mux(advance, low, q[0])]
            following.extend(mux(advance, land(inv(restart), step[j]), q[j]) for j in range(1, m))
        else:
            advance = xor(up, down)
            following = [land(inv(home), mux(advance, step[j], q[j])) for j in range(m)]
        decision = any_of(land(lookup(mask), any_of(codes[a : b + 1])) for a, b, mask in desc["bands"])
    valid = inv(clear)
    alarm = land(valid, decision)
    latched = land(valid, any_of((sticky, decision)))

    groups = [[] for _ in range(m + 1)]
    for i, row in enumerate(table):
        for w, y, dest in row:
            match = land(codes[i], words[w])
            if y:
                groups[-1].append(match)
            for j in range(m):
                if dest >> j & 1:
                    groups[j].append(match)
    event = any_of(groups[-1])
    mismatch = [
        xor(decision, event),
        xor(alarm, land(valid, event)),
        xor(latched, land(valid, any_of((sticky, event)))),
    ]
    mismatch.extend(xor(bit, land(valid, any_of(groups[j]))) for j, bit in enumerate(following))
    return g.problem("Arithmetic recurrence agrees with every state and probe code", any_of(mismatch))
