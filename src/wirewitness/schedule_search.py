"""Incomplete synthesis of time-dependent observer rules. No solver result is trusted.

Assign sets of plant states and pending events to shared observer codes.
The assignment is a relation, allowing different codes for the same plant
endpoint following different observations. Only the chosen table survives.
"""

from __future__ import annotations

from collections import deque

from .common import Limit
from .logic import Graph
from .plant import pack_words
from .solver import Oracle

MAX_ARCS = 4096
MAX_WORK = 32000
MAX_CODES = 8
MAX_PINS = 8
MAX_EXTRA = 8


def _arcs(p, time, words, start, period, cap, budget):
    """Reachability ignoring the implementation. Sticky follows the required output."""
    todo = deque((0, 0, s, 0) for s in range(len(p.states)))
    seen = set(todo)
    hold = (1 << time.delay) - 1
    edges = []
    while todo:
        budget.remaining()
        u = todo.popleft()
        phase, sticky, state, queue = u
        later = start if phase + 1 == start + period else phase + 1
        for i in p.out[state]:
            _, _, hit, dst, _ = p.moves[i]
            full = (queue << 1) | hit
            alarm = full >> time.delay if phase >= time.fill else 0
            v = later, sticky | alarm, dst, full & hold
            edges.append((u, words[i], alarm, v))
            if len(edges) > MAX_ARCS or len(edges) * cap**2 > MAX_WORK:
                raise Limit("Scheduled code search exceeds the transition budget")
            if v not in seen:
                todo.append(v)
                seen.add(v)
    return edges


def _solve(p, time, words, start, period, cap, budget):
    g = Graph()
    rules = {}
    cells = {}
    bits = (cap - 1).bit_length()

    def variables(count):
        return tuple(g.var(str(len(g.names))) for _ in range(count))

    def cell(u):
        if u not in cells:
            cells[u] = variables(cap)
        return cells[u]

    def table(key):
        if key not in rules:
            alarm, *step = variables(1 + bits)
            matches = [g.all(x if c >> j & 1 else -x for j, x in enumerate(step)) for c in range(cap)]
            rules[key] = alarm, step, matches
        return rules[key]

    edges = _arcs(p, time, words, start, period, cap, budget)
    clauses = [cell((0, 0, s, 0))[0] for s in range(len(p.states))]
    for u, word, answer, v in edges:
        for code, member in enumerate(cell(u)):
            alarm, _, matches = table((*u[:2], code, word))
            # There is no injectivity constraint on cell membership.
            # All outgoing choices are universal, including at a dead end.
            valid = g.any(g.land(x, y) for x, y in zip(matches, cell(v), strict=True))
            clauses.append(g.lor(-member, g.land(alarm if answer else -alarm, valid)))

    with Oracle(g, budget) as solver:
        if not solver.sat([g.all(clauses)]):
            return None
        values = g.evaluate(solver.model())

    # Trim arbitrary model choices on unused inputs. Keep only the rules
    # reached after a clear, and put the used code names in a dense range.
    out = {}
    for u, word, _, v in edges:
        out.setdefault(u, []).append((word, v))
    todo = deque(((0, 0, s, 0), 0) for s in range(len(p.states)))
    seen = set(todo)
    names = {0: 0}
    used = {}
    while todo:
        u, code = todo.popleft()
        for word, v in out.get(u, []):
            key = *u[:2], code, word
            alarm, step, _ = rules[key]
            after = sum(int(values[x]) << j for j, x in enumerate(step))
            names.setdefault(after, len(names))
            used[(*u[:2], names[code], word)] = int(values[alarm]), names[after]
            if (v, after) not in seen:
                todo.append((v, after))
                seen.add((v, after))
    return {
        "transient": start,
        "period": period,
        "states": len(names),
        "rules": [[*k, *used[k]] for k in sorted(used)],
    }


def find(p, time, chosen, cap, budget):
    """Try short schedules, preferring fewer clock phases. Failure is inconclusive."""
    if not 1 <= cap <= MAX_CODES or len(chosen) > MAX_PINS:
        return None
    ordered = sorted(chosen, key=lambda i: p.w.all_taps[i].label)
    words = pack_words(p.moves, ordered)
    for size in range(time.fill + 1, time.fill + MAX_EXTRA + 2):
        for period in range(1, min(8, size - time.fill) + 1):
            row = _solve(p, time, words, size - period, period, cap, budget)
            if row is not None:
                return row
    return None
