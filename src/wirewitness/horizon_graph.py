"""Exact cost against every fixed reporting delay.

A matched pair of complete histories can rule out a purchase for many
different delays. Its cut changes only when a probe first separates them
or when the common suffix runs out. A matched loop never runs out.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import product

from . import packing
from .causal import MAX_ARCS, MAX_PAIRS, direct
from .common import Limit
from .horizon_witness import history_depth
from .plant import last_sample
from .search import minimal_edges, weighted_cover
from .spec import require


def peel(edges, inverse):
    """Ranks are one plus the maximum run length. Survivors reach cycles."""
    left = {q: len(out) for q, out in edges.items()}
    todo = deque(q for q in edges if not left[q])
    ranks = {}
    while todo:
        q = todo.popleft()
        ranks[q] = 1 + max((ranks[c] for c in edges[q]), default=0)
        for a in inverse[q]:
            left[a] -= 1
            if not left[a]:
                todo.append(a)
    return ranks


def walk(edges, rank, pair, stop=None):
    """Return a longest matched path, truncating at a requested depth or one lap."""
    path, visited = [], {}
    while pair not in visited and edges[pair] and len(path) != stop:
        visited[pair] = len(path)
        wanted = max(0, rank(pair) - 1)
        nxt = next(q for q in edges[pair] if rank(q) == wanted)
        path.append((pair, nxt))
        pair = nxt
    return path, visited.get(pair)


def obstruction(p, path, mark_edge, future, cycle):
    mark = len(path)
    path.append(mark_edge)
    path.extend(future)
    if not p.moves[path[mark][0]][2]:
        path = [(j, i) for i, j in path]
    return {
        "bad": [x for x, y in path],
        "clear": [y for x, y in path],
        "mark": mark,
        "loop": None if cycle is None else mark + 1 + cycle,
    }


def depths(edges, inverse):
    """One plus the maximum run length, with zero for every pumpable pair."""
    left = list(map(len, edges))
    rank = [0] * len(edges)
    queue = [q for q, count in enumerate(left) if not count]
    for q in queue:
        rank[q] = 1
    # FIFO processes ranks in ascending order. The last edge consumed
    # attains the maximum, even if the same pair occurs more than once.
    for q in queue:
        for a in inverse[q]:
            left[a] -= 1
            if not left[a]:
                rank[a] = rank[q] + 1
                queue.append(a)
    return rank


def sliding(p, mask, budget, lookback, stretch):
    """Every ordered pair is eligible at window start. Encode (a,b) as a*n+b."""
    n = len(p.states)
    size = n * n
    counts = defaultdict(int)
    groups = [{} for _ in range(n)]
    for i, (a, word, event, t, _) in enumerate(p.moves):
        counts[word & mask] += 1
        # Keep the first concrete move of each projected effect.
        groups[a].setdefault(word & mask, {}).setdefault((t, event), i)
    if sum(x * x for x in counts.values()) > MAX_ARCS:
        raise Limit("Too many matched move pairs for the delay analysis")
    edges = [[] for _ in range(size)]
    reverse = [[] for _ in range(size)]
    marked = []
    for a, left in enumerate(groups):
        budget.remaining()
        for b, right in enumerate(groups):
            q = a * n + b
            for word, xs in left.items():
                if ys := right.get(word):
                    for c, hit in xs:
                        base = c * n
                        for d, event in ys:
                            v = base + d
                            edges[q].append(v)
                            reverse[v].append(q)
                            if hit != event:
                                marked.append((q, v))

    def move(q, v, mark=False):
        # Only a witness needs concrete moves. An ordinary edge with the
        # same endpoints might have equal event bits at the marked step.
        a, b = divmod(q, n)
        c, d = divmod(v, n)
        return next(
            (x, y)
            for word, xs in groups[a].items()
            for (t, h), x in xs.items()
            if t == c
            for (u, k), y in groups[b].get(word, {}).items()
            if u == d and (not mark or h != k)
        )

    past = depths(reverse, edges)
    ranks = depths(edges, reverse)
    budget.remaining()
    cap = size if lookback == "finite" else lookback
    worst = None
    delay = 0
    for s, t in marked:
        if not past[s] or past[s] > cap:
            if not ranks[t]:
                worst, delay = (s, t), None
                break
            if ranks[t] > delay:
                worst, delay = (s, t), ranks[t]
    pair = None
    if worst:
        s, t = worst
        stop = None if stretch or lookback == "finite" else lookback
        before, cycle = walk(reverse, past.__getitem__, s, stop)
        path = [move(q, v) for v, q in reversed(before)]
        entry = None if cycle is None else len(path) - cycle
        after, cycle = walk(edges, ranks.__getitem__, t)
        pair = obstruction(p, path, move(s, t, True), [move(q, v) for q, v in after], cycle)
        pair["past_loop_end"] = entry
    if delay is None:
        return None, None, pair
    threshold = max((past[q] for q, v in marked if not ranks[v] or ranks[v] > delay), default=0)
    front, back = [], []
    for q, rank in enumerate(ranks):
        a, b = divmod(q, n)
        if 0 < past[q] <= threshold:
            back.append([a, b, past[q]])
        else:
            front.append([a, b, rank if rank <= delay else 0])
    return delay, {"past": back, "future": front}, pair


def analyze(p, mask, budget, *, lookback=None, stretch=False):
    """Rank the matched product in both directions when the past is bounded.

    A fixed window can start in any pair of reachable states. A marked edge
    survives H prior and D later samples precisely when its source admits H
    predecessor steps and its target admits D successor steps. There is no
    requirement on the other event bits. For a continuously running monitor,
    restrict the forward product to pairs reachable together from reset.
    """
    budget.remaining()
    if direct(p, (row[1] & mask for row in p.moves)) is not None:
        return 0, "direct", None
    if lookback is not None:
        return sliding(p, mask, budget, lookback, stretch)
    groups = defaultdict(lambda: defaultdict(list))
    for i, (a, word, _, _, _) in enumerate(p.moves):
        groups[a][word & mask].append(i)
    parent = dict.fromkeys(product(p.initial, repeat=2))
    todo = deque(parent)
    seeds = {}
    edges = {}
    reverse = defaultdict(dict)
    arcs = 0
    while todo:
        budget.remaining()
        source = a, b = todo.popleft()
        edges[source] = out = {}
        for sym, xs in groups[a].items():
            ys = groups[b].get(sym, ())
            arcs += len(xs) * len(ys)
            if arcs > MAX_ARCS:
                raise Limit("Too many matched move pairs for the delay analysis")
            for x, y in product(xs, ys):
                left, right = p.moves[x], p.moves[y]
                target = left[3], right[3]
                if left[2] != right[2]:
                    seeds.setdefault((source, target), (source, (x, y), target))
                if target in out:
                    continue
                out[target] = x, y
                reverse[target][source] = x, y
                if target not in parent:
                    parent[target] = source, (x, y)
                    todo.append(target)

    ranks = peel(edges, reverse)
    worst = max(seeds.values(), key=lambda s: ranks.get(s[2], len(edges) + 1), default=None)
    pair = None
    delay = 0
    if worst:
        source, edge, target = worst
        path = []
        while parent[source] is not None:
            source, label = parent[source]
            path.append(label)
        after, cycle = walk(edges, lambda q: ranks.get(q, 0), target)
        pair = obstruction(p, path[::-1], edge, [edges[q][v] for q, v in after], cycle)
        if target not in ranks:
            return None, None, pair
        delay = ranks[target]
    front = []
    for a, b in sorted(edges):
        n = ranks.get((a, b), 0)
        front.append([a, b, n if n <= delay else 0])
    return delay, front, pair


@dataclass
class Cut:
    """When does a purchase first separate the runs on either side?

    A finite arm expires once the requested interval extends beyond it.
    A closed arm can repeat without introducing any other difference.
    """

    row: dict
    expires: int | None
    first: dict[int, int]
    previous: dict[int, int]

    @classmethod
    def read(cls, p, row):
        mark = row["mark"]
        first, previous = {}, {}
        for i, (x, y) in enumerate(zip(row["bad"], row["clear"], strict=True)):
            changed = p.moves[x][1] ^ p.moves[y][1]
            require(not changed & p.free, "Free observations disagree in a delay witness")
            if changed:
                for j, mask in enumerate(p.groups):
                    if mask & changed:
                        if i < mark:
                            previous[j] = mark - i
                        else:
                            first.setdefault(j, i - mark)
        expires = len(row["bad"]) - mark if row["loop"] is None else None
        return cls(row, expires, first, previous)

    def edge(self, delay, history=None):
        if self.expires is not None and (delay is None or delay >= self.expires):
            return None
        any_past = history in (None, "finite")
        if self.row.get("past_loop_end", False) is None and (any_past or history > self.row["mark"]):
            return None
        before = sum(1 << j for j, h in self.previous.items() if any_past or h <= history)
        return before | sum(1 << j for j, t in self.first.items() if delay is None or t <= delay)


def cheaper_at(cuts, start, price, solve, history):
    """Binary search actual changes in the relaxed lower bound, skipping gaps."""
    if price == 0:
        return None
    times = sorted(
        {
            d
            for cut in cuts
            if cut.edge(start, history) is not None
            for d in (*cut.first.values(), cut.expires)
            if d is not None and d > start
        }
    )
    lo, hi = 0, len(times)
    while lo < hi:
        mid = (lo + hi) // 2
        _, cost = solve(times[mid], history)
        if cost is not None and (price is None or cost < price):
            hi = mid
        else:
            lo = mid + 1
    return times[lo] if lo < len(times) else None


def lower(cuts, prices, end, cost, history):
    """Retain only evidence used at the least restrictive end of an interval."""
    by_edge = {edge: i for i, cut in enumerate(cuts) if (edge := cut.edge(end, history)) is not None}
    if cost is None:
        return [by_edge[0]], None
    if cost == 0:
        return [], None
    edges = minimal_edges(by_edge)
    pairs = [by_edge[e] for e in edges]
    rows = [[j for j in range(len(prices)) if e >> j & 1] for e in edges]
    charges = packing.suggest(prices, rows, cost)
    if charges:
        pairs = [pairs[j] for j, _ in charges]
        charges = [[i, amount] for i, (_, amount) in enumerate(charges)]
    return pairs, charges


def discover(p, budget, *, stats=None, lookback=None):
    """Price first, then minimize warm-up among the cheapest purchases.

    The only work shared between the searches is a pool of concrete
    conflicts. Every use clips the two arms afresh for its own H and D.
    Neither the discovery order nor jumps are trusted during replay.
    """
    cuts = []
    products = covers = 0
    last = last_sample(p) if lookback == "finite" else None
    terminal = last is not None

    def available(delay):
        return last - delay if terminal else lookback

    def solve(delay, history):
        nonlocal covers
        budget.remaining()
        covers += 1
        edges = [e for cut in cuts if (e := cut.edge(delay, history)) is not None]
        plan = weighted_cover(edges, p.costs, budget)
        return plan, None if plan is None else sum(p.costs[j] for j in plan)

    def attempt(selected, delay, history, *, stretch=False):
        nonlocal products
        products += 1
        bound, table, witness = analyze(p, p.mask(selected), budget, lookback=history, stretch=stretch)
        if bound is None or bound > delay:
            if len(cuts) >= MAX_PAIRS:
                raise Limit("Too many independent conflicts on the delay frontier")
            cuts.append(Cut.read(p, witness))
            return None
        return {"start": delay, "selected": selected, "ranks": table}

    plans = []
    delay = 0
    while delay is not None:
        selected, price = solve(delay, available(delay))
        # With fixed eligibility the preceding purchase still works.
        # A matching lower bound therefore certifies another interval.
        if terminal or not plans or plans[-1][1] != price:
            band = {"start": delay, "selected": None, "ranks": None}
            if selected is not None:
                band = attempt(selected, delay, available(delay))
                if band is None:
                    continue
            plans.append((band, price))
        if terminal:
            # The longest eligible past shrinks with the delay. Prices can
            # rise, so every deadline needs its own proof.
            delay = delay + 1 if delay < last else None
        else:
            delay = cheaper_at(cuts, delay, price, solve, lookback)

    def shortest(first, price, end):
        """Sweep one price plateau. A proposal either works or adds a cut."""
        result = [first]
        delay = first["start"]
        while (cap := history_depth(result[-1]["ranks"])) > 0:
            # A relaxed cover can only get cheaper with longer history.
            # The current purchase already attains this price at cap.
            lo, hi = 0, cap
            while lo < hi:
                mid = (lo + hi) // 2
                _, cost = solve(delay, mid)
                if cost is not None and cost <= price:
                    hi = mid
                else:
                    lo = mid + 1
            if lo < cap:
                selected, _ = solve(delay, lo)
                new = attempt(selected, delay, lo, stretch=True)
                if new is None:
                    continue
                require(history_depth(new["ranks"]) == lo, "Inconsistent history bounds")
                if result[-1]["start"] == delay:
                    result.pop()
                result.append(new)
                if lo == 0:
                    break
            if delay == end:
                break
            # The same plan works until a shorter past might suffice at
            # this price. New cuts can rule out an optimistic jump.
            h = lo - 1
            delay = cheaper_at(cuts, delay, price + 1, solve, h)
            if delay is None or end is not None and delay > end:
                break
        return result

    bands = []
    used = {}

    def payment(end, price, history):
        refs, charges = lower(cuts, p.costs, end, price, history)
        return {"pairs": [used.setdefault(k, len(used)) for k in refs], "charges": charges}

    for i, (band, price) in enumerate(plans):
        end = plans[i + 1][0]["start"] - 1 if i + 1 < len(plans) else None
        if terminal:
            end = band["start"]
        refined = shortest(band, price, end) if lookback == "finite" and price is not None else [band]
        for j, part in enumerate(refined):
            right = refined[j + 1]["start"] - 1 if j + 1 < len(refined) else end
            part.update(payment(right, price, available(right)))
            if lookback == "finite" and (depth := history_depth(part["ranks"])):
                _, minimum = solve(right, depth - 1)
                require(minimum is None or minimum > price, "Unconfirmed minimum history")
                claim = None if minimum is None else price + 1
                part["shorter"] = {"hidden": minimum is None, **payment(right, claim, depth - 1)}
            bands.append(part)
    if stats is not None:
        stats.update(products=products, covers=covers, learned=len(cuts))
    return {"witnesses": [cuts[k].row for k in used], "bands": bands}
