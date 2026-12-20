"""Replay marked reset histories, with finite lookahead or a repeatable tail."""

from __future__ import annotations

from itertools import pairwise

from .causal import alternatives
from .common import Limit
from .model_claim import ModelClaim
from .obligations import Network, lower_bound
from .packing import Payment
from .spec import integer, require


def validate(p, row):
    require(
        isinstance(row, dict) and set(row) == {"bad", "clear", "mark", "loop"},
        "Malformed delay witness",
    )
    bad, clear = row["bad"], row["clear"]
    require(
        isinstance(bad, list) and isinstance(clear, list) and len(bad) == len(clear) > 0,
        "A delay witness needs two equally long runs",
    )
    if len(bad) > 2 * len(p.states) ** 2:
        raise Limit("Delay witness exceeds the size of two simple product paths")
    mark = integer(row["mark"], "target sample", 0, len(bad) - 1)
    loop = row["loop"]
    if loop is not None:
        integer(loop, "first sample in a post-target loop", mark + 1, len(bad) - 1)
    for path, want in ((bad, 1), (clear, 0)):
        for j in path:
            integer(j, "move", 0, len(p.moves) - 1)
        require(p.moves[path[0]][0] in p.initial, "Witness does not start at reset")
        require(
            all(p.moves[x][3] == p.moves[y][0] for x, y in pairwise(path)),
            "Disconnected moves in delay witness",
        )
        require(p.moves[path[mark]][2] == want, "Wrong event at marked sample")
        if loop is not None:
            require(p.moves[path[-1]][3] == p.moves[path[loop]][0], "Unclosed delay loop")
    alternatives(p, zip(bad, clear, strict=True))


def truncate(p, row, end):
    """The last delay of a band yields its weakest necessary purchase."""
    mark, loop = row["mark"], row["loop"]
    size = len(row["bad"])
    if end is not None and mark + end < size:
        size, loop = mark + end + 1, None
    else:
        require(loop is not None, "Witness expires before the claimed delay")
    x, y = row["bad"][:size], row["clear"][:size]
    return {
        "bad": x,
        "clear": y,
        "mark": mark,
        "loop": loop,
        "different": alternatives(p, zip(x, y, strict=True)),
    }


def marked_model(p, pairs, end, ledger=None):
    """An executable lower bound on the original one-step logic.

    Public sample tags delimit the active prefix, the unique target and an
    optional later loop. Rattle evaluates both reset runs. At termination
    either enough future samples followed the target, or both final states
    must equal their respective loop entries. The latter case represents
    every finite extension by repeating the same input segment.
    """
    horizon = max(len(row["bad"]) for row in pairs)
    # Model claims evaluate fixed vectors. They do not consume a new
    # Rattle split level per clock. Bound actual native work and ports.
    obs_width = p.free.bit_count() if ledger else len(p.ports)
    groups_width = [mask.bit_count() for mask in p.groups] if ledger else []
    if horizon * max([3 + obs_width, *groups_width]) > 32768:
        raise Limit("Marked observation history exceeds the native port limit")
    slots = len(p.reset.graph.names) + (3 + len(p.inputs)) * horizon + 1
    if slots * (1 + 2 * len(pairs)) + horizon * sum(groups_width) > 2_000_000:
        raise Limit("Marked observation vectors exceed the certificate budget")
    names = list(p.reset.graph.names.values())
    for t in range(horizon):
        if t:
            names.append(f"continue:{t}")
        names.extend([f"mark:{t}", f"loop:{t}"])
        names.extend(f"{t}/{key}" for key in p.inputs)
    n = Network(dict.fromkeys(names, 2))
    mapping = {k: n.wire[v] for k, v in p.reset.graph.names.items()}
    state = n.lower(p.reset.graph, p.reset.after, mapping)
    saved = [0] * len(state)
    observed, words, valid, marks, live = [], [], [], [], []
    active, seen, cycle, event = 1, 0, 0, 0

    def choose(bit, xs, ys):
        return [n.nand(n.nand(bit, x), n.nand(n.inv(bit), y)) for x, y in zip(xs, ys, strict=True)]

    def either(a, b):
        return n.nand(n.inv(a), n.inv(b))

    for t in range(horizon):
        if len(n.gates) > 800_000:
            raise Limit("Marked trajectory exceeds the native gate budget")
        if t:
            active = n.land(active, n.wire[f"continue:{t}"])
        mark, loop = n.wire[f"mark:{t}"], n.wire[f"loop:{t}"]
        observed.extend([active, mark, loop])
        marks.append(mark)
        live.append(active)
        valid.extend(
            [
                n.nand(mark, either(seen, n.inv(active))),
                n.nand(loop, n.inv(n.all([seen, active, n.inv(cycle)]))),
            ]
        )
        seen, cycle = either(seen, mark), either(cycle, loop)
        saved = choose(loop, state, saved)
        pins = dict(zip(p.state_names, state, strict=True))
        pins.update({key: n.wire[f"{t}/{key}"] for key in p.inputs})
        allowed, current, *bits = n.lower(
            p.w.graph, p.roots, {k: pins[v] for k, v in p.w.graph.names.items()}
        )
        valid.append(n.nand(active, n.inv(allowed)))
        event = either(event, n.land(mark, current))
        words.append([n.land(active, pin) for pin in bits[: len(p.ports)]])
        state = choose(active, bits[len(p.ports) :], state)

    closed = n.all(n.inv(n.xor(a, b)) for a, b in zip(state, saved, strict=True))
    enough = 0 if end is None else n.inv(n.all(n.nand(m, a) for m, a in zip(marks, live[end:])))
    legal = n.all([*valid, seen, n.nand(cycle, n.inv(closed)), either(cycle, enough)])

    def ports(mask):
        return [wire for word in words for j, wire in enumerate(word) if mask >> j & 1]

    observed.extend(ports(p.free if ledger else (1 << len(p.ports)) - 1))
    groups = [ports(mask) for mask in p.groups] if ledger else []
    if len(n.gates) > 800_000:
        raise Limit("Marked trajectory exceeds the native gate budget")

    def vector(row, side):
        values = p.vector(row[side], names)
        values[n.wire[f"mark:{row['mark']}"]] = 1
        if row["loop"] is not None:
            values[n.wire[f"loop:{row['loop']}"]] = 1
        return values

    trials = [(vector(row, "bad"), vector(row, "clear")) for row in pairs]
    return ModelClaim(n.inputs, n.gates, legal, event, observed, groups, trials, ledger)


def price_claims(p, pairs, end, cost, charges):
    if cost is None:
        require(
            len(pairs) == 1 and not pairs[0]["different"] and charges is None,
            "Hidden interval needs one full-menu witness",
        )
        return [marked_model(p, pairs, end)]
    if not cost:
        require(not pairs and charges is None, "Free interval needs no lower bound")
        return []
    require(pairs and all(r["different"] for r in pairs), "Missing payable delay witnesses")
    if charges is not None:
        ledger = Payment.bind(p.w, pairs, cost, charges)
        require([j for j, _, _ in ledger.rows] == list(range(len(pairs))), "Uncharged delay witness")
        return [marked_model(p, pairs, end, ledger)]
    # Integral packing can have a gap. Certify every cut with a unit
    # debit, then exclude cheaper covers with a separate Boolean query.
    claims = [lower_bound(p.w, pairs, cost)]
    for pair in pairs:
        ledger = Payment.bind(p.w, [pair], 1, [[0, 1]])
        claims.append(marked_model(p, [pair], end, ledger))
    return claims
