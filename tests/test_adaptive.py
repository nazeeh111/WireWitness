"""Independent small tables, genuine VCD samples, and hostile changes to replay."""

import copy
import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wirewitness import adaptive, proof
from wirewitness.capture import options
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, Error, Limit, canonical, execute, tool
from wirewitness.engine import Project, manifest
from wirewitness.resolution import Resolution, parse_menu
from wirewitness.spec import load_project

ROOT = EXAMPLES.parents[2]
ROUTER = ROOT / "integration" / "router"
TIME = 300
OFFER = ["lane[0]@0=1", "lane[1]@0=1", *(f"full[{k}]@1=1" for k in range(4))]
EDA = all(shutil.which(x) for x in ("yosys", "z3"))


def independent_cost(table, remaining, prices):
    """Try every legal first choice recursively, with no bitsets or memoization."""
    if len(set(table.values())) <= 1:
        return 0
    options = []
    for index in remaining:
        rest = remaining - {index}
        branches = [
            independent_cost(
                {pattern: flag for pattern, flag in table.items() if pattern[index] == value},
                rest,
                prices,
            )
            for value in (0, 1)
        ]
        options.append(prices[index] + max(branches))
    return min(options)


def run_tree(tree, word, prices):
    cost, asked = 0, set()
    while type(tree) is list:
        q, lo, hi = tree
        assert q not in asked
        asked.add(q)
        cost += prices[q]
        tree = hi if word[q] else lo
    return cost, tree


class AdaptiveTests(unittest.TestCase):
    def test_all_three_bit_functions(self):
        all_words = list(itertools.product(range(2), repeat=3))
        for mask in range(256):
            table = {word: bool(mask & (1 << i)) for i, word in enumerate(all_words)}
            rows = [{"bits": "".join(map(str, word)), "event": v} for word, v in table.items()]
            for prices in ([1, 1, 1], [4, 3, 1], [2, 1, 8]):
                tree, nodes = adaptive.minimax(rows, prices, Budget(TIME))
                expected = independent_cost(table, {0, 1, 2}, prices)
                scores = []
                for word, v in table.items():
                    cost, answer = run_tree(tree, word, prices)
                    self.assertIs(answer, v)
                    scores.append(cost)
                self.assertEqual(max(scores), expected, (mask, prices))
                adaptive.check_adversary(rows, prices, nodes, expected)

    def test_partial_populations_and_adversary_rejections(self):
        # Complemented and duplicate tests have different prices. On this
        # table the 1-bit outcome for test 0 also fixes the last bit.
        rows = [
            {"bits": word, "event": event}
            for word, event in [("0100", False), ("0101", True), ("1011", False)]
        ]
        prices = [4, 1, 1, 1]
        tree, nodes = adaptive.minimax(rows, prices, Budget(TIME))
        self.assertEqual(tree[0], 1)
        adaptive.check_adversary(rows, prices, nodes, 2)
        for change in ("drop", "side", "cost", "cycle", "unreachable", "class", "bool"):
            broken = copy.deepcopy(nodes)
            root = broken[-1]
            if change == "drop":
                root["answers"].pop()
            if change == "side":
                root["answers"][0][1] ^= 1
            if change == "cost":
                root["bound"] += 1
            if change == "cycle":
                root["answers"][0][2] = len(nodes) - 1
            if change == "unreachable":
                broken.insert(-1, broken[0])
            if change == "class":
                root["rows"] = [0, 2]
            if change == "bool":
                root["rows"][0] = False
            with self.subTest(change=change), self.assertRaises(Error):
                adaptive.check_adversary(rows, prices, broken, 2)
        with patch("wirewitness.adaptive.MAX_STATES", 1), self.assertRaises(Limit):
            adaptive.minimax(rows, prices, Budget(TIME))

    def test_menu_validation(self):
        for menu in ([], ["bad"], ["a@1=-1"], ["a@2=0"], ["a@1=9"] * 33, [False]):
            with self.subTest(menu=menu), self.assertRaises(Error):
                parse_menu(menu)


