"""Untrusted suggestions for the direct detector proof.

Try a Shannon split on the currently active fan-in. A proposal carries
no semantic weight. Rattle checks the entire tree on the original graphs.
"""

from __future__ import annotations


def combined(model, selected, monitor, root):
    """Connect the read-only observation slots for scoring, without simplifying gates."""
    ports = [0, 1, *model.observed]
    for flag, group in zip(selected, model.groups, strict=True):
        if flag:
            ports.extend(group)
    n = len(model.inputs)
    graph = list(model.gates)
    for a, b in monitor:
        graph.append((ports[a], ports[b]))
        ports.append(n + len(graph) - 1)
    return n, graph, (model.event, ports[root], model.legal)


def priority(network):
    """Give native discovery a static order, treating inversions as free.

    Traverse the cone once in source order for deterministic ties. Then use
    reverse topological order to compute the nearest endpoint per input.
    """
    n, graph, roots = network
    todo = list(reversed(roots))
    depth = {}
    while todo:
        i = todo.pop()
        if i in depth:
            continue
        depth[i] = 0 if i in roots else len(graph) + 1
        if i >= n:
            a, b = graph[i - n]
            todo.extend((b, a))
    for i in range(len(graph) - 1, -1, -1):
        if i + n in depth:
            a, b = graph[i]
            cost = depth[i + n] + (a != b)
            depth[a] = min(depth[a], cost)
            depth[b] = min(depth[b], cost)
    return sorted((i for i in depth if 2 <= i < n), key=depth.get)


def propose(network, order, budget, width, *, fixed=None):
    """Attempt a small proof before committing to the direct question.

    Recompute ternary values at each branch. Each unresolved endpoint
    distributes its vote upstream, ignoring controlled gates, passing a
    unary gate's full weight, and sharing between two unknown operands.
    A signal used by many active paths accumulates their weights. Votes
    are fixed-point integers and deterministic static order breaks ties.
    """
    n, graph, (event, alarm, legal) = network
    unknown = 2
    nand = ((1, 1, 1), (1, 0, 2), (1, 2, 2))
    # Some obligations already constrain a control bit. The tree may
    # branch only on unknown inputs. Never mutate the native question.
    seeds = [0, 1] + [unknown] * (n - 2) if fixed is None else list(fixed)
    tree = []
    remaining = min(budget.max_leaves, 32_767, 8_000_000 // width)
    if remaining < 1:
        return None

    def choose():
        values = seeds.copy()
        for a, b in graph:
            values.append(nand[values[a]][values[b]])
        if not values[legal] or values[event] == values[alarm] != unknown:
            return 0
        score = [0] * len(values)
        for endpoint in (event, alarm, legal):
            if values[endpoint] == unknown:
                score[endpoint] += 1 << 32
        for i in range(len(graph) - 1, -1, -1):
            weight = score[n + i]
            if not weight:
                continue
            a, b = graph[i]
            if a == b or values[b] == 1:
                score[a] += weight
            elif values[a] == 1:
                score[b] += weight
            else:
                score[a] += weight >> 1
                score[b] += weight >> 1
        return max((k for k in order if seeds[k] == unknown), key=score.__getitem__, default=None)

    def visit():
        nonlocal remaining
        if not remaining:
            return False
        remaining -= 1
        if remaining % 64 == 0:
            budget.remaining()
        k = choose()
        if k is None:
            return False
        if k == 0:
            tree.append(0)
            return True
        tree.extend((1, k))
        for bit in (0, 1):
            seeds[k] = bit
            if not visit():
                return False
        seeds[k] = unknown
        return True

    return tree if visit() else None
