"""A closed cover can be smaller than every partition on the same observations."""

from __future__ import annotations

import itertools
import shutil
import unittest
from unittest.mock import patch

from wirewitness import closed_cover, proof
from wirewitness.cli import EXAMPLES
from wirewitness.common import Limit
from wirewitness.engine import Project
from wirewitness.spec import load_project
from wirewitness.tracking import Tracker


def step(level, command, restricted=True):
    if command == 0 and level == 1 and restricted:
        return None
    return (int(not command and level == 2), min(2, max(0, level + (command == 2) - (command == 1))))


def exact(program):
    """Explore the full product of RTL levels and candidate memory without WireWitness."""
    todo, seen = [(0, 0)], set()
    while todo:
        s, m = todo.pop()
        if (s, m) in seen:
            continue
        seen.add((s, m))
        for x in range(4):
            move = step(s, x)
            if move is None:
                continue
            bit, target = program[4 * m + x]
            if move[0] != bit:
                return False
            todo.append((move[1], target))
    return True


def partition(codes):
    observed = {}
    for s, x in itertools.product(range(3), range(4)):
        move = step(s, x)
        if move is not None:
            expected = (move[0], codes[move[1]])
            if observed.setdefault((codes[s], x), expected) != expected:
                return False
    return True


def programs(count):
    alphabet = list(itertools.product(range(2), range(count)))
    return (p for p in itertools.product(alphabet, repeat=4 * count) if exact(p))


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "Yosys and Z3")
class ClosedCoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg, src = load_project(EXAMPLES / "level.json")
        cls.project = Project(cfg, src, seconds=420)
        cls.full = Project({**cfg, "assume": []}, src, design=cls.project.design)

    def test_overlapping_minimum_against_every_one_and_two_state_machine(self):
        self.assertFalse(any(partition(states) for states in itertools.product((0, 1), repeat=3)))
        self.assertFalse(list(programs(1)))
        accepted = list(programs(2))
        self.assertEqual(len(accepted), 1)
        result = Tracker(self.project, timeout=420)
        self.assertEqual(result.report()["memory"]["states"], 2)
        self.assertTrue(result.report()["memory"]["minimal_for_pins"])
        self.assertEqual(result.record["machine"]["support"], [[0, 1], [1, 2]])
        table = result.record["machine"]["table"]
        self.assertEqual(accepted[0], tuple((y, z) for row in table for x, y, z in row))
        if proof.executable():
            result.certify(timeout=420)
            if shutil.which("iverilog"):
                result.validate(420)
            with patch.object(closed_cover, "search", side_effect=AssertionError("rediscovery")):
                repeated = Tracker(self.project, result.record, timeout=420)
                repeated.certify(result.trees, timeout=420)

    def test_removing_restriction_needs_three_states(self):
        result = Tracker(self.full, timeout=420)
        self.assertEqual(result.report()["memory"]["states"], 3)
        self.assertEqual(result.report()["memory"]["lower_bound"], 3)
        if proof.executable():
            result.certify(timeout=420)

    def test_reaching_optional_limit_cannot_claim_minimality(self):
        with patch.object(closed_cover, "search", side_effect=Limit("bounded improvement")):
            memory = Tracker(self.project, timeout=420).report()["memory"]
        self.assertEqual((memory["states"], memory["lower_bound"]), (3, 2))
        self.assertFalse(memory["minimal_for_pins"])

    def test_direct_cover_can_avoid_observer_powerset(self):
        with patch("wirewitness.causal.MAX_BELIEFS", 2):
            result = Tracker(self.project, timeout=420)
            self.assertTrue(result.report()["memory"]["minimal_for_pins"])
