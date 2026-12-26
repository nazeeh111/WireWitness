"""Select redundant tap groups and certify each break in their price curve.

For a capacity U, a reporter must have E+1 distinct selected ages in
[D-floor(log2 U), D]. Otherwise permanently erase up to E useful ages
and apply the ordinary latency bound. The converse needs only the latest
E+1 timely ages and a single bank of bits, without stored validity masks.
See theory/erasures and theory/coverage.
"""

from __future__ import annotations

from .allocation import MAX_POINTS, Point
from .allocation_cuts import Cut
from .common import Limit
from .coverage import Window, age_mask, arrange
from .coverage_matrix import verify
from .matrix import MAX_WORK
from .obligations import indices
from .pipeline_rtl import ErasureRTL
from .spec import require


class Market:
    """Purchase groups can overlap. Each age has one validity channel."""

    def __init__(self, line, time, erasures, free, groups):
        self.line = line
        self.time = time
        self.need = erasures + 1
        self.free = free
        self.groups = groups
        self.costs = [a.cost for a in line.w.actions]
        self.base = age_mask(line.ages, free)
        self.actions = [age_mask(line.ages, g) for g in groups]
        self.order = None

    def window(self, lo):
        return Window(
            lo, self.time.delay, self.need, self.base, self.actions, self.costs, order=self.order
        )

    def available(self, buy):
        return sorted(set(self.free).union(*(self.groups[j] for j in buy)))

    def timely(self, buy):
        # Each age occurs at most once. Choose the first label in menu order.
        by_age = {}
        for j in self.available(buy):
            age = self.line.ages[j]
            if age <= self.time.delay:
                by_age.setdefault(age, j)
        return sorted(by_age.items())

    def search(self, budget):
        """Expand the allowed interval until no purchase is necessary."""
        plans = []
        best = None
        taps = self.timely(range(len(self.groups)))
        for a, _ in reversed(taps):
            budget.remaining()
            answer = self.window(a).minimum(budget)
            if answer is None:
                continue
            cost, buy, _ = answer
            if best is None or cost < best:
                plans.append({"selected": list(buy)})
                best = cost
                if not best:
                    break
                if len(plans) > MAX_POINTS:
                    raise Limit("Too many redundant implementations. Narrow the menu.")
        return plans

    def _point(self, buy):
        support = self.timely(buy)[-self.need :]
        require(len(support) == self.need, "Insufficient distinct ages for this erasure budget")
        ages, pins = zip(*support, strict=True)
        reader = ErasureRTL(self.line.w, pins, ages=ages, delay=self.time.delay, prior=self.time.prior)
        return Point(reader, 1 << reader.bits, sum(self.costs[j] for j in buy), buy)

    def _rule(self, n, price, example):
        """Give one concrete cheaper purchase and the fixed erasures that defeat it."""
        lo = 0 if n is None else self.time.delay - (n.bit_length() - 2)
        selected = self.available(example)
        lost = sorted(
            {self.line.ages[i] for i in selected if lo <= self.line.ages[i] <= self.time.delay}
        )
        require(len(lost) < self.need, "Invalid erasure counterexample")
        relevant = tuple(
            i
            for i, ages in enumerate(self.actions)
            if ages & ((1 << (self.time.delay + 1)) - (1 << lo))
        )
        return Cut(relevant, n), {
            "from_age": lo,
            "cost": price,
            "example": list(example),
            "erased": lost,
        }

    def reconstruct(self, record, budget):
        self.order = (
            arrange(self.time.delay, self.base, self.actions)
            if record is None
            else record.get("order")
        )
        if self.order is not None:
            # Check even when no positive-price row needs a matrix.
            self.window(0)
        proposals = self.search(budget) if record is None else record.get("plans")
        require(
            isinstance(proposals, list)
            and len(proposals) <= MAX_POINTS
            and all(isinstance(p, dict) for p in proposals),
            "Invalid pipeline purchase list",
        )
        points = []
        for proposed in proposals:
            point = self._point(tuple(indices(proposed.get("selected"), self.line.w)))
            require(
                not points or (point.bits > points[-1].bits and point.cost < points[-1].cost),
                "Prices must decrease as storage increases",
            )
            points.append(point)
        # A feasible first reporter and a full menu having fewer than E+1
        # copies in the narrower window establish the exact memory floor.
        n = points[0].states if points else None
        rules = [self._rule(n, None, range(len(self.groups)))]
        rows = []
        questions = []
        work = 0
        for i, point in enumerate(points):
            labels = []
            if point.cost:
                nxt = points[i + 1] if i + 1 < len(points) else None
                bound, detail = self._rule(
                    nxt.states if nxt else None, point.cost, nxt.offers if nxt else ()
                )
                window = self.window(detail["from_age"])
                if record is None:
                    cost, _, labels = window.minimum(budget, table=True)
                    require(cost == point.cost, "Price changed within the claimed interval")
                else:
                    labels = proposals[i].get("labels")
                matrices = verify(window, labels, point.cost, budget)
                work += sum((len(q.gates) + len(q.inputs)) * len(q.rows) for q in matrices)
                if work > 4 * MAX_WORK:
                    raise Limit("Too many coverage transitions. Narrow the menu.")
                questions.extend(matrices)
                rules.append((bound, detail))
            rows.append(
                {
                    "bits": point.bits,
                    "pins": list(point.tail.chosen),
                    "selected": list(point.offers),
                    "labels": labels,
                    "charges": None,
                }
            )
        return points, rules, rows, questions
