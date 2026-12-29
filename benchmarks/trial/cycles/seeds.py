"""Experimental all-edge reserve checks. Builds normal native NAND questions."""

from wirewitness.spec import require
from wirewitness.trial_claims import _add, _inputs, _Network, _truth, less


def distinct_bound(c, d, reads, clocks):
    W, h, cap = (d[k] for k in ("reserve", "level", "cap"))
    lows = sorted(w for w, high in c.table.items() if not high)
    index = {w: i for i, w in enumerate(lows)}
    count = len(lows)
    length = len(c.table)
    positives = length - count
    vertices = sorted({s // 2 for s in c.nodes})
    require(
        c.family == "boolean" and 1 <= count <= length <= 128 and len(c.moves) <= 1024,
        "Unsupported graph",
    )
    require(set(h) == set(W) == set(vertices), "Invalid states")
    require(all(type(x) is int and 0 <= x <= 128 for x in [cap, *h.values()]), "Invalid credits")
    require(
        all(type(x) is int and 0 <= x < 1 << count for x in W.values()), "Invalid prepaid word set"
    )
    require(positives < reads <= length < clocks <= length + count, "Invalid bounds")
    masks = sorted(set(W.values()))
    values = {"cap": cap, **{f"h:{s}": h[s] for s in vertices}}
    seeds = {f"{name}:{i}": v >> i & 1 for name, v in values.items() for i in range(8)}
    seeds.update({f"u:{m}:{j}": m >> j & 1 for m in masks if m for j in range(count)})
    for w in sorted(c.table):
        seeds.update(_inputs(c, f"r{w}:", {w}))
    n = _Network(seeds)

    def bits(x, width=8):
        return [x >> j & 1 for j in range(width)]

    def read(key):
        return [n.wire[f"{key}:{j}"] for j in range(8)]

    fees = read("cap")
    ok = [n.inv(n.all(n.inv(z) for z in fees))]
    credit = {s: read(f"h:{s}") for s in vertices}
    sets = {m: tuple(n.wire[f"u:{m}:{j}"] for j in range(count)) if m else (0,) * count for m in masks}
    for w in sorted(c.table):
        row = _truth(c, n, f"r{w}:")
        ok.extend(row[v] if high ^ (v == w) else n.inv(row[v]) for v, high in c.table.items())

    def count_bits(xs):
        xs = [x for x in xs if x != 0]
        if not xs:
            return bits(0)
        layer = [[x] for x in xs]
        while len(layer) > 1:
            nxt = []
            for a, b in zip(layer[::2], layer[1::2]):
                carry = 0
                out = []
                for i, x in enumerate(a):
                    y = b[i] if i < len(b) else 0
                    if y == 0:
                        out.append(n.xor(x, carry))
                        carry = n.land(x, carry)
                    elif carry == 0:
                        out.append(n.xor(x, y))
                        carry = n.land(x, y)
                    else:
                        xy = n.xor(x, y)
                        out.append(n.xor(xy, carry))
                        carry = n.nand(n.nand(x, y), n.nand(xy, carry))
                nxt.append(out + [carry])
            if len(layer) % 2:
                nxt.append(layer[-1])
            layer = nxt
        return layer[0] + [0] * (8 - len(layer[0]))

    for s in vertices:
        ok.append(n.inv(less(n, fees, credit[s])))
    start = c.start // 2
    ok.append(n.inv(less(n, credit[start], count_bits(sets[W[start]]))))
    stored = {}
    for s, w, hit, t, _ in c.moves:
        a, b = W[s], W[t]
        if (a, b) not in stored:
            stored[a, b] = count_bits(
                n.land(v, n.inv(u)) if v and u != v else 0
                for u, v in zip(sets[a], sets[b], strict=True)
            )
        paid = _add(n, credit[s], stored[a, b], checks=ok)
        if not hit:
            j = index[w]
            new = n.land(n.inv(sets[a][j]), n.inv(sets[b][j]))
            paid = _add(n, paid, [new] + [0] * 7, checks=ok)
        ok.append(n.inv(less(n, credit[t], paid)))
    # The same local ledger applies to every quiet prefix (read prices) and to
    # every segment (reset prices). The terms for positives cancel on both sides.
    for groups in (reads - positives, clocks - length):
        threshold = bits(0, 15)
        for _ in range(groups - 1):
            threshold = _add(n, threshold, fees + [0] * 7, checks=ok)
        ok.append(less(n, threshold, bits(count, 15)))
    return n.problem(f"Distinct-word proof for {reads} reads and {clocks} clocks", n.inv(n.all(ok)))


def holds(p):
    buf = list(p.seeds)
    assert all(x in (0, 1) for x in buf)
    for a, b in p.gates:
        buf.append(1 - buf[a] * buf[b])
    return buf[p.root] == 0


def cases(n):
    from copy import deepcopy

    from burst import bounds, pairs, propose

    c = pairs(n)
    d = propose(c)
    clocks, reads = bounds(c, d)
    pos = distinct_bound(c, d, reads, clocks)
    assert holds(pos)
    yield pos
    for name in ("cap", "lost", "decrease", "reserve", "read", "clock"):
        bad = deepcopy(d)
        if name == "cap":
            bad["cap"] -= 1
        if name == "lost":
            bad["reserve"][2] = 1
        if name == "decrease":
            bad["level"][2] -= 1
        if name == "reserve":
            bad["reserve"][0] = 1
        q = distinct_bound(c, bad, reads + (name == "read"), clocks + (name == "clock"))
        assert not holds(q), name
        yield q


if __name__ == "__main__":
    for n in [4, 6, 10, 12, 16, 32]:
        p, *rejected = list(cases(n))
        print(n, len(p.seeds), len(p.gates), len(rejected), flush=True)
