"""Replay marked reset histories, with finite lookahead or a repeatable tail."""

from __future__ import annotations

from itertools import pairwise

from .causal import alternatives
from .common import Limit
from .model_claim import ModelClaim
from .obligations import Network, lower_bound
from .packing import Payment
from .spec import integer, require


def history_depth(rows):
    """A sufficient fixed lookback for this purchase and the first delay in its band."""
    return max((k for _, _, k in rows["past"]), default=0) if isinstance(rows, dict) else 0


def validate(p, row, *, lookback=None):
    fields = {"bad", "clear", "mark", "loop"}
    if lookback is not None:
        fields.add("past_loop_end")
    require(
        isinstance(row, dict) and set(row) == fields,
        "Malformed delay witness",
    )
    bad, clear = row["bad"], row["clear"]
    require(
        isinstance(bad, list) and isinstance(clear, list) and len(bad) == len(clear) > 0,
        "A delay witness needs two equally long runs",
    )
    if len(bad) > 2 * len(p.states) ** 2 + int(lookback is not None):
        raise Limit("Delay witness exceeds the size of two simple product paths")
    mark = integer(row["mark"], "target sample", 0, len(bad) - 1)
    loop = row["loop"]
    if loop is not None:
        integer(loop, "first sample in a post-target loop", mark + 1, len(bad) - 1)
    entry = row.get("past_loop_end")
    if entry is not None:
        integer(entry, "past loop end", 1, mark)
    elif lookback is not None:
        require(
            lookback != "finite" and mark >= lookback, "Too little matched history before the target"
        )
    for path, want in ((bad, 1), (clear, 0)):
        for j in path:
            integer(j, "move", 0, len(p.moves) - 1)
        if lookback is None:
            require(p.moves[path[0]][0] in p.initial, "Witness does not start at reset")
        if entry is not None:
            require(p.moves[path[0]][0] == p.moves[path[entry]][0], "Unclosed past loop")
        require(
            all(p.moves[x][3] == p.moves[y][0] for x, y in pairwise(path)),
            "Disconnected moves in delay witness",
        )
        require(p.moves[path[mark]][2] == want, "Wrong event at marked sample")
        if loop is not None:
            require(p.moves[path[-1]][3] == p.moves[path[loop]][0], "Unclosed delay loop")
    alternatives(p, zip(bad, clear, strict=True))


def truncate(p, row, end, *, history=None):
    """The last delay of a band yields its weakest necessary purchase."""
    mark, loop = row["mark"], row["loop"]
    size = len(row["bad"])
    if end is not None and mark + end < size:
        size, loop = mark + end + 1, None
    else:
        require(loop is not None, "Witness expires before the claimed delay")
    start = 0
    rewind = row.get("past_loop_end")
    if history is not None:
        if history == "finite" or history > mark:
            require(rewind is not None, "Witness has insufficient preceding history")
        elif history < mark:
            # This invocation discards any earlier difference and starts
            # its replay at the new, individually reachable state.
            start = mark - history
            rewind = None
    x, y = row["bad"][start:size], row["clear"][start:size]
    return {
        "bad": x,
        "clear": y,
        "mark": mark - start,
        "loop": loop - start if loop is not None else None,
        **({"past_loop_end": rewind} if "past_loop_end" in row else {}),
        "different": alternatives(p, zip(x, y, strict=True)),
    }