@unittest.skipUnless(EDA, "requires Yosys and Z3")
class ResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg, cls.src = load_project(EXAMPLES / "router.json")
        initial = Project(cls.cfg, cls.src, seconds=TIME)
        cls.design = initial.design
        cls.raw = (ROUTER / "router.vcd").read_bytes()
        cls.settings = options(initial.spec, "router_tb", skip=1, reset="router_tb.rst")
        cls.result = Resolution(initial, cls.raw, cls.settings, OFFER, timeout=TIME)
        if proof.executable():
            cls.result.certify(TIME)

    def project(self):
        return Project(self.cfg, self.src, design=self.design)

    def test_actual_capture_and_all_completions(self):
        d = self.result
        self.assertEqual(d.report()["edge_times"], [15000, 25000])
        self.assertEqual((d.fixed, d.worst), (6, 3))
        self.assertEqual(d.follow("011")["status"], "failure")
        self.assertEqual(d.follow("01")["next"], 4)
        for value in ("0x", "0000"):
            with self.assertRaises(Error):
                d.follow(value)
        table = {}
        for lane, flags in itertools.product(range(4), range(16)):
            word = tuple((lane >> k) & 1 for k in range(2)) + tuple((flags >> k) & 1 for k in range(4))
            event = bool((flags >> lane) & 1)
            table[word] = event
            price, decision = run_tree(d.report()["tree"], word, [1] * 6)
            self.assertIs(decision, event)
            self.assertEqual(price, 3)
        # Each individual bit is indispensable in a nonadaptive plan.
        for index in range(6):
            collapsed = {w[:index] + w[index + 1 :]: value for w, value in table.items()}
            self.assertTrue(any(collapsed[w[:index] + w[index + 1 :]] != v for w, v in table.items()))

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
    def test_recorded_input_from_icarus(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            execute(
                [
                    tool("iverilog"),
                    "-g2012",
                    "-s",
                    "router_tb",
                    "-o",
                    "router",
                    EXAMPLES / "router.sv",
                    ROUTER / "router_tb.sv",
                ],
                cwd=job,
                timeout=TIME,
            )
            execute([tool("vvp"), "router"], cwd=job, timeout=TIME)
            data = (job / "router.vcd").read_bytes()
            trial = Resolution(self.project(), data, self.settings, OFFER, timeout=TIME)
            self.assertEqual(trial.record, self.result.record)

    def test_one_run_and_unknowns(self):
        # The unmapped 'lost' and route still exist in the file. Change
        # their values and require the exact same plan and legal executions.
        altered = self.raw.replace(b"b10 &", b"b01 &").replace(b'1"', b'0"')
        trial = Resolution(self.project(), altered, self.settings, OFFER, timeout=TIME)
        self.assertEqual(trial.record, self.result.record)
        self.assertNotEqual(trial.binding, self.result.binding)
        # Map a partially unknown lane. The one known bit halves the menu.
        partial = {**self.settings, "map": {**self.settings["map"], "lane": "router_tb.lane"}}
        wildcard = self.raw.replace(b"b10 &", b"b1x &")
        trial = Resolution(self.project(), wildcard, partial, OFFER, timeout=TIME)
        self.assertEqual((trial.fixed, trial.worst), (3, 2))
        self.assertEqual(trial.report()["unknown_bits"], 1)
        hidden = Resolution(self.project(), self.raw, self.settings, OFFER[:-1], timeout=TIME)
        self.assertEqual(hidden.follow()["status"], "hidden")
        known = {**self.settings, "map": {"lost": "router_tb.lost"}}
        fixed = Resolution(self.project(), self.raw, known, OFFER, timeout=TIME)
        self.assertEqual((fixed.fixed, fixed.worst), (0, 0))
        self.assertEqual(fixed.follow()["status"], "failure")
        if proof.executable():
            proof.check([*trial.problems, *hidden.problems, *fixed.problems], timeout=TIME)

    def test_reports_are_detached_from_decisions(self):
        trial = self.result
        before = trial.files()
        report = trial.report()
        report["tree"][1][2][2] = False
        report["fixed_readings"].clear()
        report["settings"]["map"].clear()
        report["edge_times"].clear()
        report["binding"]["sources"].clear()
        trial.adaptive_model()["tree"][1][2][2] = False
        trial.record["adaptive"]["tree"][1][2][2] = False
        self.assertEqual(trial.follow("011")["status"], "failure")
        self.assertEqual(trial.files(), before)

    def test_old_read_menu_does_not_change_replay(self):
        project = self.project()
        count = len(project.window.graph.names)
        Resolution(project, self.raw, self.settings, ["full[0]@0=1"], timeout=TIME)
        self.assertEqual(len(project.window.graph.names), count)
        after = Resolution(project, self.raw, self.settings, OFFER, record=self.result.record)
        self.assertEqual(after.adaptive_model(), self.result.adaptive_model())

    def test_pre_edge_value_instructions(self):
        from contextlib import redirect_stdout
        from io import StringIO

        from wirewitness.cli import main

        args = [
            "resolve",
            str(EXAMPLES / "router.json"),
            str(ROUTER / "router.vcd"),
            "--scope",
            "router_tb",
            "--skip",
            "1",
            "--read",
            "lost@1=1",
            "--explore",
        ]
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(main(args), 0)
        self.assertIn("before the rising edge at VCD time 25000", out.getvalue())
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(main([*args, "--answers", "1", "--json"]), 0)
        record = json.loads(out.getvalue())
        self.assertEqual(record["sampling_phase"], "before_rising_edge")
        self.assertEqual(record["status"], "failure")
        self.assertNotIn("next", record)

    def test_null_replay_must_not_start_a_solver(self):
        from wirewitness.engine import write_files

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "null"
            files = {**self.result.files(), "resolution.json": b"null\n"}
            write_files(path, self.result.binding, files)
            with (
                patch(
                    "wirewitness.resolution.propose", side_effect=AssertionError("proposal on replay")
                ),
                patch(
                    "wirewitness.solver.Oracle.__init__",
                    side_effect=AssertionError("solver on replay"),
                ),
                self.assertRaisesRegex(Error, "Expected an object"),
            ):
                Resolution.replay(self.project(), self.raw, self.settings, OFFER, path, 1)

    def test_invalid_inputs(self):
        for menu in (["clk@0=1"], ["lane@0=1"], ["rst@0=1"], ["issue@2=1"], OFFER * 2):
            with self.subTest(menu=menu), self.assertRaises(Error):
                Resolution(self.project(), self.raw, self.settings, menu, timeout=TIME)
        with self.assertRaises(Limit):
            Resolution(self.project(), self.raw, self.settings, OFFER, timeout=0)

    @unittest.skipUnless(proof.executable(), "requires compiled Rattle checker")
    def test_repeat_and_mutation(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "evidence"
            self.result.save(path)
            with patch(
                "wirewitness.solver.Oracle.sat", side_effect=AssertionError("search on replay")
            ):
                replayed = Resolution.replay(
                    self.project(), self.raw, self.settings, OFFER, path, TIME
                )
            self.assertEqual(replayed.report(), self.result.report())
            for data, menu in ((self.raw + b"\n", OFFER), (self.raw, list(reversed(OFFER)))):
                with self.assertRaisesRegex(Error, "changed"):
                    Resolution.replay(self.project(), data, self.settings, menu, path, TIME)
            files = self.result.files()
            doc = json.loads(files["resolution.json"])
            doc["adaptive"]["adversary"][-1]["answers"].pop()
            files["resolution.json"] = canonical(doc)
            for name, content in {
                **files,
                "manifest.json": canonical(manifest(self.result.binding, files)),
            }.items():
                (path / name).write_bytes(content)
            with self.assertRaisesRegex(Error, "Adversary"):
                Resolution.replay(self.project(), self.raw, self.settings, OFFER, path, TIME)
            # Change one primary input without changing the recorded answer
            # bits. The concrete native row must fail by itself.
            bad = copy.deepcopy(self.result.record)
            run = bad["adaptive"]["rows"][0]["run"]
            run["in:0:issue"] = not run["in:0:issue"]
            candidate = Resolution(self.project(), self.raw, self.settings, OFFER, record=bad)
            with self.assertRaisesRegex(Error, "did not close"):
                candidate.certify(TIME)
