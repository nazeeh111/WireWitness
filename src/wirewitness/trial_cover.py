"""Small all-length reading certificates for cases that pairwise packing misses.

A mask names wrong alarms exposed by a single site. At a control state keep the
maximal masks possible on individual reference-low prefixes. Once the reference
fires, a discrepant sticky reading implies a discrepancy at the first rising
edge. Its direct mask therefore suffices for an upper approximation.

The search can be exponential. Bound both the proposal and the independent
replay work. If discovery overflows, keep the existing separation bound.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from .spec import integer, require
from .trial_separation import states

MAX_RIVALS = 32
MAX_MOVES = 2048
MAX_ROWS = 512
MAX_WORK = 32768


class _Full(Exception):
    """No strengthening within the optional proof budget."""


def _small(c):
    return 2 <= len(c.goals) <= MAX_RIVALS and len(c.moves) <= MAX_MOVES and c.width <= 64


def _differences(c):
    masks = dict.fromkeys(c.table, 0)
    for i, group in enumerate(c.goals):
        for word in group:
            masks[word] |= 1 << i
    return masks


def _insert(row, mask):
    """Upward extension by OR is monotone at a fixed control state."""
    if any(mask & ~m == 0 for m in row):
        return False
    row.difference_update({m for m in row if m & ~mask == 0})
    row.add(mask)
    return True


def _menu(masks, frontier):
    items = set()
    for mask in masks.values():
        _insert(items, mask)
    for row in frontier.values():
        for mask in row:
            _insert(items, mask)
    return sorted(items)


def boolean_menu(count, proof):
    """For the viewer, index the single-word faults in legal-word order."""
    direct = {i: 1 << i for i in range(count)}
    return _menu(direct, dict(enumerate(proof["frontier"])))


def _frontier(c, masks, budget):
    start = c.start // 2
    outgoing = defaultdict(set)
    for s, w, hit, t, _ in c.moves:
        if not hit:
            outgoing[s].add((t, masks[w]))
    edges = {s: sorted(arcs) for s, arcs in outgoing.items()}
    rows = {s: set() for s in states(c)}
    rows[start].add(0)
    queue = deque([(start, 0)])
    work = 0
    while queue:
        s, prior = queue.popleft()
        if prior not in rows[s]:
            continue
        budget.remaining()
        for t, extra in edges.get(s, ()):
            work += 1 + len(rows[t])
            if work > MAX_WORK:
                raise _Full
            new = prior | extra
            if _insert(rows[t], new):
                queue.append((t, new))
    return {s: sorted(row) for s, row in rows.items()}


def _layers(n, menu, bound, budget):
    """Branch on a rare remaining fault. Retain only required lower-bound rows."""
    all_bits = (1 << n) - 1
    actions = [[a for a in menu if a >> j & 1] for j in range(n)]
    order = sorted(range(n), key=lambda j: len(actions[j]))
    scores = {0: 0}
    pivots = {}

    def cost(todo):
        if todo not in scores:
            if (1 + len(pivots)) * len(menu) > MAX_WORK:
                raise _Full
            budget.remaining()
            j = pivots[todo] = next(j for j in order if todo >> j & 1)
            scores[todo] = 1 + min(cost(todo & ~a) for a in actions[j])
        return scores[todo]

    lower = cost(all_bits)
    if lower <= bound:
        return []
    layers = []
    pending = {all_bits}
    count = 0
    for k in range(lower, 1, -1):
        count += len(pending)
        if count > MAX_ROWS:
            raise _Full
        layer = [[m, pivots[m]] for m in sorted(pending)]
        layers.append(layer)
        if k > 2:
            pending = {m & ~a for m, j in layer for a in actions[j]}
    return layers[::-1]


def _room(c, frontier, menu, count):
    # Cap the products before executing any per-move, per-layer bit checks.
    transitions = sum(len(frontier[s]) for s, _, hit, _, _ in c.moves if not hit)
    bands = sum(map(len, frontier.values()))
    table = len(c.table) * (1 + (c.width if c.family == "cube" else 0))
    cost = bands + transitions + count * len(menu) + table
    return bands <= MAX_ROWS and count <= MAX_ROWS and cost * len(c.goals) <= MAX_WORK


def propose(c, bound, budget):
    if not _small(c) or bound >= len(c.goals):
        return None
    masks = _differences(c)
    try:
        frontier = _frontier(c, masks, budget)
        if sum(map(len, frontier.values())) > MAX_ROWS:
            return None
        menu = _menu(masks, frontier)
        layers = _layers(len(c.goals), menu, bound, budget)
    except _Full:
        return None
    if not layers or not _room(c, frontier, menu, sum(map(len, layers))):
        return None
    return {"frontier": list(frontier.values()), "layers": layers}


@dataclass
class Cover:
    masks: dict[int, int]
    frontier: dict[int, list[int]]
    menu: list[int]
    layers: list[dict[int, int]]

    @property
    def lower(self):
        return 1 + len(self.layers)


def decode(c, proof):
    """Read a bounded certificate. No reachability or minimum-cover search."""
    require(_small(c), "Reading cover outside the supported size")
    require(isinstance(proof, dict) and set(proof) == {"frontier", "layers"}, "Bad reading cover")
    rows, layers = proof["frontier"], proof["layers"]
    vertices = states(c)
    n = len(c.goals)
    full = (1 << n) - 1
    require(isinstance(rows, list) and len(rows) == len(vertices), "Missing prefix frontier")
    require(
        all(isinstance(row, list) for row in rows) and sum(map(len, rows)) <= MAX_ROWS,
        "Oversized prefix frontier",
    )
    frontier = dict(zip(vertices, rows, strict=True))
    for row in rows:
        for mask in row:
            integer(mask, "prefix mask", 0, full)
        require(row == sorted(set(row)), "Duplicate or unordered prefix masks")
    require(frontier[c.start // 2], "Prefix frontier omits the reset state")
    require(
        isinstance(layers, list)
        and 1 <= len(layers) < n
        and all(isinstance(row, list) and row for row in layers),
        "Invalid reading cover depth",
    )
    masks = _differences(c)
    menu = _menu(masks, frontier)
    require(_room(c, frontier, menu, sum(map(len, layers))), "Reading cover exceeds replay limits")
    levels = []
    for layer in layers:
        nodes = {}
        previous = 0
        for pair in layer:
            require(isinstance(pair, list) and len(pair) == 2, "Malformed reading cover row")
            todo = integer(pair[0], "remaining rivals", 1, full)
            require(todo > previous, "Duplicate or unordered reading cover row")
            nodes[todo] = integer(pair[1], "reading pivot", 0, n - 1)
            previous = todo
        levels.append(nodes)
    require(list(levels[-1]) == [full], "Missing full reading cover root")
    return Cover(masks, frontier, menu, levels)


def check(c, proof):
    """Check induction on low prefixes and the residual cover bound."""
    doc = decode(c, proof)
    for s, w, hit, t, _ in c.moves:
        if not hit:
            for before in doc.frontier[s]:
                need = before | doc.masks[w]
                require(
                    any(need & ~after == 0 for after in doc.frontier[t]),
                    "A low prefix escapes its frontier",
                )
    # Every pivot must be detected somewhere. Remove one site detecting
    # it. The rest must still detect every rival outside that site's mask.
    for i, layer in enumerate(doc.layers):
        for todo, pivot in layer.items():
            require(todo >> pivot & 1, "Reading pivot outside the residual")
            for mask in doc.menu:
                if mask >> pivot & 1:
                    child = todo & ~mask
                    require(
                        child and (i == 0 or child in doc.layers[i - 1]),
                        "Missing residual after a possible reading",
                    )
    return doc
