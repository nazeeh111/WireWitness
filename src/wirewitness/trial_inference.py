"""Consequences of partial readings of a fixed, memoryless Boolean alarm.

A low OR forbids every word in its support. In the largest surviving
truth table all other words are high. Clear each of those words alone.
The ones we cannot clear are exactly the remaining singleton clauses.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from heapq import heappop, heappush

from .common import Limit
from .spec import integer, require

MAX_ACTIVE_CLAUSES = 12
MAX_SITES = 4096
MAX_ROUTE_ARCS = 50000


@dataclass(frozen=True)
class Sample:
    capture: int
    edge: int
    signal: str
    value: int
    support: frozenset[int]


def samples(steps, captures):
    """Split at sampled resets. Disabled values are absent from captures."""
    # Every physical reading only constrains a table once. Contradictory
    # duplicates still have two different keys and both must survive.
    pools = {}
    prefix = set()
    for i, step in enumerate(steps, 1):
        if step is None:
            prefix.clear()
            continue
        w = step["word"]
        prefix.add(w)
        if step["raw"]:
            pools[i, "alarm"] = frozenset([w])
        if step["read"]:
            pools[i, "sticky"] = frozenset(prefix)
    rows = {}
    for j, capture in enumerate(captures, 1):
        for edge, signal, value in capture:
            require((edge, signal) in pools, "Reading outside the original schedule")
            integer(value, "recorded bit", 0, 1)
            rows.setdefault((edge, signal, value), Sample(j, edge, signal, value, pools[edge, signal]))
            if len(rows) > MAX_SITES:
                raise Limit(f"More than {MAX_SITES} distinct readings")
    return list(rows.values())


@dataclass(frozen=True)
class Findings:
    zero: dict[int, int]  # word -> index of a forcing reading
    one: dict[int, int]
    free: frozenset[int]
    conflict: int | None = None

    @property
    def maximum(self):
        return self.free.union(self.one)

    def reasons(self, rows):
        """One-based row numbers. A high needs the other words ruled out."""

        def explain(i):
            return {
                "positive": i + 1,
                "negative": sorted({self.zero[w] + 1 for w in rows[i].support if w in self.zero}),
            }

        if self.conflict is not None:
            return {"conflict": explain(self.conflict)}
        return {
            "forced_zero": [{"word": w, "negative": i + 1} for w, i in sorted(self.zero.items())],
            "forced_one": [{"word": w, **explain(i)} for w, i in sorted(self.one.items())],
            "free": sorted(self.free),
        }


def classify(words, rows):
    zero, one = {}, {}
    for i, row in enumerate(rows):
        require(row.support <= words, "Reading contains an illegal word")
        if not row.value:
            for w in row.support:
                zero.setdefault(w, i)
    for i, row in enumerate(rows):
        if row.value:
            remaining = row.support.difference(zero)
            if not remaining:
                return Findings(zero, {}, frozenset(), i)
            if len(remaining) == 1:
                one.setdefault(next(iter(remaining)), i)
    return Findings(zero, one, frozenset(words).difference(zero, one))


def _components(clauses):
    # Disjoint sets of words have independent assignments. Merge only
    # clauses sharing a word, including transitive overlaps.
    groups = []
    for clause in clauses:
        keep = []
        words, part = clause, [clause]
        for vertices, edges in groups:
            if words.isdisjoint(vertices):
                keep.append((vertices, edges))
            else:
                words = words | vertices
                part.extend(edges)
        if len(part) > MAX_ACTIVE_CLAUSES:
            return None
        groups = [*keep, (words, part)]
    return groups


def count(rows, result):
    """Count compatible tables and each low branch. Optional host arithmetic.

    Inclusion-exclusion over violated high readings. A term fixes the union
    to zero. For a given bit, its low branch gets that term in full if the
    bit is in the union and half otherwise.
    """
    if result.conflict is not None:
        return 0, {}
    pending = {r.support & result.free for r in rows if r.value and r.support.isdisjoint(result.one)}
    smallest = []
    for pool in sorted(pending, key=lambda p: (len(p), sorted(p))):
        if not any(other <= pool for other in smallest):
            smallest.append(pool)
        # Distinct nontrivial clauses have at least two words per component.
        if len(smallest) > MAX_ACTIVE_CLAUSES * (len(result.free) // 2):
            return None, None
    parts = _components(smallest)
    if parts is None:
        return None, None
    total = 1 << len(result.free)
    local = {}
    for words, clauses in parts:
        order = sorted(words)
        masks = [sum(1 << i for i, w in enumerate(order) if w in pool) for pool in clauses]
        terms = {0: 1}
        for mask in masks:
            for old, sign in list(terms.items()):
                key = mask | old
                terms[key] = terms.get(key, 0) - sign
        assignments = 0
        extra = [0] * len(words)
        for union, coefficient in terms.items():
            term = coefficient << (len(words) - union.bit_count())
            assignments += term
            while union:
                bit = union & -union
                extra[bit.bit_length() - 1] += term
                union -= bit
        total = (total >> len(words)) * assignments
        for w, difference in zip(order, extra, strict=True):
            local[w] = ((assignments + difference) // 2, assignments)
    low = {}
    for w in sorted(result.free):
        numerator, denominator = local.get(w, (1, 2))
        low[w] = total // denominator * numerator
        require(0 < low[w] <= total // 2, "Invalid Boolean split")
    return total, low


@dataclass(frozen=True)
class Query:
    word: int
    raw: bool
    path: tuple[int, ...]  # moves from reset or the preceding reading
    reset: bool = True

    @property
    def signal(self):
        return "alarm" if self.raw else "sticky"


def _prefixes(c, through):
    """Shortest paths to words after a prefix entirely in through."""
    arcs = defaultdict(list)
    for i, (s, _, _, _, _) in enumerate(c.moves):
        arcs[s].append(i)
    start = c.start // 2
    paths = {start: ()}
    queue = [start]
    visible = {}
    for s in queue:
        for i in arcs[s]:
            _, w, _, t, _ = c.moves[i]
            if w not in visible or (w in through and t not in paths):
                prefix = (*paths[s], i)
                visible.setdefault(w, prefix)
                if w in through and t not in paths:
                    paths[t] = prefix
                    queue.append(t)
    return frozenset(queue), visible


def _weave(c, zero, order):
    """Find a shortest drive in this order. Only a raw site can share a segment.

    After each requested word, retain the cheapest prefix at each possible
    ending state. For the next word, use a multi-source shortest path. Every
    previous ending may continue directly to a raw site. The cheapest
    ending can also pay one clock to restart. At a sticky site only the
    fresh start is eligible and only known zeros may precede the word.
    """
    arcs = defaultdict(list)
    for i, (s, _, _, _, _) in enumerate(c.moves):
        arcs[s].append(i)
    start = c.start // 2
    done = {start: (0, ())}
    for q in order:
        best = min(done, key=lambda s: done[s][0])
        cost = done[best][0]
        heap = [(cost + 1, start, True, best, ())]
        if q.raw and cost:
            for s, (distance, _) in done.items():
                heappush(heap, (distance, s, False, s, ()))
        closed = set()
        ends = {}
        while heap:
            distance, s, reset, source, prefix = heappop(heap)
            if s in closed:
                continue
            closed.add(s)
            for i in arcs[s]:
                _, w, _, t, _ = c.moves[i]
                if w == q.word and t not in ends:
                    test = Query(w, q.raw, (*prefix, i), reset)
                    ends[t] = (distance + 1, (*done[source][1], test))
                if t not in closed and (q.raw or w in zero):
                    heappush(heap, (distance + 1, t, reset, source, (*prefix, i)))
        require(ends, "Cannot connect identification tests")
        done = ends
    return min(done.values(), key=lambda x: x[0])


def recovery(c, result, low, *, separate=False, work=MAX_ROUTE_ARCS):
    """One isolating reading per free word. Each sticky target needs a fresh reset.

    On the largest surviving table, separating its single deletion at w
    requires a pool containing w and no other potentially high word. The
    first w must be preceded only by forced zeros for sticky to do that.
    """
    require(c.family == "boolean" and result.conflict is None, "Need a consistent Boolean record")
    reachable, sticky = _prefixes(c, result.zero)
    raw = {}
    if not result.free.issubset(sticky):
        _, raw = _prefixes(c, c.table)
    plan = []
    for w in sorted(result.free):
        if w in sticky:
            plan.append(Query(w, False, sticky[w]))
        else:
            require(w in raw, "Missing legal path to a free word")
            plan.append(Query(w, True, raw[w]))
    # Low has at most half the tables. Prefer a balanced first split,
    # then sticky, then a short prefix. This is not a clock optimum.
    plan.sort(key=lambda q: (-low[q.word] if low else 0, q.raw, len(q.path), q.word))
    if not separate and raw and len(plan) > 1:
        plan = _shorten(c, result, plan)
        plan = _improve(c, result, plan, sum(q.raw for q in plan), plan, work)
    return reachable, plan


def _shorten(c, result, plan):
    # Prefer the balanced first split on ties. Starting with a direct
    # measurement can require an extra reset before the next sticky one.
    def key(q):
        return q.raw, q.word

    orders = [plan]
    for order in ([plan[0], *sorted(plan[1:], key=key)], sorted(plan, key=key)):
        if order not in orders:
            orders.append(order)
    _, best = min((_weave(c, result.zero, o) for o in orders), key=lambda x: x[0])
    return list(best)


def _clocks(plan):
    return sum(len(q.path) + q.reset for q in plan)


def _decode(c, parent, end):
    """Fold a walk back into the same checked query format as the order heuristic."""
    actions = []
    while parent[end] is not None:
        end, move, raw = parent[end]
        actions.append((move, raw))
    plan = []
    prefix = []
    reset = True
    for move, raw in reversed(actions):
        if move is None:
            require(not prefix, "Unused recovery moves before reset")
            reset = True
            continue
        prefix.append(move)
        if raw is not None:
            plan.append(Query(c.moves[move][1], raw, tuple(prefix), reset))
            prefix = []
            reset = False
    return plan


def _improve(c, result, minimum, allowance, incumbent, work):
    """Explore orders jointly without enumerating the surviving tables.

    On the largest surviving table, a segment is quiet until the first
    nonzero-capable word. If it is still needed, take sticky there for
    free. Delaying that reading cannot isolate a second word. On a dirty
    segment try both spending direct access and saving it for later.
    No proof claim depends on how much of this graph we visit.
    """
    ceiling = _clocks(incumbent)
    if not work or ceiling == clock_bound(c, result, minimum, allowance).lower:
        return incumbent
    start = c.start // 2
    # State after one mandatory reset. Each arc costs exactly one clock.
    initial = (start, True, 0, 0)
    queue = [(initial, 1)]
    parent = {initial: None}
    bits = {q.word: 1 << i for i, q in enumerate(minimum)}
    goal = (1 << len(bits)) - 1
    arcs = defaultdict(list)
    for i, (s, w, _, t, _) in enumerate(c.moves):
        arcs[s].append((i, t, bits.get(w, 0), w in result.zero))
    for node, cost in queue:
        s, quiet, seen, used = node
        left = (goal ^ seen).bit_count()
        # At most one remaining sticky target can use this segment.
        if cost + left + max(0, left - (allowance - used) - quiet) >= ceiling:
            continue
        work -= len(arcs[s]) + 1
        if work < 0:
            break
        restart = (start, True, seen, used)
        if restart not in parent:
            parent[restart] = (node, None, None)
            queue.append((restart, cost + 1))
        for move, t, bit, zero in arcs[s]:
            new = bit and not (seen & bit)
            if new and (quiet or used < allowance):
                sampled = (t, False, seen | bit, used + int(not quiet))
                if sampled not in parent:
                    parent[sampled] = (node, move, not quiet)
                    if seen | bit == goal:
                        return _decode(c, parent, sampled)
                    queue.append((sampled, cost + 1))
                if quiet:
                    continue
            skip = (t, quiet and zero, seen, used)
            if skip not in parent:
                parent[skip] = (node, move, None)
                queue.append((skip, cost + 1))
    return incumbent


def with_access(c, result, minimum, limit, *, work=MAX_ROUTE_ARCS):
    """Try buying direct access for words with expensive sticky prefixes.

    Always keep the original solution available. The lower bound below
    holds irrespective of this ordering heuristic.
    """
    extra = limit - sum(q.raw for q in minimum)
    if not minimum or extra <= 0:
        return minimum
    sticky = sorted((q for q in minimum if not q.raw), key=lambda q: (len(q.path), q.word))
    choices = [minimum]
    # Even if every word may be read directly, prefer a free initial
    # sticky sample when it costs no more clocks.
    for k in dict.fromkeys((max(1, len(sticky) - extra), max(0, len(sticky) - extra))):
        if k >= len(sticky):
            continue
        buy = {q.word for q in sticky[k:]}
        trial = [replace(q, raw=q.raw or q.word in buy) for q in minimum]
        choices.append(_shorten(c, result, trial))
    best = min(choices, key=lambda plan: (_clocks(plan), sum(q.raw for q in plan)))
    return _improve(c, result, minimum, limit, best, work)


@dataclass(frozen=True)
class ClockBound:
    levels: dict[int, int]
    before: dict[int, int]
    sticky: bool
    lower: int


def clock_bound(c, result, plan, limit=None):
    """Charge mandatory setup moves at the minimum direct-reading budget.

    Each sticky target needs a distinct reset and its own known-zero
    prefix. If all targets require direct reads, pay at least the prefix
    to the first free word. No setup move can itself test a free word.
    """
    sticky = {q.word for q in plan if not q.raw}
    required = len(sticky) if limit is None else max(0, len(plan) - limit)
    require(required <= len(sticky), "Insufficient direct access")
    if not required:
        sticky.clear()
    via = result.zero if sticky else set(c.table) - result.free
    targets = sticky or result.free
    arcs = defaultdict(list)
    for s, w, _, t, _ in c.moves:
        arcs[s].append((w, t))
    queue = [c.start // 2]
    levels = {queue[0]: 0}
    before = {}
    for s in queue:
        for w, t in arcs[s]:
            if w in targets:
                before.setdefault(w, levels[s])
            if w in via and t not in levels:
                levels[t] = levels[s] + 1
                queue.append(t)
    if sticky:
        require(set(before) == sticky, "No isolating path to a sticky target")
        # At most limit distinct targets can use a direct reading.
        # Pay the cheapest remaining sticky setup costs (clock.tradeoff).
        overhead = required + sum(sorted(before.values())[:required])
    else:
        overhead = 1 + min(before.values()) if plan else 0
    return ClockBound(levels, before, bool(sticky), len(plan) + overhead)


def commands(c, plan):
    """Translate validated graph moves into fresh sampled-reset trials."""
    steps = []
    state = c.start // 2
    for q in plan:
        require(q.reset or (steps and q.raw), "A sticky target must start a fresh segment")
        if q.reset:
            steps.append(None)
            state = c.start // 2
        for i in q.path:
            s, w, _, t, drive = c.moves[i]
            require(s == state, "Disconnected recovery path")
            steps.append({"drive": drive, "word": w, "raw": False, "read": False})
            state = t
        require(q.path and steps[-1]["word"] == q.word, "Wrong recovery target")
        steps[-1]["raw" if q.raw else "read"] = True
    if len(steps) > 65536:
        raise Limit("More than 65536 clocks in the recovery test")
    return steps
