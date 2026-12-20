"""Independent finite reference for model-bound lower bounds and hidden events.

The reference enumerates observations directly, without the RTL importer,
graph optimizer, projection, SAT or placement routines. Only the protocol
objects and the native checker are shared with the compiler.
"""

import unittest
from collections import Counter
from dataclasses import replace
from itertools import product

from wirewitness import proof
from wirewitness.common import Error
from wirewitness.model_claim import ModelClaim
from wirewitness.packing import Payment

INPUTS = tuple(product((0, 1), repeat=2))
# Logical port indices refer to these samples, not to NAND wire numbers.
SAMPLES = tuple((0, 1, a, b, a ^ b, a | b) for a, b in INPUTS)
ZERO, ONE, A, B, PARITY, EITHER = range(6)
FREE = ((), (A,), (B,), (PARITY,), (EITHER,))
OFFERS = (
    ((A,), (B,)),
    ((A,), (B,), (PARITY,), (A, B)),
    ((PARITY, ZERO), (ONE, EITHER)),
    ((ZERO, ONE), (EITHER,), (PARITY,)),
    ((PARITY,), (A, A, PARITY), (B, B, PARITY)),
    ((EITHER,),),
)
PRICES = ((1, 1, 1, 1), (2, 2, 1, 3), (3, 1, 2, 2))


def circuit(events):
    """Build the event directly as a sum of minterms over a and b."""
    gates = []

    def nand(a, b):
        wire = 4 + len(gates)
        gates.append((a, b))
        return wire

    t = nand(A, B)
    parity = nand(nand(A, t), nand(t, B))
    na, nb = nand(A, A), nand(B, B)
    either = nand(na, nb)
    event = ZERO
    for (a, b), enabled in zip(INPUTS, events, strict=True):
        if enabled:
            event = nand(nand(event, event), nand(A if a else na, B if b else nb))
    return gates, event, (ZERO, ONE, A, B, parity, either)


def read(i, ports):
    return tuple(SAMPLES[i][p] for p in ports)


def optimum(events, free, groups, prices):
    """Try every purchase. A lookup table exists iff its keys never conflict."""
    costs = []
    for selection in product((False, True), repeat=len(groups)):
        bought = [i for i, take in enumerate(selection) if take]
        ports = free + tuple(p for i in bought for p in groups[i])
        table = {}
        for i, value in enumerate(events):
            if table.setdefault(read(i, ports), value) != value:
                break
        else:
            costs.append(sum(prices[i] for i in bought))
    return min(costs, default=None)


def certificate(events, free, groups, prices):
    """Find all masks and their strongest integer packing by exhaustive search."""
    gates, event, wires = circuit(events)
    masks = {}
    for i, j in product(range(len(INPUTS)), repeat=2):
        if events[i] and not events[j] and read(i, free) == read(j, free):
            different = tuple(k for k, g in enumerate(groups) if read(i, g) != read(j, g))
            masks[different] = (list(SAMPLES[i][:4]), list(SAMPLES[j][:4]))
    if not masks:
        return None

    observed = [wires[p] for p in free]
    offers = [[wires[p] for p in group] for group in groups]
    names = ["false", "true", "a", "b"]
    if () in masks:
        observed.extend(p for group in offers for p in group)
        return ModelClaim(names, gates, ONE, event, observed, [], [masks[()]], None)

    choices = [range(min(prices[j] for j in row) + 1) for row in masks]
    best = 0
    debits = []
    for amounts in product(*choices):
        if sum(amounts) <= best:
            continue
        # Every marked group must independently afford all charges against it.
        if all(
            sum(d for d, row in zip(amounts, masks, strict=True) if j in row) <= capacity
            for j, capacity in enumerate(prices)
        ):
            best = sum(amounts)
            debits = [
                (i, d, set(row)) for i, (d, row) in enumerate(zip(amounts, masks, strict=True)) if d
            ]
    pairs = list(masks.values())
    trials = [pairs[i] for i, _, _ in debits]
    return ModelClaim(
        names, gates, ONE, event, observed, offers, trials, Payment(list(prices), best, debits)
    )


def family():
    for events in product((0, 1), repeat=4):
        for free, groups, weights in product(FREE, OFFERS, PRICES):
            prices = weights[: len(groups)]
            yield optimum(events, free, groups, prices), certificate(events, free, groups, prices)


class ModelBoundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(family())

    def test_reference_and_fixture(self):
        for events in product((0, 1), repeat=4):
            gates, event, wires = circuit(events)
            for i, sample in enumerate(SAMPLES):
                values = list(sample[:4])
                for a, b in gates:
                    values.append(1 - (values[a] & values[b]))
                self.assertEqual(tuple(values[wire] for wire in wires), sample)
                self.assertEqual(values[event], events[i])

        outcomes = Counter()
        for cost, claim in self.cases:
            if claim is None:
                self.assertEqual(cost, 0)
                outcomes["free"] += 1
            elif claim.payment is None:
                self.assertIsNone(cost)
                outcomes["hidden"] += 1
            else:
                bound = claim.payment.claim
                self.assertGreater(bound, 0)
                self.assertLessEqual(bound, cost)
                if bound == cost:
                    outcomes["tight"] += 1
                else:
                    # Price 2 each for a and b, 1 for parity and 3 for both.
                    # No distribution of integer charges can reach the optimum.
                    self.assertEqual((bound, cost), (2, 3))
                    self.assertEqual(claim.payment.prices, [2, 2, 1, 3])
                    outcomes["gap"] += 1
        self.assertEqual(outcomes, {"free": 324, "hidden": 288, "tight": 820, "gap": 8})

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle checker")
    def test_native_replay_of_reference_claims(self):
        claims = [claim for _, claim in self.cases if claim is not None]
        self.assertEqual(len(claims), 1116)
        self.assertEqual(proof.check(claims, timeout=300), [[0]] * len(claims))

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle checker")
    def test_witnesses_must_match_their_own_debit_and_all_ports(self):
        # Event a & b. One pair changes a, the other changes b.
        bad = [0, 1, 1, 1, 1]
        clear_a = [0, 1, 0, 1, 1]
        clear_b = [0, 1, 1, 0, 1]
        valid = ModelClaim(
            ["false", "true", "a", "b", "legal"],
            [(2, 3), (5, 5)],
            4,
            6,
            [4],
            [[2], [4, 3], [2, 3]],
            [(bad, clear_a), (bad, clear_b)],
            Payment([2, 3, 6], 5, [(0, 2, {0, 2}), (1, 3, {1, 2})]),
        )
        self.assertEqual(proof.check([valid], timeout=300), [[0]])
        for reason, changed in (
            ("swapped witnesses", replace(valid, trials=valid.trials[::-1])),
            ("unmarked last port", replace(valid, groups=[[2], [4, 3, 2], [2, 3]])),
            ("extra free port", replace(valid, observed=[4, 2])),
            ("reversed event", replace(valid, event=5)),
            ("unused false pin", replace(valid, trials=[([1, *bad[1:]], clear_a), (bad, clear_b)])),
        ):
            # Require the checker's refusal code, so a timeout or crash fails the test.
            with self.subTest(reason=reason), self.assertRaisesRegex(Error, r"exited 1\."):
                proof.check([changed], timeout=300)


if __name__ == "__main__":
    unittest.main()
