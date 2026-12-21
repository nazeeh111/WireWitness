"""Exact small-menu baseline with paired forward and reverse reachability.

Synchronous adaptation of Liu et al. (Automatica 124, 2021), Definition 3.1,
Theorem 1 and Remark 2, https://doi.org/10.1016/j.automatica.2020.109291 .
Use designated disagreements as in Zhang and Giua, Definition 6 and Theorem
6, https://arxiv.org/pdf/1910.13768 . The event belongs to the middle edge.
A full-window comparison starts at *any* two individually reachable states.
Every step emits a letter, including a clock where no pins are being read.
Drives may differ, dead ends are legal and an empty window is ineligible.

Windows(moves, initial, free, groups, costs) accepts rows (source, readings,
event, target[, stimulus]). Purchase bit i adds groups[i] to free on every
clock for price costs[i]. History H and delay D exclude the middle clock.
No compiler, rank peeling, antichain or optimization solver is used.
"""

from bisect import bisect_left
from collections import defaultdict, deque
from itertools import product


def _nat(n):
    if type(n) is not int or n < 0:
        raise ValueError("Expected a nonnegative integer")
    return n


def _layers(neighbors):
    """All pairs start possible. Dropping an outer letter only adds pairs."""
    live = (1 << len(neighbors)) - 1
    while True:
        yield live
        after = sum(1 << q for q, links in enumerate(neighbors) if links & live)
        if after == live:
            return
        live = after


def _table(rows, n, visible):
    # Bit (n*x+y) represents ordered pair (x,y).
    incoming, outgoing = [0] * (n * n), [0] * (n * n)
    letters = defaultdict(set)
    middle = [defaultdict(int) for _ in range(3)]
    for s, w, b, t in rows:
        letters[w & visible].add((s, b, t))
        # The two diagonal copies witness a legal window of either outcome.
        middle[b][1 << (s * n + s)] |= 1 << (t * n + t)
    for block in letters.values():
        for (s, b, t), (u, c, v) in product(block, repeat=2):
            a, z = s * n + u, t * n + v
            outgoing[a] |= 1 << z
            incoming[z] |= 1 << a
            if b != c:
                middle[2][1 << a] |= 1 << z

    # Compose the earlier matched prefix with the central edge. Intersect
    # with the independent later layer on demand, avoiding an H by D grid.
    past = []
    for live in _layers(incoming):
        images = [0, 0, 0]
        for k, edges in enumerate(middle):
            for start, ends in edges.items():
                if start & live:
                    images[k] |= ends
        past.append(tuple(images))
    return past, list(_layers(outgoing))


class Windows:
    """Exhaust purchases and share tables only for identical projections.

    hcap and dcap are fixed-point indices of the matched pair layers. Their
    last values apply forever. max_width counts pairs, including layer zero.
    The number of purchases alone can be exponential in the group count.
    """

    def __init__(self, moves, initial, free, groups, costs):
        exits = defaultdict(list)
        for move in moves:
            if len(move) not in (4, 5) or move[2] not in (0, 1):
                raise ValueError("Invalid move")
            s, w, bit, t = move[:4]
            exits[s].append((_nat(w), int(bit), t))
        todo = deque(dict.fromkeys(initial))
        ids = {s: i for i, s in enumerate(todo)}
        rows = []
        while todo:
            s = todo.popleft()
            for w, b, t in exits[s]:
                if t not in ids:
                    ids[t] = len(ids)
                    todo.append(t)
                rows.append((ids[s], w, b, ids[t]))

        self.max_width = len(ids) ** 2
        self.prices, pins = [0], [_nat(free)]
        for group, price in zip(groups, costs, strict=True):
            if not _nat(price):
                raise ValueError("Group prices must be positive")
            self.prices += [c + price for c in self.prices]
            pins += [word | _nat(group) for word in pins]
        self.masks = range(len(pins))
        shared = {mask: _table(rows, len(ids), mask) for mask in dict.fromkeys(pins)}
        self.projections = len(shared)
        self.hcap = max(len(past) - 1 for past, _ in shared.values())
        self.dcap = max(len(future) - 1 for _, future in shared.values())
        self._tables = [shared[mask] for mask in pins]

    def _split(self, mask, d):
        past, suffixes = self._tables[_nat(mask)]
        return past, suffixes[min(_nat(d), len(suffixes) - 1)]

    def status(self, mask, h, d):
        """empty, ambiguous, clear/set (constant), or exact (both values)."""
        past, suffix = self._split(mask, d)
        no, yes, conflict = past[min(_nat(h), len(past) - 1)]
        if conflict & suffix:
            return "ambiguous"
        return ("empty", "clear", "set", "exact")[bool(no & suffix) + 2 * bool(yes & suffix)]

    def least(self, mask, d):
        """Earliest adequate H, hidden if none, empty if no eligible target."""
        past, suffix = self._split(mask, d)
        # Matchable conflicts disappear monotonically. Legal windows can
        # also disappear, so test for nonemptiness at that first H.
        h = bisect_left(past, True, key=lambda r: not (r[2] & suffix))
        if h < len(past) and (past[h][0] | past[h][1]) & suffix:
            return h
        return "hidden" if (past[0][0] | past[0][1]) & suffix else "empty"

    def _outcomes(self, h, d):
        for mask in self.masks:
            if h is None:
                value = self.least(mask, d)
                yield mask, "ok" if isinstance(value, int) else value
            else:
                value = self.status(mask, h, d)
                yield mask, "hidden" if value == "ambiguous" else value

    def plans(self, h, d):
        """Price and all optimal masks. H=None accepts any finite H."""
        price, winners = None, []
        for mask, result in self._outcomes(h, d):
            if result == "empty":
                return "empty", []
            if result == "hidden":
                continue
            if price is None or self.prices[mask] < price:
                price, winners = self.prices[mask], []
            if self.prices[mask] == price:
                winners.append(mask)
        return ("hidden" if price is None else price), winners

    def best(self, d):
        """Minimum price, shortest history at that price and all tied masks."""
        price, plans = self.plans(None, d)
        lengths = [(self.least(m, d), m) for m in plans]
        h = min((i for i, _ in lengths), default=None)
        return price, h, [m for i, m in lengths if i == h]

    def cuts(self, h, d):
        """Complements of maximal failures. A zero cut rules out the full menu."""
        full = len(self.masks) - 1
        bad = {m for m, result in self._outcomes(h, d) if result == "hidden"}
        flags = [1 << j for j in range(full.bit_length())]
        return sorted(full ^ m for m in bad if all((m ^ x) not in bad for x in flags if not x & m))
