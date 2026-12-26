"""Exact costs for purchasing enough distinct tap ages in one interval.

For a prefix of actions retain a count and the covered ages that occur
again. The search keeps the cheapest path to each key. Replay only needs
a sparse table of lower bounds. The check in coverage_matrix is directed
forwards, including *both* choices even if search discarded one.
"""

from __future__ import annotations

from dataclasses import dataclass

from .common import Limit
from .spec import integer, require

MAX_STATES = 65536


def age_mask(ages, pins):
    result = 0
    for pin in pins:
        result |= 1 << ages[pin]
    return result


@dataclass(frozen=True)
class Stage:
    action: int
    price: int
    ages: int
    before: int
    after: int


class Window:
    """Columns are ages in the inclusive interval lo..deadline.

    A group containing only previously free readings can still be paid
    for, but it cannot increase the coverage. Keep the original action
    order and charge each group only once.
    """

    def __init__(self, lo, deadline, need, free, groups, costs):
        self.lo, self.deadline, self.need = lo, deadline, need
        mask = (1 << (deadline + 1)) - (1 << lo)
        self.free = free & mask
        self.costs = costs
        clipped = [m & mask for m in groups]
        suffix = [0]
        for group in reversed(clipped):
            suffix.append(suffix[-1] | group)
        self.full = suffix[-1] | self.free
        self.start = (self.free.bit_count(), self.free & suffix[-1])
        prefix = self.free
        self.stages = []
        for i, (group, fee) in enumerate(zip(clipped, costs, strict=True)):
            before = prefix & suffix.pop()
            prefix |= group
            self.stages.append(Stage(i, fee, group, before, prefix & suffix[-1]))

    def minimum(self, budget, *, table=False):
        """Return cost and purchase. Optionally retain all labels strictly below cost."""
        if self.full.bit_count() < self.need:
            return None
        if self.free.bit_count() >= self.need:
            return 0, (), []
        best = sum(self.costs) + 1
        offers = ()
        current = {self.start: (0, ())}
        saved = []
        width = 0
        for stage in self.stages:
            budget.remaining()
            width += len(current)
            if width > MAX_STATES:
                raise Limit("Too many overlapping purchase choices. Narrow the pipeline menu.")
            if table:
                saved.append(current)
            following = {}
            for (count, seen), (paid, chosen) in current.items():
                if paid >= best:
                    continue
                skip = count, seen & stage.after
                keep = paid, chosen
                if skip not in following or keep < following[skip]:
                    following[skip] = keep
                trial = paid + stage.price
                if trial >= best:
                    continue
                bought = (*chosen, stage.action)
                gain = (stage.ages & ~seen).bit_count()
                if count + gain >= self.need:
                    best, offers = trial, bought
                    continue
                take = count + gain, (seen | stage.ages) & stage.after
                option = trial, bought
                if take not in following or option < following[take]:
                    following[take] = option
            current = following
        require(offers, "No purchase for a sufficient full menu")
        labels = [
            [[n, mask, fee] for (n, mask), (fee, _) in sorted(layer.items()) if fee < best]
            for layer in saved
        ]
        return best, offers, labels

    def layers(self, labels, claim):
        """Read sparse, ordered, nonterminal layers. Absent keys have value claim."""
        require(
            isinstance(labels, list) and len(labels) == len(self.stages), "Missing coverage layers"
        )
        result = []
        total = 0
        for stage, rows in zip(self.stages, labels, strict=True):
            require(isinstance(rows, list), "Malformed coverage table")
            total += len(rows)
            if total > MAX_STATES:
                raise Limit("Oversized pipeline coverage certificate")
            entries = {}
            previous = (-1, -1)
            for row in rows:
                require(isinstance(row, list) and len(row) == 3, "Malformed coverage row")
                count = integer(row[0], "covered", 0, self.need - 1)
                seen = integer(row[1], "live ages", 0, stage.before)
                require(
                    seen & ~stage.before == 0 and seen.bit_count() <= count, "Invalid covered age mask"
                )
                price = integer(row[2], "price label", 0, claim - 1)
                key = count, seen
                require(key > previous, "Duplicate or unordered coverage row")
                entries[key] = price
                previous = key
            result.append(entries)
        require(result and result[0].get(self.start) == 0, "Missing free start in price proof")
        return result
