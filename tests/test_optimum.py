"""A detector with a truthful bound must still compute the right function."""

from __future__ import annotations

import copy
import itertools
import shutil
import unittest
from dataclasses import replace
from unittest.mock import patch

from test_model_bound import FREE, OFFERS, PRICES, certificate, circuit, optimum, read

from wirewitness import proof, proposal
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit, ProcessFailure
from wirewitness.engine import Project
from wirewitness.model_claim import ModelClaim
from wirewitness.optimum import Optimum
from wirewitness.packing import Payment
from wirewitness.spec import load_project

TIME = 420
NATIVE = proof.executable()


def detector(table):
    """Independent sum of minterms over each *occurrence* in the word."""
    n = 2 + len(next(iter(table)))
    gates = []

    def nand(a, b):
        out = n + len(gates)
        gates.append((a, b))
        return out

    root = 0
    for word, y in table.items():
        if y:
            term = 1
            for k, b in enumerate(word, 2):
                low = nand(term, k if b else nand(k, k))
                term = nand(low, low)
            root = nand(nand(root, root), nand(term, term))
    return gates, root


def try_detector(events, free, groups, prices, price, model):
    for taken in itertools.product((0, 1), repeat=len(groups)):
        if sum(p for flag, p in zip(taken, prices, strict=True) if flag) != price:
            continue
        ports = free + tuple(
            a for flag, group in zip(taken, groups, strict=True) if flag for a in group
        )
        table = {}
        for i, y in enumerate(events):
            if table.setdefault(read(i, ports), y) != y:
                break
        else:
            gates, root = detector(table)
            return Optimum(model, list(taken), gates, root, [2, 3])
    raise AssertionError("No detector at reference price")


def family():
    for events in itertools.product((0, 1), repeat=4):
        for free, groups, weights in itertools.product(FREE, OFFERS, PRICES):
            prices = weights[: len(groups)]
            cost = optimum(events, free, groups, prices)
            if cost is None:
                continue
            claim = certificate(events, free, groups, prices)
            if claim is None:
                gates, event, wires = circuit(events)
                claim = ModelClaim(
                    ["false", "true", "a", "b"],
                    gates,
                    1,
                    event,
                    [wires[k] for k in free],
                    [[wires[k] for k in group] for group in groups],
                    [],
                    Payment(list(prices), 0, []),
                )
            if claim.payment.claim == cost:
                yield try_detector(events, free, groups, prices, cost, claim)


