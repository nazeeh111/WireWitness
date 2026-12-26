"""Exact probe and information prices on a certified pipeline.

At delay D a direct tap of age a <= D leaves D-a bits in flight.
Every later tap is too late. A capacity of w bits therefore needs
one tap in [D-w, D]. Prices are nonnegative, so buying more than
one action cannot improve the minimum. See theory/lags and theory/budget.
"""

from __future__ import annotations

from copy import deepcopy

from .allocation import (
    ERASURE_FORMAT,
    MAX_POINTS,
    PIPELINE_FORMAT,
    AllocationBundle,
    Point,
    check_query,
)
from .allocation_cuts import Clock, Cut, price_problem
from .common import Budget, Limit, canonical, digest
from .pipeline_graph import MAX_DEPTH, Line
from .pipeline_rtl import PipelineRTL
from .spec import integer, require


def menu(w):
    index = {t.key: i for i, t in enumerate(w.all_taps)}
    free = [index[t.key] for t in w.observed]
    groups = [[index[t.key] for t in a.taps] for a in w.actions]
    return free, groups


def frontier(delay, ages, free, groups, prices):
    """Return (data bits, price, actions, pin) in order of increasing capacity."""
    choices = []
    for actions, pins, cost in [
        ((), free, 0),
        *[((i,), group, prices[i]) for i, group in enumerate(groups)],
    ]:
        eligible = [(delay - ages[i], i) for i in pins if ages[i] <= delay]
        if eligible:
            bits, pin = min(eligible)
            choices.append((bits, cost, actions, pin))
    best = []
    for choice in sorted(choices):
        if not best or choice[1] < best[-1][1]:
            best.append(choice)
    return best


def threshold(delay, ages, free, groups, bits):
    """Any bus missing this row needs more than bits data bits.

    Unlimited capacity leaves only the question whether a copy is timely.
    A tap just beyond the deadline cannot read the first differing event
    until after its answer is due.
    """
    lo = 0 if bits is None else max(0, delay - bits)
    timely = {i for i, age in enumerate(ages) if lo <= age <= delay}
    require(timely.isdisjoint(free), "Free tap contradicts a positive price or memory bound")
    columns = tuple(i for i, g in enumerate(groups) if not timely.isdisjoint(g))
    return Cut(columns, None if bits is None else 1 << (bits + 1))


