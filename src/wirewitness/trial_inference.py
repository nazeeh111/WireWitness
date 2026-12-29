"""Consequences of partial readings of a fixed, memoryless Boolean alarm.

A low OR forbids every word in its support. In the largest surviving
truth table all other words are high. Clear each of those words alone.
The ones we cannot clear are exactly the remaining singleton clauses.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .common import Limit
from .spec import integer, require

MAX_ACTIVE_CLAUSES = 12
MAX_SITES = 4096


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
    path: tuple[int, ...]  # ordinary move indices from reset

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


def recovery(c, result, low):
    """One isolating reading per free word. A fresh reset starts each test.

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
    return reachable, plan


def commands(c, plan):
    """Translate validated graph moves into fresh sampled-reset trials."""
    steps = []
    for q in plan:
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
