"""Recognize run lengths from Mealy decisions, then prove the arithmetic separately.

A true count predicate advances one step towards its limit, with saturation.
A false count predicate returns to the opposite end. Only a saturated machine
can announce a pulse, possibly on the same word that ends the run.
"""

from __future__ import annotations

from .obligations import Network
from .residual import _bits, _mux, _read, _select
from .spec import integer, require


def discover(m):
    """Search both directions in the existing numbering. No relabeling."""
    if m.k < 3 or not 1 <= m.width <= 4:
        return None

    def read(root, word):
        while root >= 0:
            pin, lo, hi = m.record["step"][root]
            root = hi if word >> pin & 1 else lo
        return ~root

    words = range(1 << m.width)
    table = [[read(root, w) for w in words] for root in m.record["roots"]]
    last = m.k - 1

    def seek(down):
        home, limit = (last, 0) if down else (0, last)
        count = sum(((table[home][w] >> 1) != home) << w for w in words)
        pulse = sum((table[limit][w] & 1) << w for w in words)

        def expected(q, w):
            advance = q if q == limit else q + (-1 if down else 1)
            dest = advance if (count >> w) & 1 else home
            return (dest << 1) | ((pulse >> w) & 1 if q == limit else 0)

        if all(row[w] == expected(q, w) for q, row in enumerate(table) for w in words):
            return {"down": down, "count": count, "pulse": pulse}
        return None

    return seek(False) or seek(True)


def problem(m, desc):
    """Check all physical codes, including those allocated to no residual."""
    require(
        m.k >= 3
        and 1 <= m.width <= 4
        and isinstance(desc, dict)
        and set(desc) == {"down", "count", "pulse"}
        and type(desc["down"]) is bool,
        "Malformed run-length counter",
    )
    n = 1 << m.width
    for key in ("count", "pulse"):
        integer(desc[key], key, 0, (1 << n) - 1)
    names = [*(f"code[{i}]" for i in range(m.bits)), *(f"probe[{i}]" for i in range(m.width))]
    g = Network(dict.fromkeys(names, 2))
    refs = [g.wire[x] for x in names]
    q, pw = refs[: m.bits], refs[m.bits :]
    rows = _read(g, m.record["step"], m.record["roots"], pw, m.bits + 1)
    actual = _select(g, q, rows)

    def lookup(mask):
        return _select(g, pw, [[b] for b in _bits(mask, n)])[0]

    down = desc["down"]
    last = m.k - 1
    home, limit = (last, 0) if down else (0, last)
    # Unsigned q > last. All such codes follow the decision for code zero.
    spare = 0
    for bit, bound in zip(q, _bits(last, m.bits), strict=True):
        spare = g.land(bit, spare) if bound else g.nand(g.inv(bit), g.inv(spare))
    rank = [g.land(x, g.inv(spare)) for x in q]
    sat = g.matches(rank[::-1], limit)
    expected = [g.land(sat, lookup(desc["pulse"]))]
    count, carry = lookup(desc["count"]), 1
    for j, bit in enumerate(rank):
        step = g.xor(bit, carry)
        carry = g.land(carry, g.inv(bit) if down else bit)
        expected.append(_mux(g, count, (home >> j) & 1, _mux(g, sat, step, bit)))
    ok = g.all(g.inv(g.xor(a, b)) for a, b in zip(actual, expected, strict=True))
    return g.problem("Run-length update agrees at every physical code and probe word", g.inv(ok))


def logic(m, desc):
    """Inside ww_monitor. Leave startup, validity, clear and sticky protocol intact."""
    b = m.bits
    n = 1 << m.width
    last = f"{b}'d{m.k - 1}"
    unused = m.k < 1 << b
    sat = "code == 0" if desc["down"] else f"code == {last}"
    if unused and desc["down"]:
        sat += " || spare"
    carry = not unused and not desc["down"]
    if carry:
        sat = f"ahead[{b}]"
    lines = [
        f'    (* fsm_encoding = "none" *) reg [{b - 1}:0] code;',
        "    // Bit i of each predicate is its value on probe word i.",
        f"    localparam [{n - 1}:0] COUNT = {n}'h{desc['count']:x};",
        f"    localparam [{n - 1}:0] PULSE = {n}'h{desc['pulse']:x};",
        *([f"    wire spare = code > {last};"] if unused else []),
        *([f"    wire [{b}:0] ahead = {{1'b0, code}} + 1'b1;"] if carry else []),
        f"    wire sat = {sat};",
        "    wire [0:0] update = sat && PULSE[probe];",
        "    always @(posedge clk)",
    ]
    if desc["down"]:
        return lines + [
            f"        if (clear) code <= {b}'d{m.initial};",
            f"        else if (!COUNT[probe]) code <= {last};",
            "        else if (sat) code <= 0;",
            "        else code <= code - 1'b1;",
        ]
    lines += [
        f"        if (clear) code <= {b}'d{m.initial};",
        "        else if (!COUNT[probe]) code <= 0;",
    ]
    if unused:
        return lines + [
            f"        else if (code < {last}) code <= code + 1'b1;",
            f"        else if (spare) code <= {b}'d1;",
        ]
    return lines + [f"        else if (!sat) code <= ahead[{b - 1}:0];"]


def notice(memory):
    """Keep JSON on stdout and explain a missed optimization on stderr."""
    import sys

    if memory is None:
        print("No direct sliding detector is available for --counter.", file=sys.stderr)
    elif "counter" not in memory.record:
        print("No supported run-length counter matched. Keeping the Mealy table.", file=sys.stderr)
