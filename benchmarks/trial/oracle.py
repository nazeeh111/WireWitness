"""Shortest identifying drive by direct elimination of rival truth tables."""

from functools import cached_property
from heapq import heappop, heappush
from itertools import product


def rivals(words, reference, width, family):
    """A bit position indexes a legal word in increasing order."""
    if family == "boolean":
        return [f for f in range(1 << len(words)) if f != reference]
    if width > 8 or family != "cube":
        raise ValueError("Conjunction reference limited to eight pins")
    tables = {0}
    for literals in product((0, 1, None), repeat=width):
        mask = 0
        for j, w in enumerate(words):
            if all(x is None or (w >> i) & 1 == x for i, x in enumerate(literals)):
                mask |= 1 << j
        tables.add(mask)
    tables.remove(reference)
    return sorted(tables)


class Machine:
    def __init__(self, start, moves, width, family):
        labels = {}
        self.graph = {s: {} for s, _, _, _, _ in moves}
        self.start = start
        for s, w, y, t, u in moves:
            if labels.setdefault(w, y) != y or u in self.graph[s]:
                raise ValueError("Commands or alarms are ambiguous")
            self.graph[s][u] = w, y, t
        seen = {start}
        pending = [start]
        while pending:
            for w, y, t in self.graph[pending.pop()].values():
                if t not in seen:
                    seen.add(t)
                    pending.append(t)
        if seen != set(self.graph):
            raise ValueError("Unreachable entries in the control graph")
        self.words = sorted(labels)
        self.ones = sorted(w for w, y in labels.items() if y)
        self.index = {w: j for j, w in enumerate(self.words)}
        self.ref = sum(labels[w] << i for w, i in self.index.items())
        self.width = width
        self.family = family
        if family == "boolean" and len(self.words) > 16:
            raise ValueError("Truth-table reference limited to 16 legal words")
        if family == "boolean" and len(self.words) > 10:
            # Solve a necessary subfamily for a lower bound. Check every
            # candidate returned by search against the full family below.
            self.search = [self.ref ^ (1 << j) for j in range(len(labels))]
        else:
            self.search = self.rivals

    @cached_property
    def rivals(self):
        # In the relaxed search, enumerating all tables belongs to replay.
        return rivals(self.words, self.ref, self.width, self.family)

    def tape(self, route):
        if not route or route[0] != (None, False, False):
            raise ValueError("Missing initial clear")
        tape = []
        state = self.start
        for u, raw, read in route:
            if u is None:
                if raw or read:
                    raise ValueError("Reading on a clear")
                state = self.start
                tape.append(None)
            else:
                w, _, state = self.graph[state][u]
                tape.append((self.index[w], raw, read))
        return tape

    def survivors(self, route):
        tape = self.tape(route)

        def observed(f):
            result = sticky = 0
            for row in tape:
                if row is None:
                    sticky = 0
                else:
                    bit, raw, read = row
                    y = (f >> bit) & 1
                    sticky |= y
                    if raw:
                        result = 2 * result + y
                    if read:
                        result = 2 * result + sticky
            return result

        reference = observed(self.ref)
        return sum(observed(f) == reference for f in self.rivals)

    def hidden(self, f):
        """Can a different table agree after every prefix, including repeated words?"""
        pending = [(self.start, 0)]
        reached = set(pending)
        while pending:
            s, old = pending.pop()
            for w, y, dest in self.graph[s].values():
                other = (f >> self.index[w]) & 1
                if (old | other) != (old | y):
                    return False
                step = dest, old | y
                if step not in reached:
                    reached.add(step)
                    pending.append(step)
        return True

    def shortest(self, sticky):
        """Dijkstra, lexicographic cost (direct readings, clocks).

        With sticky, observe every post-edge level for free. Without it,
        only paid pre-edge readings provide information.
        """
        # Every rival still alive has agreed with each observed sticky
        # level so far. A direct-only run does not need the latch state.
        good = {}
        for j, w in enumerate(self.words):
            y = (self.ref >> j) & 1
            for old, raw in product((0, 1), repeat=2):
                same = 0
                for i, f in enumerate(self.search):
                    b = (f >> j) & 1
                    if (not raw or b == y) and (not sticky or (old | b) == (old | y)):
                        same |= 1 << i
                good[old, w, raw] = same
        # Commands with identical effects are interchangeable during search.
        arcs = {
            s: list({effect: u for u, effect in edges.items()}.items())
            for s, edges in self.graph.items()
        }
        start = (self.start, 0, (1 << len(self.search)) - 1)
        queue = [(0, 1, start)]
        best = {start: (0, 1)}
        parent = {start: None}
        expanded = 0

        def visit(node, nxt, cmd, read):
            paid, length = best[node]
            cost = paid + read, length + 1
            if nxt not in best or cost < best[nxt]:
                best[nxt] = cost
                parent[nxt] = node, cmd, read
                heappush(queue, (*cost, nxt))
                if len(best) > 380000:
                    raise ValueError("Reference exceeded 380,000 states")

        while queue:
            paid, length, node = heappop(queue)
            if best[node] != (paid, length):
                continue
            state, old, alive = node
            expanded += 1
            if not alive:
                route = []
                while node != start:
                    node, u, raw = parent[node]
                    route.append((u, raw, sticky and u is not None))
                route.append((None, False, False))
                route.reverse()
                return (paid, length), route, expanded

            visit(node, (self.start, 0, alive), None, False)
            for (w, y, t), u in arcs[state]:
                now = old | y if sticky else 0
                free = alive & good[old, w, 0]
                visit(node, (t, now, free), u, False)
                direct = alive & good[old, w, 1]
                if direct != free:
                    visit(node, (t, now, direct), u, True)
        raise ValueError("No identifying drive")
