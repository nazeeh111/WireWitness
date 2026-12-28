"""Which alarm errors can ever change the sticky output?

A move of the plant is (source, pin word, event, target, input drive).
Fixed, reliable sticky logic is cleared on a shared sampled reset. The
candidate alarm has no hidden state and no path back to the plant.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from .common import Limit
from .spec import integer, require

MAX_WORDS = 256
MAX_CLOCKS = 65536


def differences(width, table, family):
    """Minimal nonempty differences of any competitor from the reference.

    Each set is itself realizable by one wrong classifier. Thus a complete
    suite must hit every set, including on a correlated legal domain.
    """
    if family == "boolean":
        return [(w,) for w in sorted(table)]
    require(family == "cube", "Choose the boolean or cube alarm family")
    positive = {w for w, y in table.items() if y}
    if not positive:
        # A minterm can single out any one legal word.
        return [(w,) for w in sorted(table)]
    first = min(positive)
    free = 0
    for w in positive:
        free |= first ^ w
    groups = defaultdict(list)
    for w in sorted(set(table) - positive):
        mask = (first ^ w) & ~free
        require(mask, "Reference is not a signed conjunction on legal words. Use --family boolean.")
        groups[mask].append(w)
    # Missing one minimal negative mask permits relaxing just its literals.
    goals = {tuple(v) for m, v in groups.items() if not any(j != m and j & m == j for j in groups)}
    # An extra literal can remove precisely the positives that refute it.
    # Include the constant-false competitor even for a zero-width bus.
    cols = {tuple(sorted(positive))}
    for j in range(width):
        if free >> j & 1:
            for b in (0, 1):
                cols.add(tuple(sorted(w for w in positive if (w >> j) & 1 == b)))
    minimal = {
        c for c in cols if not any(len(other) < len(c) and set(other) <= set(c) for other in cols)
    }
    return sorted(goals | minimal)


@dataclass(frozen=True)
class Arc:
    source: int
    target: int
    move: int
    hits: tuple[int, ...]
    raw: bool = False


class Campaign:
    def __init__(self, width, initial, moves, family):
        require(
            len(initial) == 1, "A deterministic drive needs one reset image on the active control bits"
        )
        (root,) = initial
        self.width = width
        self.start = 2 * root
        self.moves = moves
        self.family = family
        self.table = {}
        out = defaultdict(list)
        for i, (s, w, y, _, _) in enumerate(moves):
            require(
                self.table.setdefault(w, y) == y,
                "The event depends on more than the current monitor inputs",
            )
            out[s].append(i)
        if len(self.table) > MAX_WORDS:
            raise Limit(f"More than {MAX_WORDS} legal pin words. Narrow the alarm inputs.")
        self.goals = differences(width, self.table, family)
        # Any outgoing word here is visible including one that raises the
        # alarm. An alarm-free prefix can be observed with one final low.
        self.quiet = {root}
        queue = deque([root])
        while queue:
            for i in out[queue.popleft()]:
                _, _, alarm, target, _ = moves[i]
                if not alarm and target not in self.quiet:
                    self.quiet.add(target)
                    queue.append(target)
        visible = {w for s, w, _, _, _ in moves if s in self.quiet}
        self.blind = sorted(set(self.table) - visible)
        self.missing = [i for i, g in enumerate(self.goals) if visible.isdisjoint(g)]
        self.raw_words = {w for i in self.missing for w in self.goals[i]}
        self.arcs = defaultdict(list)
        # Low bit is the reference sticky level after the previous edge.
        # When a positive exists, some run must include a first rise or the
        # constant-false alarm can mimic every reading. Price that obligation
        # separately. It can force a long prefix before a hidden positive.
        self.required = len(self.goals) + int(any(self.table.values()))
        labels = defaultdict(list)
        for k, group in enumerate(self.goals):
            for w in group:
                labels[w].append(k)
        queue = deque([self.start])
        reached = {self.start}
        while queue:
            a = queue.popleft()
            s, high = divmod(a, 2)
            self.arcs[a].append(Arc(a, self.start, -1, ()))
            for j in out[s]:
                _, w, y, t, _ = moves[j]
                b = 2 * t + (high | y)
                if b not in reached:
                    reached.add(b)
                    queue.append(b)
                hits = () if high else tuple(labels[w])
                if y and not high:
                    hits += (len(self.goals),)
                self.arcs[a].append(Arc(a, b, j, hits))
                if high and labels[w]:
                    self.arcs[a].append(Arc(a, b, j, tuple(labels[w]), True))
        self.nodes = sorted(reached)
        require(set(out) <= {v // 2 for v in reached}, "The table contains unreachable moves")

    def clocks(self, prices, h, weight, raw, *, scale=1):
        """Check a local inequality on every legal step, including resets."""
        require(
            isinstance(prices, list)
            and len(prices) == self.required
            and isinstance(h, list)
            and len(h) == len(self.nodes),
            "Wrong clock certificate sizes",
        )
        integer(scale, "clock scale", 1, 128)
        require(scale == 1 or weight in (0, 1), "Invalid direct debit for scaled clock prices")
        for v in prices + h + [weight]:
            integer(v, "clock credit", 0, MAX_CLOCKS)
        value = dict(zip(self.nodes, h, strict=True))
        for s in self.nodes:
            for edge in self.arcs[s]:
                fee = sum(prices[j] for j in edge.hits)
                require(
                    fee + value[edge.target] <= scale + value[s] + weight * edge.raw,
                    "Invalid clock potential on a legal step",
                )
        units = sum(prices) - value[self.start] - weight * raw
        require(units >= 0, "Inconsistent clock price and starting credit")
        return 1 + (units + scale - 1) // scale

    def corrections(self, base, rows, cap):
        """Rebuild the finite neighborhood of every strengthened lower bound."""
        require(isinstance(rows, list) and len(rows) <= 512, "Too many clock corrections")
        raised = {}
        full = (1 << self.required) - 1
        start = self.start, full, 0
        for row in rows:
            require(isinstance(row, list) and len(row) == 4, "Bad clock correction")
            s, remaining, raw, value = row
            require(type(s) is int and s in self.arcs, "No such campaign state")
            integer(remaining, "outstanding test obligations", 1, full)
            integer(raw, "used raw samples", 0, cap)
            key = s, remaining, raw
            require(key not in raised, "Duplicate clock correction")
            raised[key] = integer(value, "lifted clock bound", 1, MAX_CLOCKS)
        require(not raised or start in raised, "Missing initial clock correction")
        require(sum(len(self.arcs[s]) for s, _, _ in raised) <= 2048, "Too many correction edges")
        return raised, raised.get(start, base - 1) + 1

    def successors(self, key, cap):
        s, remaining, raw = key
        for a in self.arcs[s]:
            used = raw + int(a.raw)
            if used <= cap:
                yield a.target, remaining & ~sum(1 << i for i in a.hits), used

    def play(self, path):
        """Reconstruct all pre-edge inputs, read positions and expected outputs."""
        require(
            isinstance(path, list) and 1 <= len(path) <= MAX_CLOCKS and path[0] == [-1, 0],
            "Drive must begin with a sampled reset",
        )
        state = self.start
        covered = set()
        steps = []
        low = None
        for token in path:
            require(isinstance(token, list) and len(token) == 2, "Invalid drive step")
            j = integer(token[0], "transition", -1, len(self.moves) - 1)
            raw = integer(token[1], "raw read", 0, 1)
            edge = next((a for a in self.arcs[state] if a.move == j and a.raw == raw), None)
            require(edge is not None, "Illegal command or raw sampling site")
            covered.update(edge.hits)
            state = edge.target
            if j == -1:
                steps.append(None)
                low = None
                continue
            _, w, y, _, drive = self.moves[j]
            step = {
                "drive": drive,
                "word": w,
                "alarm": y,
                "sticky": state & 1,
                "raw": bool(raw),
                "read": False,
            }
            steps.append(step)
            if not edge.source & 1:
                if y:
                    step["read"] = True
                else:
                    if low is not None:
                        low["read"] = False
                    low = step
                    step["read"] = True
        require(covered == set(range(self.required)), "The drive misses a realizable alarm error")
        return steps