class Pipeline(AllocationBundle):
    """Every interval has a matching reporter and a sufficient lower bound."""

    def __init__(
        self,
        project,
        record=None,
        *,
        delay=None,
        history=None,
        initial=None,
        erasures=None,
        timeout=300,
    ):
        budget = Budget(timeout)
        self.project = project = project.fresh()
        self._origin = project.origin
        if record is not None:
            require(
                delay is history is initial is erasures is None
                and isinstance(record, dict)
                and record.get("format") in (PIPELINE_FORMAT, ERASURE_FORMAT)
                and isinstance(record.get("line"), dict),
                "Expected a pipeline evidence record without a new timing contract",
            )
            delay, history, initial = (record.get(k) for k in ("delay", "history", "initial"))
            if record["format"] == ERASURE_FORMAT:
                erasures = integer(record.get("erasures"), "erasures", 1, MAX_DEPTH)
        loss = integer(0 if erasures is None else erasures, "erasures", 0, MAX_DEPTH)
        if initial is not None:
            check_query(initial)
        delay = integer(delay, "delay", 0, MAX_DEPTH)
        prior = integer(0 if history is None else history, "history", 0, MAX_DEPTH)
        self.time = Clock(delay, prior)
        self.plant = line = Line(project, budget, None if record is None else record["line"])
        if loss:
            from .erasures import Market

            market = Market(line, self.time, loss, *menu(line.w))
            self.points, rules, rows, checks = market.reconstruct(record, budget)
            self.cuts = [c for c, _ in rules]
            self.problems = [*line.problems, *checks]
            self.complete = True
            self.floor = self.points[0].states if self.points else None
        else:
            rows = self._single()
        bounds = [{"states": c.need, "separators": list(c.different)} for c in self.cuts]
        if loss:
            for entry, (_, detail) in zip(bounds, rules, strict=True):
                entry.update(detail)
        self.record = {
            "format": ERASURE_FORMAT if loss else PIPELINE_FORMAT,
            **({"erasures": loss} if loss else {}),
            **({"order": list(market.order)} if loss and market.order is not None else {}),
            "delay": delay,
            "history": prior,
            **({"initial": deepcopy(initial)} if initial is not None else {}),
            "line": line.model,
            "plans": rows,
            "cuts": bounds,
        }
        if record is not None:
            require(
                canonical(record) == canonical(self.record), "Changed pipeline allocation evidence"
            )
        self.trees = self.mapping = self._hardware = None
        self.eda = {}
        self._bound = self._identity()
        budget.remaining()

    def _single(self):
        line, delay, prior = self.plant, self.time.delay, self.time.prior
        w = line.w
        free, groups = menu(w)
        curve = frontier(delay, line.ages, free, groups, [a.cost for a in w.actions])
        if len(curve) > MAX_POINTS:
            raise Limit(f"More than {MAX_POINTS} different pipeline implementations. Narrow the menu.")
        self.points = []
        self.cuts = []
        self.problems = list(line.problems)
        rows = []
        for bits, cost, offers, pin in curve:
            chosen = w.all_taps[pin]
            require(chosen in w.bought(offers), "Unpurchased pipeline tap")
            tail = PipelineRTL(w, pin, age=line.ages[pin], delay=delay, prior=prior)
            require(tail.bits == bits, "Pipeline stage and data capacity disagree")
            self.points.append(Point(tail, 1 << bits, cost, offers))

        self.complete = True
        self.floor = 1 << curve[0][0] if curve else None
        if not curve or curve[0][0]:
            first = threshold(delay, line.ages, free, groups, curve[0][0] - 1 if curve else None)
            require(not first.different, "Full-menu pipeline bound omits an eligible tap")
            self.cuts.append(first)

        # Check the price at the most permissive capacity in each interval.
        # A payment charges the entire claimed price against that one row.
        for i, (bits, cost, offers, pin) in enumerate(curve):
            high = self.high(i)
            charges = None
            if cost:
                width = None if high is None else high.bit_length() - 1
                bound = threshold(delay, line.ages, free, groups, width)
                require(set(offers).intersection(bound.different), "Missing paid pipeline tap")
                self.cuts.append(bound)
                charges = [[0, cost]]
            rows.append({"bits": bits, "pin": pin, "selected": list(offers), "charges": charges})
        for i, point in enumerate(self.points):
            active = [c for c in self.cuts if c.active(self.high(i))]
            if point.cost:
                require(
                    active and set(point.offers).intersection(active[0].different),
                    "Wrong pipeline price row",
                )
            self.problems.extend(
                price_problem(w, self.cuts, point.offers, point.cost, self.high(i), rows[i]["charges"])
            )

        return rows

    def report(self):
        result = super().report()
        if "erasures" in self.record:
            result["cuts"] = [dict(row, kind="coverage") for row in deepcopy(self.record["cuts"])]
        return result

    def _identity(self):
        w = self.plant.w
        return digest(
            canonical(
                [
                    self.record,
                    self.plant.model,
                    self.plant.ages,
                    self.plant.reset,
                    self.floor,
                    self.complete,
                    self.time.delay,
                    self.time.prior,
                    w.public_actions(),
                    menu(w),
                    [(c.different, c.need) for c in self.cuts],
                    [
                        (p.states, p.cost, p.offers, p.tail.pins, p.tail.stats(), p.tail.chosen)
                        for p in self.points
                    ],
                    [problem.summary() for problem in self.problems],
                ]
            )
        )

    def control(self):
        line = self.plant
        return {
            "kind": "pipeline",
            **(
                {
                    "erasures": self.record["erasures"],
                    "loss_model": "per_event_distinct_ages",
                    "coverage_rows": sum(
                        len(rows) for p in self.record["plans"] for rows in p["labels"]
                    ),
                }
                if "erasures" in self.record
                else {}
            ),
            "depth": line.depth,
            "ages": {t.label: a for t, a in zip(line.w.all_taps, line.ages, strict=True)},
            "reset": list(line.reset),
            "equations": len(line.model["equations"]),
            "identities": len(line.problems) - 2,
        }
