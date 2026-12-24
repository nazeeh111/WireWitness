"""Counterexample-guided search across memory capacities. Never run on replay."""

from __future__ import annotations

from . import access, horizon_graph, packing, schedule_search
from .allocation_cuts import collision, memory
from .common import Limit
from .horizon_tail import Tail
from .scheduled import Scheduled
from .search import weighted_cover
from .spec import require


def propose(project, p, time, selected, budget):
    """Compile against the purchased pins, even when some turn out to be redundant."""
    chosen, _ = p.project(p.mask(selected))
    t = Tail(project, p, chosen, time.delay, budget, prior=time.prior)
    require(t.result.detector is not None, "No decoder despite separated windows")
    t.minimize(budget)
    if time.fill and 1 < t.memory.k <= access.MAX_CODES:
        item = access.find(p, t, budget)
        if item is not None:
            t.specialize(p, budget, item.record)
    states = t.access.upper if t.access else t.memory.k
    body = {"selected": selected, "window": t.record, "memory": t.memory.record}
    if t.access:
        body["access"] = t.access.record
    return states, body


def packing_obstacle(p, time, mask, goal, budget):
    """Try to refute a capacity before synthesizing the next circuit."""
    if not time.fill or goal > access.MAX_CODES:
        return None
    args = p, mask, time.delay, time.fill, goal
    for reachable in (False, True):
        if reachable and len(p.initial) == len(p.states):
            break
        found = access._discover(*args, budget, reachable=reachable)
        lower = len(found["prefixes"]) if found else 1
        if lower < goal:
            found = access._refine(*args, lower, budget, reachable=reachable)
        if found and len(found["prefixes"]) >= goal:
            return {**found, "reachable": True} if reachable else found
    return None


def discover(project, p, time, budget, limit):
    """Visit capacities just below the most recent feasible machine.

    A failure never removes a plan without a corresponding positive
    witness. Partial progress can still establish an exact price over
    the covered capacities. The checker derives the range from scratch.
    """
    rows = []
    points = []
    cache = {}
    cap = None

    def attempt():
        nonlocal cap
        purchase = weighted_cover([c.edge() for c, _ in rows if c.active(cap)], p.costs, budget)
        if purchase is None:
            return False
        cost = sum(p.costs[i] for i in purchase)
        mask = p.mask(purchase)
        if mask not in cache:
            d, _, row = horizon_graph.analyze(p, mask, budget, lookback=time.prior)
            if d is None or d > time.delay:
                cut, _ = collision(p, time, row)
                require(
                    not set(purchase).intersection(cut.different),
                    "Collision does not exclude this bus",
                )
                rows.append((cut, {"collision": row}))
                return bool(cut.different)
        if cap is not None:
            witness = packing_obstacle(p, time, mask, cap + 1, budget)
            if witness is not None:
                cut, _, _ = memory(p, time, witness)
                require(
                    cut.active(cap) and not set(purchase).intersection(cut.different),
                    "Packing does not exclude this bus",
                )
                rows.append((cut, {"packing": witness}))
                return bool(cut.different)
        if mask not in cache:
            cache[mask] = propose(project, p, time, purchase, budget)
        states, body = cache[mask]
        if cap is not None and states > cap:
            # A window implementation can discard a paid pin useful to
            # state minimization. Also try all paid pins with a public
            # phase clock and the previous sticky as extra table inputs.
            chosen, _ = p.project(mask)
            table = schedule_search.find(p, time, chosen, cap, budget)
            if table is None:
                return False
            # Check replay size limits before replacing an existing point.
            observer = Scheduled(p, time, chosen, table, budget)
            states, body = observer.states, {"scheduled": table}
            cache[mask] = states, body
        if points and points[-1][0] == cost:
            points.pop()
        points.append((cost, states, {**body, "selected": purchase}))
        cap = states - 1
        return cap > 0

    for _ in range(limit):
        try:
            if not attempt():
                break
        except Limit:
            if not points:
                raise
            budget.remaining()
            break

    if not points and not any(c.need is None and not c.different for c, _ in rows):
        raise Limit("No implementation or full-menu collision before the allocation limit")

    # Drop weaker rows only when a stronger row is active at every
    # capacity the removed row would cover. Keep one representative.
    def dominates(i, a, j, b):
        subset = a.edge() & b.edge() == a.edge()
        longer = a.need is None or (b.need is not None and a.need >= b.need)
        return subset and longer and (a != b or i < j)

    rows = [
        (c, r)
        for j, (c, r) in enumerate(rows)
        if not any(dominates(i, x, j, c) for i, (x, _) in enumerate(rows))
    ]
    frontier = []
    for i, (price, _, body) in enumerate(points):
        high = points[i - 1][1] - 1 if i else None
        edges = [c.different for c, _ in rows if c.active(high)]
        charges = packing.suggest(p.costs, edges, price)
        frontier.append({**body, "charges": charges})
    return {"cuts": [value for _, value in rows], "plans": list(reversed(frontier))}
