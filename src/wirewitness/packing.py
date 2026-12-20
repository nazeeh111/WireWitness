"""Integer dual certificates for minimum-price probe placement.

A money unit charged to a collision is debited from *every* action capable
of separating that pair. When these charges reach the proposed optimum, an
inductive Rattle check can replace a Boolean search over all cheaper plans.
Admissible charges need not exist, even at the optimum. Keep a complete
Boolean fallback. Neither the greedy packer nor its arithmetic is trusted.
"""

from __future__ import annotations

from dataclasses import dataclass

from .common import canonical, digest
from .spec import require


def suggest(prices, edges, claim):
    """Try sparse and heavily constrained conflicts first, in a few orders."""
    if not claim or not edges or any(not e for e in edges):
        return None
    incidence = [0] * len(prices)
    for edge in edges:
        for i in edge:
            incidence[i] += 1
    order = range(len(edges))
    tight = [min(prices[j] for j in e) for e in edges]
    orders = [
        sorted(order, key=lambda i: (len(edges[i]), -tight[i], i)),
        sorted(order, key=lambda i: (min(incidence[j] for j in edges[i]), len(edges[i]), i)),
        list(order),
        list(reversed(order)),
        sorted(order, key=lambda i: (-tight[i], len(edges[i]), i)),
    ]
    for choice in orders:
        left = list(prices)
        wanted = claim
        charges = []
        for j in choice:
            value = min(wanted, min(left[i] for i in edges[j]))
            if value == 0:
                continue
            charges.append([j, value])
            wanted -= value
            if not wanted:
                return sorted(charges)
            for i in edges[j]:
                left[i] -= value
    return None


@dataclass
class Payment:
    """A sequence of linked prices. The native checker verifies each debit.

    Rows are sent in reverse order so the Rattle parser can cons in one
    pass. Bit j is fixed from the corresponding, separately witnessed pair.
    """

    prices: list[int]
    claim: int
    rows: list[tuple[int, int, set[int]]]

    @property
    def label(self):
        return f"Charge {self.claim} across {len(self.rows)} collision(s)"

    @classmethod
    def bind(cls, w, pairs, cost, charges):
        require(
            isinstance(charges, list) and 0 < len(charges) <= len(w.actions),
            "A payment proof needs one to 512 charged pairs",
        )
        rows = []
        last = -1
        for entry in charges:
            require(
                isinstance(entry, list) and len(entry) == 2, "A charge must name a pair and amount"
            )
            j, d = entry
            require(
                type(j) is int and last < j < len(pairs) and type(d) is int and 0 < d <= cost,
                "Invalid or duplicated payment entry",
            )
            rows.append((j, d, set(pairs[j]["different"])))
            last = j
        return cls([a.cost for a in w.actions], cost, rows)

    def header(self, model=None, trials=None):
        """Attach both execution vectors to each debit for a model claim."""
        size = len(self.prices)
        current = self.prices.copy()
        parts = []
        if model is not None:
            require(len(trials) == len(self.rows), "Each debit needs two executions")

        def row(hits):
            return [v for i in reversed(range(size)) for v in (current[i], int(i in hits))]

        for _, charge, hits in self.rows:
            part = [charge, *row(hits)]
            if model is not None:
                bad, clear = trials[len(parts)]
                part.extend(bad)
                part.extend(clear)
            parts.append(part)
            for i in hits:
                # Natural subtraction. The Rattle predicate separately
                # requires the full charge to fit before the subtraction.
                current[i] = max(0, current[i] - charge)
        return [
            0,
            *([0] if model is not None else []),
            size,
            len(self.rows),
            self.claim,
            *(model or []),
            *row(set()),
            *(x for part in reversed(parts) for x in part),
        ]

    def summary(self):
        return {
            "kind": "payment",
            "label": self.label,
            "claim": self.claim,
            "actions": len(self.prices),
            "charges": [[j, d] for j, d, _ in self.rows],
            "sha256": digest(canonical(self.header())),
        }
