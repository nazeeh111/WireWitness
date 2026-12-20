"""Solve a finite one-way observation problem and emit independent lower bounds.

Each vertex is an attainable sender word. Equal receiver context and
unequal answers give a necessary edge. The coloring algorithm is untrusted.
No color search or probe search is used on replay.
"""

from __future__ import annotations

from itertools import combinations

from .common import Limit, canonical
from .logic import Graph
from .obligations import Network
from .search import minimal_edges, weighted_cover
from .spec import integer, require

MAX_SENDER_WORDS = 256
MAX_ROWS = 1024


def conflicts(rows):
    """Store a pair of indices in the sorted table for each edge, including self-loops."""
    by_context = {}
    graph = {}
    witness = {}
    for i, (x, y, e) in enumerate(rows):
        graph.setdefault(x, set())
        if len(graph) > MAX_SENDER_WORDS:
            raise Limit(f"More than {MAX_SENDER_WORDS} sender words. Narrow the channel.")
        block = by_context.setdefault(y, [])
        for other, event, j in block:
            if event != e:
                graph[x].add(other)
                graph[other].add(x)
                witness.setdefault((other, x), [j, i])
        block.append((x, e, i))
    return graph, witness


def clique(graph):
    """A weak clique only increases the work in coloring and exclusion."""
    best = []
    order = sorted(graph, key=lambda x: (-len(graph[x]), x))
    for start in order:
        if len(graph[start]) < len(best):
            break
        chosen = [start]
        common = graph[start].copy()
        for u in order:
            if u in common:
                chosen.append(u)
                common.intersection_update(graph[u])
        if len(chosen) > len(best):
            best = chosen
    return sorted(best)


def two_color(graph, *, sparse=False):
    """Return a two-coloring or a simple odd cycle in path order."""
    paths, palette = {}, {}
    for root in graph:
        if root in paths:
            continue
        paths[root], palette[root] = [root], 0
        queue = [root]
        for x in queue:
            for y in sorted(graph[x]):
                if y not in paths:
                    paths[y], palette[y] = paths[x] + [y], 1 - palette[x]
                    queue.append(y)
                elif palette[x] == palette[y]:
                    a, b = paths[x], paths[y]
                    # Same-parity neighbors of a BFS tree have equal depth.
                    i = next(i for i in range(len(a)) if a[i] != b[i])
                    return None, a[i - 1 :] + b[: i - 1 : -1], 2
        # Each connected component may swap labels independently.
        if sparse and sum(palette[x] for x in queue) * 2 > len(queue):
            for x in queue:
                palette[x] ^= 1
    return palette, [], 0


def color(graph, anchors, capacity, budget):
    """Bounded DSATUR backtracking with one representative per color permutation."""
    palette = {x: i for i, x in enumerate(anchors)}
    if len(palette) > capacity:
        return None

    def extend(used):
        if len(palette) == len(graph):
            return True
        budget.branches += 1
        if budget.branches > budget.max_nodes:
            raise Limit("Coloring reached the branch limit. No channel verdict.")
        if budget.branches % 32 == 0:
            budget.remaining()
        blocked = {
            x: {palette[t] for t in neighbors if t in palette}
            for x, neighbors in graph.items()
            if x not in palette
        }
        vertex = max(blocked, key=lambda x: (len(blocked[x]), len(graph[x]), -x))
        for k in range(min(capacity, used + 1)):
            if k not in blocked[vertex]:
                palette[vertex] = k
                if extend(max(used, k + 1)):
                    return True
                del palette[vertex]
        return False

    if not extend(len(palette)):
        return None
    remap = {}
    return {x: remap.setdefault(palette[x], len(remap)) for x in sorted(graph)}


def project(x, bits, indices):
    word = 0
    for i in indices:
        word = 2 * word + ((x >> (bits - i - 1)) & 1)
    return word


def raw_edges(witness):
    return minimal_edges(a ^ b for a, b in witness)


def decoder(rows, encoder):
    table = {}
    for x, y, event in rows:
        key = (encoder[x], y)
        require(table.setdefault(key, event) == event, "One received word demands conflicting answers")
    return [[c, y, event] for (c, y), event in sorted(table.items())]


