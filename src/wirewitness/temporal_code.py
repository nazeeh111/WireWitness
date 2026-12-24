"""Reuse the certified stateless channel across a single clock boundary.

The pending register sends a message from the first reading. The next
reading is side information. The RAM still receives one resolved event bit.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import channel_graph as channel
from .common import Limit
from .obligations import Network
from .plant import check_projection, explicit_columns
from .residual import _bits, _select
from .spacing import _bounded, _equal
from .spec import require


@dataclass(frozen=True)
class Code:
    bits: int
    send: tuple[int, ...]
    accept: tuple[tuple[int, ...], ...]

    def event(self, x, y):
        return y in self.accept[self.send[x]]


def relation(p, symbols, budget):
    return join(p.moves, len(p.states), symbols, budget)


def join(moves, states, symbols, budget):
    """One witness per distinct (first word, next word, event) triple.

    An unobserved payload is irrelevant only after the plant proved that
    *all* its values work. The RAM pins have already excluded that payload.
    """
    incoming = [{} for _ in range(states)]
    following = [{} for _ in range(states)]
    for i, (a, _, e, b, _) in enumerate(moves):
        incoming[b].setdefault((symbols[i], int(e)), i)
        following[a].setdefault(symbols[i], i)

    pairs = {}
    for before, after in zip(incoming, following, strict=True):
        for (x, event), i in before.items():
            budget.remaining()
            for y, j in after.items():
                pairs.setdefault((x, y, event), (i, j))
                if len(pairs) > channel.MAX_ROWS:
                    raise Limit("Too many two-sample rows for the pending code")
    return dict(sorted(pairs.items()))


def discover(p, symbols, width, budget):
    table = relation(p, symbols, budget)
    plan = channel.solve(list(table), width, budget)
    if plan["hidden"] is not None:
        raise Limit("Two consecutive readings do not determine this event. Try --compact.")
    return plan


def verify(p, chosen, symbols, model, budget):
    """Validate the graph certificate and bind its rows to actual moves."""
    require(
        isinstance(model, dict)
        and set(model) == {"encoder", "decoder", "width", "clique", "raw", "hidden"}
        and model["hidden"] is None,
        "Expected a complete pending code",
    )
    check_projection(p, chosen, symbols)
    width = len(chosen)
    pairs = relation(p, symbols, budget)
    require(pairs, "No adjacent moves")
    exclusion = channel.check(list(pairs), width, model)
    bits = model["width"]
    require(bits >= 2, "Expected a multi-bit pending code")
    send = dict(model["encoder"])
    receive = [[] for _ in range(1 << bits)]
    for c, y, flag in model["decoder"]:
        if flag:
            receive[c].append(y)
    code = Code(
        bits, tuple(send.get(x, 0) for x in range(1 << width)), tuple(tuple(row) for row in receive)
    )
    problem = check_pairs(p, chosen, pairs, code, budget)
    return code, [problem, *exclusion]


def check_pairs(p, chosen, pairs, code, budget):
    """Check projected words, adjacency and Boolean decoding for each row.

    Every row used for an exclusion edge must be realized. Completeness
    of the relation follows by the host join over all intermediate states.
    """
    explicit_columns(p, chosen)
    width = len(chosen)
    state_bits = (len(p.states) - 1).bit_length()
    used = sorted({i for pair in pairs.values() for i in pair})
    if len(used) * (width + 1 + 2 * state_bits) > 65534:
        raise Limit("Too many input bits for the adjacent code witnesses")
    seeds = {}
    for i in used:
        a, w, e, b, _ = p.moves[i]
        seeds[f"event:{i}"] = int(e)
        for pin in chosen:
            seeds[f"word:{i}:{pin}"] = w >> pin & 1
        for tag, value in (("src", a), ("dst", b)):
            for j in range(state_bits):
                seeds[f"{tag}:{i}:{j}"] = value >> j & 1
    n = Network(seeds)
    ports = {i: [n.wire[f"word:{i}:{k}"] for k in chosen] for i in used}

    def state(tag, i):
        return [n.wire[f"{tag}:{i}:{j}"] for j in range(state_bits)]

    checks = []
    outputs = [set(row) for row in code.accept]
    sender = [_bits(c, code.bits) for c in code.send]
    receiver = [[int(y in accept) for accept in outputs] for y in range(1 << width)]
    left, right = {}, {}
    for (x, y, hit), (i, j) in pairs.items():
        checks.extend(
            [
                n.matches(ports[i][::-1], x),
                n.matches(ports[j][::-1], y),
                _equal(n, state("dst", i), state("src", j)),
            ]
        )
        event = n.wire[f"event:{i}"]
        checks.append(event if hit else n.inv(event))
        # Reuse the first occurrence only after checking every one.
        if x not in left:
            left[x] = _select(n, ports[i], sender)
        if y not in right:
            right[y] = [[bit] for bit in _select(n, ports[j], receiver)]
        answer = _select(n, left[x], right[y])[0]
        checks.append(n.inv(n.xor(answer, event)))
        _bounded(n, budget)
    problem = n.problem(
        "Adjacent moves realize the pending-code table and all its answers", n.inv(n.all(checks))
    )
    _bounded(n, budget)
    return problem
