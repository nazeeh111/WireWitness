"""Search for a smaller Mealy observer via potentially overlapping supports.

Membership R[m,s] means memory value m may stand for control state s.
For each symbol and m, choose ONE successor support containing all
possible next control states. There is no disjointness constraint.
This is advisory search. The ordinary induction queries still have
to check the selected machine and the lower bound stays independent.
"""

from __future__ import annotations

from collections import defaultdict

from .common import Budget, Limit
from .logic import Graph
from .solver import Oracle
from .spec import require

MAX_CODES = 12
MAX_CONTROL = 32
MAX_MOVES = 512


def search(p, symbols, k, budget):
    states = range(len(p.states))
    codes = range(k)
    g = Graph(limit=100000)
    rows = [[g.var(f"related:{m}:{s}") for s in states] for m in codes]
    groups = defaultdict(list)
    for symbol, move in zip(symbols, p.moves, strict=True):
        s, _, output, target, _ = move
        groups[symbol].append((s, output, target))
    constraints = [rows[0][s] for s in p.initial]
    constraints.extend(g.any(row) for row in rows)
    constraints.extend(g.any(row[s] for row in rows) for s in states)
    for edges in groups.values():
        # Each enabled source in a support needs the same event bit.
        for row in rows:
            zero, one = (g.any(row[s] for s, y, _ in edges if y == value) for value in (0, 1))
            constraints.append(-g.land(zero, one))
            constraints.append(
                g.any(g.all(g.lor(-row[s], other[t]) for s, _, t in edges) for other in rows)
            )
    with Oracle(g, budget) as sat:
        if not sat.sat([g.all(constraints)]):
            return None
        answer = sat.model()
    blocks = [{s for s in states if answer[g.names[row[s]]]} for row in rows]
    # Assign a concrete next code to the relation and drop unreachable
    # codes. Record only transitions with a legal preimage in this support.
    order = [0]
    ids = {0: 0}
    table = []
    for m in order:
        row = []
        for word, edges in sorted(groups.items()):
            live = [(y, t) for s, y, t in edges if s in blocks[m]]
            if not live:
                continue
            require(all(y == live[0][0] for y, _ in live), "Inconsistent closed-cover output")
            dest = next((j for j in codes if all(t in blocks[j] for _, t in live)), None)
            require(dest is not None, "Missing common successor in candidate cover")
            if dest not in ids:
                ids[dest] = len(order)
                order.append(dest)
            row.append([word, live[0][0], ids[dest]])
        table.append(row)
    return {"support": [sorted(blocks[j]) for j in order], "table": table}


def improve(p, symbols, lower, upper, budget):
    """Use bounded effort only in the gap between a witness and a feasible machine."""
    if len(p.states) > MAX_CONTROL or len(p.moves) > MAX_MOVES or lower >= upper:
        return None
    if lower > MAX_CODES:
        return None
    # Reserve most of the remaining budget for certifying a feasible plan.
    trial = Budget(min(10, budget.remaining() / 4))
    try:
        for k in range(lower, min(upper, MAX_CODES + 1)):
            trial.remaining()
            candidate = search(p, symbols, k, trial)
            if candidate is not None:
                return candidate
    except Limit:
        # An exhausted optional improvement cannot raise the state lower bound.
        return None
    return None
