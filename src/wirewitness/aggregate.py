"""Minimize total reads over distinct feasible answer vectors at a fixed worst depth.

Each node of the lower proof names a subpopulation by a partial assignment.
A proof stores costs, not branch choices. Replay checks the inequalities for
every informative first question without running the optimizer.
"""

from .common import Limit
from .spec import integer, require

MAX_BITS = 12
MAX_NODES = 32768


def columns(width):
    """Bit i of a population means word i is present. Reading zero is its low bit."""
    if not 1 <= width <= MAX_BITS:
        raise Limit(f"Uniform averaging supports up to {MAX_BITS} readings. Omit --uniform.")
    full = (1 << (1 << width)) - 1
    return [full ^ (full // (1 + (1 << (1 << q)))) for q in range(width)]


def homogeneous(s, yes):
    return s & yes in (0, s)


def learn(root, yes, ones, cap, budget):
    """Each split pays once per surviving word plus both child bills.

    A lower bound of remaining * population + 1 means that no policy
    meets the cap. This is stronger than charging one expensive leaf.
    """
    memo, nodes = {}, []

    def solve(s, k, fixed, value):
        if homogeneous(s, yes):
            return 0
        if not k:
            return 1
        key = s, k
        if key in memo:
            return memo[key][0]
        if not len(nodes) % 128:
            budget.remaining()
        size = s.bit_count()
        best = size * k + 1
        pick = None
        seen = set()
        for q, col in enumerate(ones):
            hi = s & col
            lo = s ^ hi
            # Equal or complemented columns induce the same partition.
            if not lo or not hi or min(lo, hi) in seen:
                continue
            seen.add(min(lo, hi))
            test = 1 << q
            a = solve(lo, k - 1, fixed | test, value)
            b = solve(hi, k - 1, fixed | test, value | test)
            if a > (k - 1) * lo.bit_count() or b > (k - 1) * hi.bit_count():
                continue
            bill = size + a + b
            if bill < best:
                best, pick = bill, q
        if len(nodes) >= MAX_NODES:
            raise Limit("Too many uniform population bounds. Omit --uniform.")
        memo[key] = best, pick
        nodes.append([fixed, value, k, best])
        return best

    def build(s, k):
        if homogeneous(s, yes):
            return bool(s & yes)
        q = memo[s, k][1]
        require(q is not None, "No tree at the certified worst cost")
        hi = s & ones[q]
        return [q, build(s ^ hi, k - 1), build(hi, k - 1)]

    solve(root, cap, 0, 0)
    return build(root, cap), nodes


def verify(root, yes, ones, cap, nodes, total):
    """A policy on a mixed set can skip any leading constant questions.

    At its first split, each child must work with at most k-1 questions.
    Unreachable words have no weight. A bound for an empty or homogeneous
    set is always zero. A mixed set is infeasible at k=0.
    """
    require(isinstance(nodes, list) and len(nodes) <= MAX_NODES, "Invalid uniform proof length")
    if homogeneous(root, yes):
        require(cap == total == 0 and not nodes, "Expected a constant uniform policy")
        return
    limit = (1 << len(ones)) - 1
    lower = {}
    cited = set()

    def child(s, k):
        if homogeneous(s, yes):
            return 0
        if k == 0:
            return 1
        require((s, k) in lower, "Missing or forward uniform bound")
        cited.add((s, k))
        return lower[s, k]

    for node in nodes:
        require(isinstance(node, list) and len(node) == 4, "Malformed uniform bound")
        fixed = integer(node[0], "assigned readings", 0, limit)
        value = integer(node[1], "answer bits", 0, limit)
        k = integer(node[2], "remaining questions", 1, cap)
        require(value & ~fixed == 0 and k + fixed.bit_count() == cap, "Wrong uniform subproblem")
        s = root
        for j, col in enumerate(ones):
            if fixed >> j & 1:
                s &= col if value >> j & 1 else ~col
        require(not homogeneous(s, yes) and (s, k) not in lower, "Empty, pure or repeated bound")
        bill = integer(node[3], "uniform lower bound", 1, k * s.bit_count() + 1)
        # Unlike search, inspect each query, including duplicate partitions.
        for col in ones:
            hi, lo = s & col, s & ~col
            if not lo or not hi:
                continue
            a, b = child(lo, k - 1), child(hi, k - 1)
            if a <= (k - 1) * lo.bit_count() and b <= (k - 1) * hi.bit_count():
                require(bill <= s.bit_count() + a + b, "Unsupported total at an affordable split")
        lower[s, k] = bill
    require(lower.get((root, cap)) == total, "Lower bound misses the uniform policy cost")
    require(cited == lower.keys() - {(root, cap)}, "Unreferenced uniform proof node")


def measure(tree, s, yes, ones):
    """Independent upper check. Count one read per word reaching each branch."""
    if type(tree) is bool:
        require(s and (s & yes) == (s if tree else 0), "Wrong or unreachable uniform leaf")
        return 0
    q, low, high = tree
    left = measure(low, s & ~ones[q], yes, ones)
    right = measure(high, s & ones[q], yes, ones)
    return s.bit_count() + left + right