@unittest.skipUnless(NATIVE, "requires Rattle")
class JointCertificateTests(unittest.TestCase):
    def test_all_reference_optima_with_tight_payment(self):
        problems = list(family())
        self.assertEqual(len(problems), 1144)
        self.assertEqual(sum(not p.model.payment.claim for p in problems), 324)
        closed = proof.check(problems, timeout=TIME)
        self.assertEqual(proof.check(problems, closed, timeout=TIME), closed)

    def test_ternary_scoring_is_only_advice(self):
        problems = list(family())
        for p in problems:
            network = proposal.combined(p.model, p.selected, p.detector, p.root)
            order = proposal.priority(network)
            p.advice = proposal.propose(network, order, Budget(), 100)
            self.assertIsNotNone(p.advice)
        accepted = proof.check(problems, timeout=TIME)
        self.assertEqual(accepted, [p.advice for p in problems])
        question = next(p for p in problems if len(p.advice) > 1)
        question.advice = [0]
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([question], timeout=TIME)

    def test_fuel_and_malformed_replay_are_distinct(self):
        p = next(p for p in family() if p.model.payment.claim > 0)
        with self.assertRaisesRegex(Limit, "1-node"):
            proof.check([p], limit=1, timeout=TIME)
        with self.assertRaisesRegex(Error, "did not close") as refused:
            proof.check([p], [[0]], timeout=TIME)
        self.assertNotIsInstance(refused.exception, Limit)
        # A failure in replay can never be downgraded to search exhaustion.
        with patch("wirewitness.proof.execute", side_effect=ProcessFailure("failed", 1, "FUEL")):
            with self.assertRaises(Error) as replay:
                proof.check([p], [[0]], timeout=TIME)
            self.assertNotIsInstance(replay.exception, Limit)

    def test_joint_claim_does_not_follow_from_a_lower_bound_alone(self):
        payment = Payment([5, 8], 5, [(0, 5, {0, 1})])
        pair = [([0, 1, 1], [0, 1, 0])]
        model = ModelClaim(["false", "true", "x"], [], 1, 2, [], [[2], [2]], pair, payment)
        p = Optimum(model, [1, 0], [], 2, [2])
        self.assertEqual(proof.check([p.model, p], timeout=TIME), [[0], [1, 2, 0, 0]])
        for fake in (
            replace(p, root=0),
            replace(p, selected=[0, 1]),  # correct function but costs 8
            replace(p, selected=[1, 1]),
            replace(p, model=replace(model, groups=[[1], [2]])),
            replace(p, detector=[(2, 2)], root=3),
        ):
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([fake], [[1, 2, 0, 0]], timeout=TIME)
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([p], [[0]], timeout=TIME)


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class JointCompilerTests(unittest.TestCase):
    def test_experiment_upgrade_and_support_budget(self):
        cfg, src = load_project(EXAMPLES / "mailbox.json")
        short = Project({**cfg, "history": 0}, src, seconds=TIME)
        r = short.search(Budget(TIME))
        self.assertEqual(r.certificate_path, "optimum")
        self.assertEqual(len(r.problems), 6)
        self.assertIsInstance(r.problems[4], Optimum)
        if NATIVE:
            r.certify(timeout=TIME)
            self.assertEqual(proof.receipt(r.problems, r.proofs)["questions"][4]["kind"], "optimum")
        previous = copy.deepcopy(r.record)
        previous["format"] = "wirewitness.experiment/2"
        old = short.fresh().reconstruct(previous)
        self.assertEqual(old.certificate_path, "bound_and_miter")
        self.assertIsInstance(old.problems[4], ModelClaim)
        if NATIVE:
            old.certify(timeout=TIME)
        old_record = {**previous, "full_model": True}
        with self.assertRaisesRegex(Error, "full-model"):
            short.fresh().reconstruct(old_record)
        t = Project(cfg, src, design=short.design)
        regular = t.search(Budget(TIME))
        direct = t.fresh().search(Budget(TIME), full_model=True)
        self.assertEqual((regular.certificate_path, direct.certificate_path), ("optimum", "optimum"))
        self.assertEqual(regular.cost, direct.cost)
        joint = next(p for p in regular.problems if isinstance(p, Optimum))
        self.assertGreater(len(joint.order), 12)
        self.assertTrue(joint.advice)
        self.assertTrue(regular.record["full_model"])
        with patch.object(proposal, "propose", side_effect=AssertionError("search during replay")):
            replay = t.fresh().reconstruct(regular.record)
        self.assertEqual(replay.certificate_path, "optimum")
        self.assertEqual(
            next(p for p in replay.problems if isinstance(p, Optimum)).header(), joint.header()
        )
        with patch.object(proposal, "propose", return_value=None):
            large = t.fresh().search(Budget(TIME))
            self.assertEqual(large.certificate_path, "bound_and_miter")
            self.assertEqual(large.cost, direct.cost)
            self.assertNotIn("full_model", large.record)
        with patch("wirewitness.proof.execute", side_effect=Limit("bounded")) as checker:
            if NATIVE:
                with self.assertRaises(Limit):
                    direct.certify(timeout=TIME)
                self.assertEqual(checker.call_count, 1)
                self.assertIsNone(direct.proofs)

    def test_unavailable_dual_does_not_silently_downgrade(self):
        cfg, src = load_project(EXAMPLES / "mailbox.json")
        p = Project({**cfg, "history": 0}, src, seconds=TIME)
        with patch("wirewitness.packing.suggest", return_value=None):
            with self.assertRaisesRegex(Limit, "tight payment"):
                p.search(Budget(TIME), full_model=True)
            automatic = p.fresh().search(Budget(TIME))
            self.assertEqual(automatic.certificate_path, "cover_and_miter")
            if NATIVE:
                automatic.certify(timeout=TIME)
