"""Exact references on small simulated tables. No solver or WireWitness import.

Bit j denotes the j-th candidate in the command's menu. One row per
distinct vector of possible answers. All fees are one. When reporting an
aggregate we weight rows equally. This is not a field frequency estimate.
"""

from collections import Counter
from functools import cache
from itertools import combinations


def check(ok, why):
    if not ok:
        raise ValueError(why)


def minimum_sets(differences, width):
    """Return every smallest subset intersecting each disagreement set."""
    if 0 in differences:
        return []
    needed = []
    for diff in sorted(set(differences), key=int.bit_count):
        if not any(mask & diff == mask for mask in needed):
            needed.append(diff)
    for size in range(width + 1):
        solutions = []
        for indices in combinations(range(width), size):
            mask = sum(1 << i for i in indices)
            if all(mask & diff for diff in needed):
                solutions.append(list(indices))
        if solutions:
            return solutions
    raise ValueError("No combination, yet no collision")


def optimum(rows, target, width):
    """Direct recurrences on surviving row sets, without artificial tests.

    First minimize maximum depth. For each attainable depth cap minimize
    the target path and total path length independently. These last two
    objectives need not have a common optimizer.
    """
    check(target in rows and set(rows.values()) == {0, 1}, "Expected an undecided panel")
    keys = tuple(sorted(rows))
    root = (1 << len(keys)) - 1
    positive = sum(bool(rows[k]) << j for j, k in enumerate(keys))
    ones = [sum(bool(k & (1 << i)) << j for j, k in enumerate(keys)) for i in range(width)]
    # Delete an independent bit when either polarity gives the same table
    # with that bit removed. For uniform cost use the cheaper subtree, for
    # the incident use its own subtree. Neither increases maximum depth.
    usable = [i for i in range(width) if any(rows.get(k ^ (1 << i)) != rows[k] for k in keys)]

    def splits(s):
        for i in usable:
            high = s & ones[i]
            if high and high != s:
                yield i, s ^ high, high

    @cache
    def depth(s):
        if s & positive in (0, s):
            return 0
        return 1 + min(max(depth(a), depth(b)) for _, a, b in splits(s))

    @cache
    def here(s, cap):
        if not depth(s):
            return 0
        return 1 + min(
            here(b if target & (1 << i) else a, cap - 1)
            for i, a, b in splits(s)
            if depth(a) < cap and depth(b) < cap
        )

    @cache
    def total(s, cap):
        if not depth(s):
            return 0
        return s.bit_count() + min(
            total(a, cap - 1) + total(b, cap - 1)
            for _, a, b in splits(s)
            if depth(a) < cap and depth(b) < cap
        )

    worst = depth(root)
    points = []
    for cap in range(worst, width + 1):
        value = here(root, cap)
        if not points or value < points[-1][1]:
            points.append([cap, value])
    total_at_worst = total(root, worst)
    states = depth.cache_info().currsize
    for f in (depth, here, total):
        f.cache_clear()
    yes = [k for k in keys if rows[k]]
    no = [k for k in keys if not rows[k]]
    universal = minimum_sets({a ^ b for a in yes for b in no}, width)
    local = minimum_sets({target ^ k for k in keys if rows[k] != rows[target]}, width)
    check(len(universal[0]) >= worst and len(local[0]) == points[-1][1], "Inconsistent minima")
    return {
        "fixed": universal,
        "here": local,
        "frontier": points,
        "states": states,
        "least_total_at_minimax": total_at_worst,
    }


def performance(rows, target, width, procedure, *, all_branches=False):
    """Restrict an expert or tool to a query callback and check its entire tree."""
    incident = None
    visits = Counter()
    reached = set()
    policy = {}

    def evaluate(word, expected):
        path = []

        def read(i):
            check(type(i) is int and 0 <= i < width and all(j != i for j, _ in path), "Invalid query")
            # Earlier answers must uniquely determine the next question.
            key = tuple(path)
            check(policy.setdefault(key, i) == i, "Inconsistent next question")
            value = (word >> i) & 1
            path.append((i, value))
            return value

        prediction = procedure(read)
        check(prediction == expected, f"Wrong label for vector {word}")
        key = tuple(path)
        check(policy.setdefault(key, "stop") == "stop", "Inconsistent stop")
        reached.add(key)
        visits[len(path)] += 1
        return path

    for word, expected in rows.items():
        path = evaluate(word, expected)
        if word == target:
            incident = [list(item) for item in path]
    check(incident is not None, "Missing target")
    if all_branches:
        check(len(policy) == 2 * len(reached) - 1, "Policy contains an empty branch")
    return {
        "path": incident,
        "distribution": {str(k): v for k, v in sorted(visits.items())},
        "worst": max(visits),
        "total": sum(k * v for k, v in visits.items()),
        "leaves": len(reached),
    }


def replay(tree, rows, target, width):
    def run(read):
        node = tree
        while isinstance(node, list):
            check(len(node) == 3 and type(node[0]) is int and 0 <= node[0] < width, "Invalid node")
            node = node[1 + read(node[0])]
        check(type(node) is bool, "Invalid result")
        return node

    return performance(rows, target, width, run, all_branches=True)