def solve(rows, bits, budget):
    graph, witness = conflicts(rows)
    for (a, b), pair in witness.items():
        if a == b:
            return {
                "hidden": pair,
                "encoder": [],
                "decoder": [],
                "clique": [],
                "raw": None,
                "width": None,
            }
    raw_bits = weighted_cover(raw_edges(witness), [1] * bits, budget)
    raw = sorted(bits - 1 - k for k in raw_bits)
    anchors = clique(graph)
    # Both the raw projection and the number of distinct sender words
    # give upper bounds even if every individual bit is indispensable.
    lower = (len(anchors) - 1).bit_length()
    upper = min(len(raw), (len(graph) - 1).bit_length())
    for width in range(lower, upper + 1):
        palette = color(graph, anchors, 1 << width, budget)
        if palette is not None:
            return {
                "hidden": None,
                "encoder": [[x, c] for x, c in palette.items()],
                "decoder": decoder(rows, palette),
                "clique": anchors,
                "raw": raw,
                "width": width,
            }
    raise Limit("No coloring found within the known upper bound. No channel verdict.")


def question(g, root, label):
    n = Network({name: 2 for name in g.names.values()})
    (goal,) = n.lower(g, [root], {i: n.wire[name] for i, name in g.names.items()})
    return n.problem(label, goal)


def exclude_raw(witness, bits, count):
    g = Graph()
    picks = [g.var(f"send:{j}") for j in range(bits)]
    hit = g.all(g.any(t for j, t in enumerate(picks) if mask >> j & 1) for mask in raw_edges(witness))
    cheaper = g.cheaper(picks, [1] * bits, count)
    return question(g, g.land(hit, cheaper), f"No exact subset below {count} raw wires")


def exclude_narrow(graph, anchors, width):
    """Refute one fewer bit. Fix clique labels by a permutation.

    Every narrower solution pads to this width. A clique with q+1 members
    already obstructs q messages, so that case needs just one free vertex.
    Otherwise use the full incompatibility graph, including odd cycles.
    """
    q = 1 << (width - 1)
    fixed = anchors[:q]
    vertices = anchors[: q + 1] if len(anchors) > q else sorted(graph)
    if (len(vertices) - len(fixed)) * (width - 1) > 512:
        raise Limit("Color exclusion exceeds the native input limit. No width verdict.")
    labels = {x: [(k >> i) & 1 for i in range(width - 1)] for k, x in enumerate(fixed)}
    seeds = {f"color:{x}:{i}": 2 for x in vertices if x not in labels for i in range(width - 1)}
    n = Network(seeds)
    for x in vertices:
        if x not in labels:
            labels[x] = [n.wire[f"color:{x}:{i}"] for i in range(width - 1)]

    def separated(x, y):
        equal = n.all(n.inv(n.xor(a, b)) for a, b in zip(labels[x], labels[y], strict=True))
        return n.inv(equal)

    proper = n.all(separated(x, y) for x, y in combinations(vertices, 2) if y in graph[x])
    return n.problem(f"No {width - 1}-bit channel after renaming clique labels", proper)


def check(rows, bits, model):
    """Reconstruct the exact decoder and the native questions for both lower bounds."""
    graph, witness = conflicts(rows)
    hidden = model["hidden"]
    if hidden is not None:
        require(isinstance(hidden, list) and len(hidden) == 2, "Expected two hidden rows")
        i, j = (integer(k, "hidden row", 0, len(rows) - 1) for k in hidden)
        require(rows[i][:2] == rows[j][:2] and rows[i][2] != rows[j][2], "The rows do not conflict")
        require(
            model["width"] is None
            and model["raw"] is None
            and model["encoder"] == model["decoder"] == model["clique"] == [],
            "Unexpected hidden hardware",
        )
        return []
    width = integer(model["width"], "channel width", 0, min(8, bits))
    raw = model["raw"]
    require(
        isinstance(raw, list)
        and width <= len(raw) <= bits
        and all(type(i) is int and 0 <= i < bits for i in raw)
        and raw == sorted(set(raw)),
        "Invalid raw wire selection",
    )
    encoder = model["encoder"]
    require(isinstance(encoder, list) and len(encoder) == len(graph), "Incomplete sender table")
    for x, entry in zip(sorted(graph), encoder, strict=True):
        require(
            isinstance(entry, list) and len(entry) == 2 and type(entry[0]) is int and entry[0] == x,
            "Wrong sender word or order",
        )
        integer(entry[1], "code", 0, (1 << width) - 1)
    require(canonical(decoder(rows, dict(encoder))) == canonical(model["decoder"]), "Decoder mismatch")
    decoder(rows, {x: project(x, bits, raw) for x in graph})
    anchors = model["clique"]
    require(
        isinstance(anchors, list)
        and 1 <= len(anchors) <= 1 << width
        and all(type(x) is int and x in graph for x in anchors)
        and anchors == sorted(set(anchors)),
        "Invalid clique",
    )
    require(all(b in graph[a] for a, b in combinations(anchors, 2)), "Unwitnessed clique edge")
    result = []
    if raw:
        result.append(exclude_raw(witness, bits, len(raw)))
    if width:
        result.append(exclude_narrow(graph, anchors, width))
    return result