def marked_model(p, pairs, end, ledger=None, *, lookback=None):
    """An executable lower bound on the original one-step logic.

    Public sample tags delimit the active prefix, the unique target and an
    optional later loop. Rattle evaluates both reset runs. At termination
    either enough future samples followed the target, or both final states
    must equal their respective loop entries. The latter case represents
    every finite extension by repeating the same input segment. For a
    sliding window, start at a checked reachable state. A second public
    tag certifies a repeatable leading segment for arbitrary warm-up.
    """
    horizon = max(len(row["bad"]) for row in pairs)
    # Model claims evaluate fixed vectors. They do not consume a new
    # Rattle split level per clock. Bound actual native work and ports.
    obs_width = p.free.bit_count() if ledger else len(p.ports)
    groups_width = [mask.bit_count() for mask in p.groups] if ledger else []
    window = lookback is not None
    tags = 3 + int(window)
    names = list(p.state_names if window else p.reset.graph.names.values())
    if horizon * max([tags + obs_width, *groups_width]) > 32768:
        raise Limit("Marked observation history exceeds the native port limit")
    slots = len(names) + (tags + len(p.inputs)) * horizon + 1
    if slots * (1 + 2 * len(pairs)) + horizon * sum(groups_width) > 2_000_000:
        raise Limit("Marked observation vectors exceed the certificate budget")
    for t in range(horizon):
        if t:
            names.append(f"continue:{t}")
        names.extend([f"mark:{t}", f"loop:{t}"])
        if window:
            names.append(f"return:{t}")
        names.extend(f"{t}/{key}" for key in p.inputs)
    n = Network(dict.fromkeys(names, 2))
    if window:
        start = state = [n.wire[k] for k in p.state_names]
    else:
        mapping = {k: n.wire[v] for k, v in p.reset.graph.names.items()}
        state = n.lower(p.reset.graph, p.reset.after, mapping)
    saved = [0] * len(state)
    observed, words, valid, marks, live = [], [], [], [], []
    active, seen, cycle, event = 1, 0, 0, 0
    if window:
        returned = 0
        valid.append(n.inv(n.all(n.inv(n.matches(start[::-1], q)) for q in p.states)))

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
        if window:
            end_past = n.wire[f"return:{t}"]
            same = n.all(n.inv(n.xor(x, y)) for x, y in zip(state, start, strict=True))
            inside = n.all([int(t > 0), active, n.inv(seen), n.inv(returned), same])
            valid.append(n.nand(end_past, n.inv(inside)))
            observed.append(end_past)
            returned = either(returned, end_past)
            if lookback == "finite" or t < lookback:
                valid.append(n.nand(mark, n.inv(returned)))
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
        values = p.vector(row[side], names, reachable=True) if window else p.vector(row[side], names)
        if window and row["past_loop_end"] is not None:
            values[n.wire[f"return:{row['past_loop_end']}"]] = 1
        values[n.wire[f"mark:{row['mark']}"]] = 1
        if row["loop"] is not None:
            values[n.wire[f"loop:{row['loop']}"]] = 1
        return values

    trials = [(vector(row, "bad"), vector(row, "clear")) for row in pairs]
    return ModelClaim(n.inputs, n.gates, legal, event, observed, groups, trials, ledger)


def price_claims(p, pairs, end, cost, charges, *, lookback=None):
    if cost is None:
        require(
            len(pairs) == 1 and not pairs[0]["different"] and charges is None,
            "Hidden interval needs one full-menu witness",
        )
        return [marked_model(p, pairs, end, lookback=lookback)]
    if not cost:
        require(not pairs and charges is None, "Free interval needs no lower bound")
        return []
    require(pairs and all(r["different"] for r in pairs), "Missing payable delay witnesses")
    if charges is not None:
        ledger = Payment.bind(p.w, pairs, cost, charges)
        require([j for j, _, _ in ledger.rows] == list(range(len(pairs))), "Uncharged delay witness")
        return [marked_model(p, pairs, end, ledger, lookback=lookback)]
    # Integral packing can have a gap. Certify every cut with a unit
    # debit, then exclude cheaper covers with a separate Boolean query.
    claims = [lower_bound(p.w, pairs, cost)]
    for pair in pairs:
        ledger = Payment.bind(p.w, [pair], 1, [[0, 1]])
        claims.append(marked_model(p, [pair], end, ledger, lookback=lookback))
    return claims
