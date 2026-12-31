"""Search Boolean follow-up schedules in bit-parallel breadth-first layers.

One bit represents each subset of words already measured. Work and
storage limits apply even with 16 or fewer free words. The search
supplies upper bounds only. Failure leaves prior evidence unchanged.
"""

from collections import defaultdict

from . import trial_inference as infer
from .spec import require

MAX_ARCS = 500_000


def solve(c, result, limit, ceiling):
    """Return a schedule of at most ceiling clocks or decline the search."""
    free = sorted(result.free)
    if not 1 <= len(free) <= 16 or not 2 <= ceiling <= 256:
        return None
    if len(c.moves) > 1024:
        return None
    _, simple = infer.recovery(c, result, None, separate=True)
    direct = {q.word for q in simple if q.raw}
    if not len(direct) <= limit <= len(free):
        return None
    # Each blocked word must eventually be read directly. Reserve these
    # reads in advance. Only optional direct reads reduce the balance.
    if limit == len(free):
        direct = result.free
    spare = limit - len(direct)
    n = 1 << len(free)
    levels = 2 * (1 + spare) * ceiling
    vertices = {m[0] for m in c.moves} | {m[3] for m in c.moves}
    size = len(vertices) * levels
    # Charge even unreachable controller rows at maximum bit width.
    if size * (128 + n // 7) > 64 << 20:
        return None
    bits = {w: 1 << i for i, w in enumerate(free)}
    # Bit m of low[b] is one exactly when subset m lacks word bit b.
    low = {b: ((1 << n) - 1) // ((1 << b) + 1) for b in bits.values()}
    start = c.start // 2
    arcs = defaultdict(list)
    for i, (s, w, _, t, _) in enumerate(c.moves):
        for quiet in (False, True):
            b = bits.get(w, 0)
            cost = int(bool(b) and not quiet and w not in direct)
            target = t, quiet and w in result.zero
            if cost:
                # Postpone optional spending. A later segment may instead
                # test this word through a reset and forced-zero prefix.
                arcs[s, quiet].append((target, 0, 0, i))
            if not cost or spare:
                arcs[s, quiet].append((target, b, cost, i))
    for s in sorted(vertices):
        for quiet in (False, True):
            arcs[s, quiet].append(((start, True), 0, 0, None))
    layers = [{((start, True), spare): 1}]
    reached = defaultdict(int, layers[0])
    # Only visited frontiers consume work. Unwinding scans each such
    # frontier at most once again, including move and reset alternatives.
    remaining = MAX_ARCS
    for _ in range(1, ceiling):
        after = defaultdict(int)
        for (state, budget), masks in layers[-1].items():
            remaining -= len(arcs[state])
            if remaining < 0:
                return None
            for dest, b, cost, _ in arcs[state]:
                if cost > budget:
                    continue
                if not b:
                    new = masks
                else:
                    new = (masks & low[b]) << b
                    if not cost:
                        new |= masks & ~low[b]
                after[dest, budget - cost] |= new
        for node in after:
            after[node] &= ~reached[node]
            reached[node] |= after[node]
        layers.append({s: m for s, m in after.items() if m})
        if not layers[-1]:
            return None
        for end, masks in layers[-1].items():
            if masks >> (n - 1):
                return _unwind(c, arcs, layers, end, n - 1)
    return None


def _unwind(c, arcs, layers, end, target):
    """Recover one predecessor per clock. Avoid a parent table per subset."""

    def before(layer, node, mask):
        for (state, budget), masks in layer.items():
            for dest, b, cost, i in arcs[state]:
                if node != (dest, budget - cost) or b and not mask & b:
                    continue
                if b and masks >> (mask ^ b) & 1:
                    return (state, budget), mask ^ b, i, not state[1]
                if not cost and masks >> mask & 1:
                    return (state, budget), mask, i, None
        raise ValueError("Missing predecessor")

    parent = {0: None}
    for depth in range(len(layers) - 1, 0, -1):
        end, target, move, raw = before(layers[depth - 1], end, target)
        parent[depth] = (depth - 1, move, raw)
    require(target == 0 and end in layers[0], "Bad origin")
    return infer._decode(c, parent, len(layers) - 1)
