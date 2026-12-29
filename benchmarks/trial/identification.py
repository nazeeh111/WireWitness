"""Exact small-instance reference for identifying arbitrary memoryless Boolean alarms.

A belief is the set of all possible alarm tables after some readings.
No WireWitness imports. Bits index words in a pool or table and tables in a belief.
Each query can start a fresh segment. We count all readings and the direct subset.
"""

import json
from collections import Counter
from functools import cache
from itertools import product


def check(condition, detail):
    if not condition:
        raise ValueError(detail)


def plants():
    # All two-state, three-label directed graphs, including parallel choices and loops.
    arcs = list(product(range(2), range(3), range(2)))
    for mask in range(1 << len(arcs)):
        yield 2, 3, [arc for i, arc in enumerate(arcs) if mask >> i & 1]
    # Four labels. Every state has its own outgoing word and one state has two.
    for source, targets in product(range(3), product(range(3), repeat=4)):
        yield 3, 4, [(s, i, targets[i]) for i, s in enumerate([0, 1, 2, source])]


def saturation(edges):
    """All finite prefixes from reset, modulo state and set of visited words."""
    work = [(0, 0)]
    seen = set(work)
    for state, prefix in work:
        for s, w, t in edges:
            pair = (t, prefix | (1 << w))
            if state == s and pair not in seen:
                seen.add(pair)
                work.append(pair)
    return {s for s, _ in seen}, tuple(sorted({p for _, p in seen if p}))


def accessible(edges, zeros):
    """The structural prediction uses a separate traversal with no prefix masks."""
    queue = [0]
    visible = 0
    for state in queue:
        for s, w, t in edges:
            if s != state:
                continue
            visible |= 1 << w
            if zeros >> w & 1 and t not in queue:
                queue.append(t)
    return visible


def solvers(queries):
    # Independently minimize worst-case read count and raw count. Constant tests
    # never help. A fixed solution that achieves both dominates every tradeoff.
    @cache
    def adaptive(belief):
        if belief.bit_count() == 1:
            return 0, 0
        choices = []
        for yes, raw in queries:
            left, right = belief & yes, belief & ~yes
            if left and right:
                a, b = adaptive(left), adaptive(right)
                choices.append((1 + max(a[0], b[0]), raw + max(a[1], b[1])))
        return min(x for x, _ in choices), min(y for _, y in choices)

    @cache
    def fixed(blocks):
        # Unresolved blocks are the tables sharing each answer signature.
        # Every complete fixed set separates this pair. Its tests commute,
        # so try each possible separator first, applying it to ALL blocks.
        if not blocks:
            return 0, 0, True
        first = blocks[0] & -blocks[0]
        rest = blocks[0] ^ first
        second = rest & -rest
        choices = []
        for yes, raw in queries:
            if bool(first & yes) == bool(second & yes):
                continue
            new = [p for b in blocks for p in (b & yes, b & ~yes) if p.bit_count() > 1]
            reads, direct, joint = fixed(tuple(sorted(new)))
            choices.append((reads + 1, direct + raw, joint))
        r = min(x for x, _, _ in choices)
        d = min(y for _, y, _ in choices)
        return r, d, (r, d, True) in choices

    return adaptive, fixed


def menu(n, sticky):
    # A repeated reading or a raw copy of an available sticky singleton
    # cannot improve either optimum.
    pools = sorted(set(sticky) | {1 << w for w in range(n)})
    return {p: (sum(1 << t for t in range(1 << n) if t & p), int(p not in sticky)) for p in pools}


def classify(zeros, positive):
    ones = 0
    for pool in positive:
        left = pool & ~zeros
        if not left:
            return None
        if left.bit_count() == 1:
            ones |= left
    return zeros, ones


def best_split(belief, sticky, queries, zeros, free):
    """Check whether a sticky measurement isolating one free word can do as well as any pool."""
    scores = {}
    for pool in sticky:
        yes = queries[pool][0]
        split = (belief & yes).bit_count()
        if 0 < split < belief.bit_count():
            scores[pool] = max(split, belief.bit_count() - split)
    if scores:
        isolated = [v for p, v in scores.items() if (p & ~zeros).bit_count() == 1 and p & free]
        check(isolated and min(isolated) == min(scores.values()), (belief, scores, isolated))
    return bool(scores)


