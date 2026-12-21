"""Small exhaustive oracle for fixed-window history and delay.

Use Windows(p.moves, p.initial, p.free, p.groups, p.costs), or Windows(**table)
with those five keys. Moves are (source, word, event, target[, stimulus]).
Initial is the iterable of reset state IDs. Free and groups are reading masks.
Costs are positive and additive. Purchase bit j buys groups[j] at every clock.

The two window starts are independently reset-reachable. Every transition
consumes a clock. H and D exclude the target. The decoder sees only that
window, with no absolute time or earlier observations. No compiler imports.
"""

from collections import defaultdict

_SUFFICIENT = {"clear", "set", "exact"}


def _images(edges, states):
    """Group endpoints by projected reading, then by event bit."""
    result = defaultdict(lambda: (set(), set()))
    for s in states:
        for label, event, t in edges[s]:
            result[label][event].add(t)
    return result.values()


def _levels(edges, reachable):
    """Maximal endpoint sets of words of each length, stopping at equality."""
    current = {reachable} if reachable else set()
    while True:
        yield current
        sizes = defaultdict(set)
        for states in current:
            for clear, hit in _images(edges, states):
                image = frozenset(clear | hit)
                sizes[len(image)].add(image)
        # Advancing preserves inclusion. Every retained set still represents
        # an actual word. Dropping its first clock can only add endpoints,
        # so the downward closure decreases on a finite domain.
        after = set()
        for size in sorted(sizes, reverse=True):
            after |= {x for x in sizes[size] if not any(x < y for y in after)}
        if after == current:
            return
        current = after


def _cell(targets, futures):
    possible = 0
    alive = set().union(*futures)
    for clear, hit in targets:
        possible |= int(not clear.isdisjoint(alive)) + 2 * int(not hit.isdisjoint(alive))
        # Both outcomes must agree on one past, one current reading
        # and one future. Hidden drives on the two paths can differ.
        if clear and hit and any(not clear.isdisjoint(s) and not hit.isdisjoint(s) for s in futures):
            return "ambiguous"
    return ("empty", "clear", "set", "exact")[possible]


def _project(rows, reachable, visible):
    forward, reverse = defaultdict(list), defaultdict(list)
    for s, word, event, t in rows:
        if s in reachable:
            forward[s].append((word & visible, event, t))
            reverse[t].append((word & visible, event, s))
    # Reverse images give all starts admitting the same suffix.
    future = list(_levels(reverse, reachable))
    width = max(map(len, future))
    grid = []
    for past in _levels(forward, reachable):
        width = max(width, len(past))
        targets = {
            (frozenset(a), frozenset(b)) for states in past for a, b in _images(forward, states)
        }
        grid.append([_cell(targets, domains) for domains in future])
    return grid, width


def _natural(i):
    if type(i) is not int or i < 0:
        raise ValueError("Expected a nonnegative integer")
    return i


class Windows:
    """Enumerate every purchase. The last row and column repeat forever.

    H ranges from 0 through hcap and D from 0 through dcap. These indices
    come from stabilization, with no prescribed cutoff. Both the number
    of purchases and the sizes of the state-set families can be exponential.
    """

    def __init__(self, moves, initial, free, groups, costs):
        rows = []
        for row in moves:
            if len(row) not in (4, 5) or row[2] not in (0, 1):
                raise ValueError("Invalid move")
            s, word, event, t = row[:4]
            rows.append((s, _natural(word), int(event), t))
        free = _natural(free)
        actions = [(_natural(mask), _natural(cost)) for mask, cost in zip(groups, costs, strict=True)]
        if any(price == 0 for _, price in actions):
            raise ValueError("Group prices must be positive")
        reached = frozenset(initial)
        while True:
            added = {t for s, _, _, t in rows if s in reached} - reached
            if not added:
                break
            reached = reached | added

        self.masks = range(1 << len(actions))
        self.prices = []
        self._tables = []
        self.max_width = 0
        shared = {}
        for m in self.masks:
            visible, price = free, 0
            for j, (pins, cost) in enumerate(actions):
                if m >> j & 1:
                    visible |= pins
                    price += cost
            if visible not in shared:
                shared[visible], width = _project(rows, reached, visible)
                self.max_width = max(self.max_width, width)
            self._tables.append(shared[visible])
            self.prices.append(price)
        self.projections = len(shared)
        self.hcap = max(len(t) - 1 for t in self._tables)
        self.dcap = max(len(t[0]) - 1 for t in self._tables)

    def status(self, mask, h, d):
        """empty, ambiguous, clear/set (constant) or exact (both values)."""
        grid = self._tables[_natural(mask)]
        row = grid[min(_natural(h), len(grid) - 1)]
        return row[min(_natural(d), len(row) - 1)]

    def least(self, mask, d):
        """First sufficient H for this mask, 'hidden', or 'empty' if no target."""
        for h in range(len(self._tables[_natural(mask)])):
            if self.status(mask, h, d) in _SUFFICIENT:
                return h
        return "empty" if self.status(mask, 0, d) == "empty" else "hidden"

    def plans(self, h, d):
        """Minimum price and all optimal masks. H=None allows any finite H."""
        if h is None:
            valid = [m for m in self.masks if isinstance(self.least(m, d), int)]
        else:
            valid = [m for m in self.masks if self.status(m, h, d) in _SUFFICIENT]
        if not valid:
            empty = self.status(0, 0 if h is None else h, d) == "empty"
            return ("empty" if empty else "hidden"), []
        price = min(self.prices[m] for m in valid)
        return price, [m for m in valid if self.prices[m] == price]

    def best(self, d):
        """Minimize price, then H. Return (price, H, tied masks at that H)."""
        price, winners = self.plans(None, d)
        if not winners:
            return price, None, []
        h = min(self.least(m, d) for m in winners)
        return price, h, self.plans(h, d)[1]

    def cuts(self, h, d):
        """Minimal necessary separator masks. A zero cut means impossible."""
        if h is None:
            bad = {m for m in self.masks if self.least(m, d) == "hidden"}
        else:
            bad = {m for m in self.masks if self.status(m, h, d) == "ambiguous"}
        full = len(self.masks) - 1
        # Adding any one omitted group to a maximal failure must suffice.
        flags = [1 << j for j in range(full.bit_length())]
        return sorted(full ^ m for m in bad if not any((m | x) in bad for x in flags if not m & x))
