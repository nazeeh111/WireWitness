"""Learn a minimum worst-case sequence of single-bit reads for one capture.

Search operates only on the executions seen so far. A failed policy adds
a real counterexample. A lower certificate retains just the expensive
response to each affordable test on a subset of those executions.
"""

from __future__ import annotations

from functools import cache

from .common import Limit
from .logic import FALSE, TRUE, Graph, bit
from .solver import Oracle
from .spec import integer, require
from .synthesis import Detector
from .window import bits

MAX_RUNS = 512
MAX_STATES = 100000
MAX_PROOF = 8192


def partitions(rows, width):
    """Transposed bitsets give both children by intersecting a population."""

    def mask(column):
        return sum(1 << i for i, v in enumerate(column) if v)

    failures = mask(row["event"] for row in rows)
    ones = [mask(row["bits"][i] == "1" for row in rows) for i in range(width)]
    return failures, ones


def minimax(rows, prices, budget):
    """The exact recurrence on the current table. Every tested bit splits it.

    Equal or complemented columns on a population give the same two
    subproblems. Search keeps the cheaper one. The adversary must still
    address each affordable bit by its original index.
    """
    failures, ones = partitions(rows, len(prices))
    root = (1 << len(rows)) - 1
    order = sorted(range(len(prices)), key=lambda i: (prices[i], i))

    @cache
    def solve(mask):
        budget.branches += 1
        if budget.branches > MAX_STATES:
            raise Limit(f"Exceeded {MAX_STATES:,} adaptive subproblems. Offer fewer readings.")
        if budget.branches % 128 == 0:
            budget.remaining()
        if not mask & failures or not mask & ~failures:
            return 0, None
        seen = set()
        best = None
        for q in order:
            if best and prices[q] >= best[0]:
                break
            hi = mask & ones[q]
            lo = mask ^ hi
            if not hi or not lo or min(hi, lo) in seen:
                continue
            seen.add(min(hi, lo))
            # The larger population often reaches the incumbent first.
            if lo.bit_count() < hi.bit_count():
                lo, hi = hi, lo
            a, _ = solve(lo)
            if best and prices[q] + a >= best[0]:
                continue
            b, _ = solve(hi)
            cost = prices[q] + max(a, b)
            if best is None or cost < best[0]:
                best = cost, q
        require(best is not None, "A fixed solution left an inseparable sample pair")
        return best

    def policy(mask):
        _, q = solve(mask)
        if q is None:
            return bool(mask & failures)
        return [q, policy(mask & ~ones[q]), policy(mask & ones[q])]

    nodes = []
    ids = {}

    def adversary(mask):
        # Children precede parents. Multiple actions can cite the same witness.
        if mask in ids:
            return ids[mask]
        bound, _ = solve(mask)
        answers = []
        for q, price in enumerate(prices):
            hi = mask & ones[q]
            if price >= bound or not hi or hi == mask:
                continue
            lo = mask ^ hi
            # A decisive answer to one reading cannot refute a cheaper tree.
            chosen = hi if solve(hi)[0] >= bound - price else lo
            answers.append([q, int(chosen == hi), adversary(chosen)])
        if len(nodes) >= MAX_PROOF:
            raise Limit(f"Adaptive lower bound exceeds {MAX_PROOF:,} nodes. Offer fewer readings.")
        ids[mask] = len(nodes)
        nodes.append({"bound": bound, "rows": list(bits(mask)), "answers": answers})
        return ids[mask]

    try:
        tree = policy(root)
        if solve(root)[0]:
            adversary(root)
        return tree, nodes
    finally:
        solve.cache_clear()


def detector(w, tree):
    """Compile the policy into a Boolean graph and compute its path cost."""
    graph = Graph()
    count = 0

    def visit(node, asked):
        nonlocal count
        count += 1
        require(count <= 2 * MAX_RUNS - 1, "Adaptive policy is too large")
        if type(node) is bool:
            return (TRUE if node else FALSE), 0
        require(isinstance(node, list) and len(node) == 3, "Invalid read policy")
        q = integer(node[0], "reading index", 0, len(w.actions) - 1)
        require(q not in asked, "Policy asks for the same reading twice")
        lo, a = visit(node[1], asked | {q})
        hi, b = visit(node[2], asked | {q})
        key = w.actions[q].taps[0].key
        return graph.mux(graph.var(key), hi, lo), w.actions[q].cost + max(a, b)

    root, worst = visit(tree, set())
    return Detector(graph, root, "adaptive"), worst


