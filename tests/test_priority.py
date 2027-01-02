"""Independent depth pairs, an explicit tie and an incident on two event queues."""

import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from functools import cache
from pathlib import Path
from unittest.mock import patch

from wirewitness import adaptive, proof, replay
from wirewitness.capture import options
from wirewitness.common import Budget, Error, canonical
from wirewitness.engine import Project, write_files
from wirewitness.priority import IncidentFrontier, augmented, follow, specialize, tradeoffs
from wirewitness.spec import load_project

DATA = Path(__file__).resolve().parents[1] / "integration/event_queue"
PINS = ["pulse0=bench.scope.pulse0", "pulse1=bench.scope.pulse1"]
PAIR = proof.executable() and replay.executable(proof.executable())


def direct(table, target):
    """Try every next query and combine paths. Never introduce an extra row."""

    @cache
    def costs(keys):
        if len({table[word] for word in keys}) == 1:
            return {(0, 0)}
        pairs = set()
        for q in range(len(target)):
            same = tuple(k for k in keys if k[q] == target[q])
            other = tuple(k for k in keys if k[q] != target[q])
            if not same or not other:
                continue
            side = min(w for w, _ in costs(other))
            for w, c in costs(same):
                pairs.add((1 + max(w, side), 1 + c if target in keys else 0))
        return pairs

    pairs = costs(tuple(table))
    return sorted(
        (w, c) for w, c in pairs if not any((b, d) != (w, c) and b <= w and d <= c for b, d in pairs)
    )


def paths(tree, rows):
    depth = []
    for r in rows:
        path, value = follow(tree, r["bits"])
        assert value is r["event"]
        depth.append(len(path))
    return max(depth), depth[0]


class Reference(unittest.TestCase):
    def test_nonconstant_three_sensor_tables_and_recordings(self):
        keys = [f"{i:03b}" for i in range(8)]
        for pattern in range(1, 255):
            table = {word: bool(pattern & (1 << i)) for i, word in enumerate(keys)}
            for incident in keys:
                order = [incident, *[k for k in keys if k != incident]]
                rows = [{"bits": k, "event": table[k]} for k in order]
                budget = Budget(30)
                first, _ = adaptive.minimax(rows, [1] * 3, budget)

                def solve(offset, rows=rows, budget=budget):
                    prices = [1, 1, 1, offset]
                    extended = augmented(rows)
                    extra, nodes = adaptive.minimax(extended, prices, budget)
                    tree = specialize(extra, 3)
                    w, c = paths(tree, rows)
                    cost = max(w, c + offset)
                    adaptive.check_adversary(extended, prices, nodes, cost)
                    return cost, tree, c, nodes

                w, c = paths(first, rows)
                result = tradeoffs(3, w, first, c, solve)
                self.assertEqual([paths(t, rows) for _, t, _ in result], direct(table, incident))

    def test_one_offset_optimum_can_be_dominated(self):
        rows = [{"bits": f"{i:03b}", "event": i == 7} for i in [3, 0, 1, 2, 4, 5, 6, 7]]
        a = [0, False, [1, False, [2, False, True]]]
        b = [1, False, [0, False, [2, False, True]]]
        self.assertEqual(paths(a, rows), (3, 1))
        self.assertEqual(paths(b, rows), (3, 2))
        self.assertEqual([max(w, c + 1) for w, c in [paths(a, rows), paths(b, rows)]], [3, 3])


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires the EDA tools")
class Measured(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(*load_project(DATA / "adapted.json"), seconds=300)
        cls.data = (DATA / "dispatch.vcd").read_bytes()
        cls.settings = options(cls.project.spec, "bench.scope", skip=1, reset="bench.scope.rst_n")
        cls.case = IncidentFrontier(cls.project, cls.data, cls.settings, PINS, timeout=300)

    def rebuild(self, priority):
        base = (self.case.record, self.case.whole.record)
        return IncidentFrontier(
            self.project, self.data, self.settings, PINS, evidence=(base, priority)
        )

    def test_costs_and_order(self):
        r = self.case
        self.assertEqual(r.word, "1101010011")
        self.assertEqual(
            [(p["worst"], p["through"], p["spent"], p["offset"]) for p in r.points],
            [(5, 6, 4, 3), (7, 10, 2, 9)],
        )
        self.assertEqual(r.points[1]["path"], [[2, 0], [4, 0]])
        with patch(
            "wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search in replay")
        ):
            back = self.rebuild(r.priority)
        self.assertEqual(back.report(), r.report())

    def test_reject_wrong_anchor_and_missed_prices(self):
        def must_reject(edit):
            copy = deepcopy(self.case.priority)
            edit(copy)
            with self.assertRaises(Error):
                self.rebuild(copy)

        must_reject(lambda c: c["points"].pop())
        must_reject(lambda c: c["points"].reverse())
        must_reject(lambda c: c["rows"][0].update(bits="0" * 10))
        must_reject(lambda c: c["points"][0]["adversary"][-1].update(bound=6))
        must_reject(lambda c: c["points"][0]["adversary"][-1]["answers"].pop())
        must_reject(lambda c: c["points"][1]["tree"].__setitem__(0, 10))

    @unittest.skipUnless(PAIR, "requires both native checkers")
    def test_public_evidence_and_changed_path(self):
        r = self.case
        r.certify(300)
        self.assertTrue(r.trees.replay_hash)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "actual"
            r.save(out)

            def replayed(path):
                return IncidentFrontier.replay(self.project, self.data, self.settings, PINS, path, 300)

            with patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("solver")):
                self.assertEqual(replayed(out).report(), r.report())
                files = r.files()
                report = json.loads(files["report.json"])
                report["frontier"][1]["worst"] = 6
                files["report.json"] = canonical(report)
                bad = out.parent / "smaller"
                write_files(bad, r.binding, files)
                with self.assertRaisesRegex(Error, "Regenerated report"):
                    replayed(bad)
