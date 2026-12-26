"""Native replay of a sparse price potential for distinct delayed taps.

Each table edge is an input row to a single NAND graph. It checks the
exact gain, retirement of ages, and the price inequality. A missing
child has potential C, as does any successful child. A final state
below target can be given potential zero. Inductively a purchase that
reaches the target must therefore spend at least C.
"""

from __future__ import annotations

from .common import Limit
from .matrix import MAX_ROWS, MAX_WORK, Matrix
from .obligations import Network
from .spec import require


def _add(net, x, y):
    """Unsigned ripple sum with the carry retained. Inputs are LSB first."""
    out = []
    carry = 0
    for j in range(max(len(x), len(y))):
        a = x[j] if j < len(x) else 0
        b = y[j] if j < len(y) else 0
        if not a or not b:
            bit = a or b
            out.append(net.xor(bit, carry))
            carry = net.land(bit, carry)
        else:
            pair = net.xor(a, b)
            out.append(net.xor(pair, carry))
            carry = net.nand(net.nand(a, b), net.nand(pair, carry))
    return [*out, carry]


def _population(net, bits):
    layer = [[b] for b in bits]
    while len(layer) > 1:
        paired = [_add(net, a, b) for a, b in zip(layer[::2], layer[1::2])]
        if len(layer) % 2:
            paired.append(layer[-1])
        layer = paired
    return layer[0] if layer else []


def _at_most(net, x, y):
    # A - B - 1 has a borrow exactly when A <= B.
    borrow = 1
    for j in range(max(len(x), len(y))):
        a = x[j] if j < len(x) else 0
        b = y[j] if j < len(y) else 0
        borrow = net.nand(net.nand(net.inv(a), b), net.nand(net.inv(net.xor(a, b)), borrow))
    return borrow


def _equal(net, x, y):
    return net.all(net.inv(net.xor(a, b)) for a, b in zip(x, y, strict=True))


def _circuit(width, ages, price, need, claim):
    """The numbers of past ages, active columns and price bits are independent."""
    fields = {
        "count": ages,
        "seen": width,
        "buy": width,
        "private": ages,
        "keep": width,
        "next": width,
        "total": ages,
        "label": price,
        "fee": price,
        "bound": price,
    }
    net = Network({f"{k}.{j}": 2 for k, n in fields.items() for j in range(n)})
    x = {k: [net.wire[f"{k}.{j}"] for j in range(n)] for k, n in fields.items()}
    gain, live = [], []
    for old, buy, keep in zip(x["seen"], x["buy"], x["keep"], strict=True):
        gain.append(net.land(buy, net.inv(old)))
        live.append(net.land(net.nand(net.inv(old), net.inv(buy)), keep))
    total = _add(net, _add(net, x["count"], x["private"]), _population(net, gain))
    exact = _equal(net, total, x["total"] + [0] * (len(total) - ages))
    enough = _at_most(net, [(need >> j) & 1 for j in range(ages)], x["total"])
    sink = net.matches(x["bound"][::-1], claim)
    paid = _at_most(net, x["bound"], _add(net, x["label"], x["fee"]))
    valid = net.all([exact, _equal(net, live, x["next"]), net.nand(enough, net.inv(sink)), paid])
    return tuple(fields.values()), net, net.inv(valid)


def _project(mask, bits):
    return sum(int(bool(mask & bit)) << j for j, bit in enumerate(bits))


def verify(window, table, claim, budget):
    """Gather child labels by key, without searching or assuming minimality."""
    layers = window.layers(table, claim)
    width = max((s.before | s.after).bit_count() for s in window.stages)
    sizes, net, root = _circuit(
        width,
        window.full.bit_count().bit_length(),
        max(claim, max(window.costs)).bit_length(),
        window.need,
        claim,
    )
    size = len(net.inputs) + len(net.gates)
    count = sum(len(layer) for layer in layers) * 2
    cap = min(MAX_ROWS, MAX_WORK // size)
    if not cap or count > cap * 4:
        raise Limit("Coverage proof exceeds the native work limit. Narrow the menu.")
    rows = []
    for i, stage in enumerate(window.stages):
        budget.remaining()
        # An age that occurs solely in this group needs no live bit.
        # All others in the group are in at least one adjacent frontier.
        active = stage.before | stage.after
        bits = [1 << j for j in range(active.bit_length()) if active >> j & 1]
        private = (stage.ages & ~active).bit_count()
        mask = _project(stage.ages, bits)
        keep = _project(stage.after, bits)
        for (prior, seen), value in layers[i].items():
            before = _project(seen, bits)
            for take in (False, True):
                added = stage.ages if take else 0
                full = added | seen
                total = prior - seen.bit_count() + full.bit_count()
                child = full & stage.after
                if total >= window.need:
                    bound = claim
                elif i + 1 == len(layers):
                    bound = 0
                else:
                    bound = layers[i + 1].get((total, child), claim)
                fields = (
                    prior,
                    before,
                    mask if take else 0,
                    private if take else 0,
                    keep,
                    _project(child, bits),
                    total,
                    value,
                    stage.price if take else 0,
                    bound,
                )
                row = bytearray((0, 1))
                for val, n in zip(fields, sizes, strict=True):
                    require(val.bit_length() <= n, "Oversized coverage field")
                    row.extend((val >> j) & 1 for j in range(n))
                rows.append(bytes(row))
    return [
        Matrix(
            f"At least {claim} for {window.need} distinct ages {window.lo}..{window.deadline}",
            tuple(net.inputs),
            tuple(net.gates),
            root,
            tuple(rows[j : j + cap]),
        )
        for j in range(0, len(rows), cap)
    ]