def learn(w, static, budget):
    """Counterexample-guided minimax inference with an incremental miter."""
    rows, words = [], set()
    taps = [a.taps[0] for a in w.actions]
    prices = [a.cost for a in w.actions]
    refs = {tap.key: tap.ref for tap in taps}

    def add(model):
        values = w.graph.evaluate(model)
        word = "".join(str(int(bit(values, t.ref))) for t in taps)
        if word in words:
            return False
        if len(rows) >= MAX_RUNS:
            raise Limit(f"More than {MAX_RUNS} adaptive examples required. Reduce the read menu.")
        words.add(word)
        rows.append({"run": model, "event": bit(values, w.event), "bits": word})
        return True

    # Already paid for during the fixed optimization. These runs usually
    # provide a much sharper initial lower bound than two arbitrary samples.
    for pair in static["pairs"]:
        for side in ("bad", "clear"):
            add(pair[side])
    for label in sorted(static["samples"]):
        add(static["samples"][label])

    with Oracle(w.graph, budget) as sat:
        while True:
            budget.remaining()
            tree, nodes = minimax(rows, prices, budget)
            d, _ = detector(w, tree)
            wrong = w.graph.xor(w.event, d.composed(w.graph, refs))
            if not sat.sat([w.legal, wrong]):
                return tree, rows, nodes
            require(add(sat.model()), "Policy disagrees with an existing example")


def check_adversary(rows, prices, nodes, claim):
    """Check the finite lower-bound DAG without rerunning minimax or SAT.

    Each row's legality, output and query bits are separate native goals.
    Constant tests cannot help on that population. For every other test
    affordable below the bound, one answer forces the remaining expense.
    """
    require(isinstance(nodes, list) and len(nodes) <= MAX_PROOF, "Invalid adversary proof")
    if claim == 0:
        require(not nodes, "Unexpected positive lower bound for a constant answer")
        return
    failures, ones = partitions(rows, len(prices))
    masks, bounds, cited = [], [], set()
    for i, node in enumerate(nodes):
        require(
            isinstance(node, dict) and set(node) == {"rows", "bound", "answers"},
            "Invalid adversary node",
        )
        subset = node["rows"]
        require(
            isinstance(subset, list)
            and len(subset) <= len(rows)
            and all(type(j) is int and 0 <= j < len(rows) for j in subset)
            and subset == sorted(set(subset)),
            "Invalid sample indices",
        )
        mask = sum(1 << j for j in subset)
        require(mask & failures and mask & ~failures, "Adversary needs both outcomes")
        bound = integer(node["bound"], "adversary bound", 1, sum(prices))
        required = [j for j, cost in enumerate(prices) if cost < bound and 0 < (mask & ones[j]) < mask]
        answers = node["answers"]
        require(
            isinstance(answers, list) and len(answers) == len(required),
            "Adversary must cover every affordable informative reading",
        )
        for q, answer in zip(required, answers, strict=True):
            require(
                isinstance(answer, list)
                and len(answer) == 3
                and all(type(x) is int for x in answer)
                and answer[0] == q
                and answer[1] in (0, 1)
                and 0 <= answer[2] < i,
                "Invalid adversary answer or forward reference",
            )
            _, high, child = answer
            retained = mask & (ones[q] if high else ~ones[q])
            require(masks[child] & retained == masks[child], "Adversary changed executions")
            require(prices[q] + bounds[child] >= bound, "Insufficient child lower bound")
            cited.add(child)
        masks.append(mask)
        bounds.append(bound)
    require(bounds and bounds[-1] == claim, "Adaptive lower bound does not meet policy cost")
    require(cited == set(range(len(nodes) - 1)), "Unreferenced adversary node")