def audit(n, sticky):
    """Enumerate all nonempty beliefs via both branches of every reading."""
    queries = menu(n, sticky)
    adaptive, fixed = solvers(tuple(queries.values()))
    universe = (1 << n) - 1
    initial = (1 << (1 << n)) - 1
    work = [(initial, 0, ())]
    seen = {initial}
    stats = Counter()
    predictions = {}
    for belief, zeros, positive in work:
        tables = [t for t in range(1 << n) if belief >> t & 1]
        low = high = universe
        for t in tables:
            low &= ~t
            high &= t
        check(classify(zeros, positive) == (low, high), (tables, zeros, positive))
        free = universe & ~(low | high)
        maximum = universe ^ low
        check(maximum in tables, (tables, maximum))
        for w in range(n):
            if free >> w & 1:
                check(maximum ^ (1 << w) in tables, (tables, maximum, w))
        opt = adaptive(belief)
        blocks = (belief,) if len(tables) > 1 else ()
        check(fixed(blocks) == (*opt, True), (tables, sticky, opt, fixed(blocks)))
        check(opt[0] == free.bit_count(), (tables, opt))
        key = low, free
        check(predictions.setdefault(key, opt[1]) == opt[1], (key, opt))
        splits = best_split(belief, sticky, queries, low, free)
        check(splits == (opt[0] > opt[1]), (tables, sticky, opt))
        stats["informative_sticky"] += int(splits)
        stats["solved"] += int(opt[0] == 0)
        stats["beliefs"] += 1
        stats["requires_raw"] += int(opt[1] > 0)
        stats["correlated"] += int(len(tables) < 1 << opt[0])
        for pool, (yes, _) in queries.items():
            for child, z, pos in (
                (belief & yes, zeros, (*positive, pool)),
                (belief & ~yes, zeros | pool, positive),
            ):
                check(bool(child) == (classify(z, pos) is not None), (tables, z, pos))
                if not child:
                    stats["contradictory_extensions"] += 1
                elif child not in seen:
                    seen.add(child)
                    work.append((child, z, pos))
    adaptive.cache_clear()
    fixed.cache_clear()
    return stats, predictions


def controls():
    # Only a then b. A prior high on sticky(a,b) leaves 01, 10 and 11.
    edges = [(0, 0, 1), (1, 1, 1)]
    _, pools = saturation(edges)
    q = menu(2, pools)
    adaptive, fixed = solvers(tuple(q.values()))
    positive = q[3][0]
    check(positive == 0b1110 and adaptive(positive) == (2, 1), "positive pool")
    check(fixed((positive,)) == (2, 1, True), "fixed positive pool")
    check(adaptive(q[1][0]) == (1, 1), "already high")
    check(adaptive(positive & ~q[1][0]) == (0, 0), "singleton after a low")
    check(adaptive(0b1111 & ~q[1][0]) == (1, 0), "known low opens a path")
    check(q[1][0] & ~positive == 0 and classify(3, (1,)) is None, "contradiction")

    # Outside the model, exactly one of a,b,c,d fires. Adaptivity now helps.
    _, pools = saturation([(0, 0, 1), (1, 1, 2), (2, 2, 3), (3, 3, 3)])
    adaptive, fixed = solvers(tuple(menu(4, pools).values()))
    one_hot = sum(1 << (1 << j) for j in range(4))
    check(adaptive(one_hot) == (2, 0), "one-hot adaptive")
    check(fixed((one_hot,)) == (3, 0, True), "one-hot fixed")


def main():
    controls()
    results = {2: Counter(), 3: Counter()}
    menus = {}
    for states, n, edges in plants():
        reached, sticky = saturation(edges)
        if len(reached) != states or {w for _, w, _ in edges} != set(range(n)):
            continue
        if (n, sticky) not in menus:
            menus[n, sticky] = audit(n, sticky)
            results[states]["distinct_menus"] += 1
        stats, predictions = menus[n, sticky]
        results[states].update(stats)
        results[states]["plants"] += 1
        paths = {z: accessible(edges, z) for z in range(1 << n)}
        for (zeros, free), raw in predictions.items():
            check((free & ~paths[zeros]).bit_count() == raw, (edges, zeros, free, raw))
    check(results[2]["plants"] == 3032 and results[3]["plants"] == 84, results)
    for states, summary in results.items():
        summary["menu_beliefs"] = sum(
            row["beliefs"] for (n, _), (row, _) in menus.items() if n == states + 1
        )
        check(summary["solved"] == summary["plants"] * (1 << (states + 1)), results)
    return {f"{s}_states_{s + 1}_words": result for s, result in results.items()}


if __name__ == "__main__":
    print(json.dumps(main(), sort_keys=True, indent=2))
