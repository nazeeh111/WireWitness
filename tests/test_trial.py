"""Test the observation model, saved proof obligations and emitted hardware."""

import itertools
import json
import shutil
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from trial_cases import stress_cases, two_state_cases

from wirewitness import proof, replay, trial_readings, trial_separation
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import Project
from wirewitness.spec import load_project, nets
from wirewitness.trial import Trial, _read_plan
from wirewitness.trial_claims import clock_bound, minimum_raw, passes, separation, witnesses
from wirewitness.trial_model import Campaign, differences
from wirewitness.trial_search import drive, plan

ROOT = Path(__file__).resolve().parents[1]
Z3 = bool(shutil.which("z3"))
EDA = Z3 and all(shutil.which(name) for name in ("yosys", "iverilog", "vvp"))
PAIR = bool(proof.executable() and replay.executable(proof.executable()))


def closes(question):
    """Literal reference evaluation restricted to the small tasks below."""
    free = [i for i, v in enumerate(question.seeds) if v == 2]
    if len(free) > 16:
        raise ValueError("Use the native checker on larger inputs")
    for bits in itertools.product((0, 1), repeat=len(free)):
        values = list(question.seeds)
        for i, b in zip(free, bits, strict=True):
            values[i] = b
        for a, b in question.gates:
            values.append(1 - (values[a] & values[b]))
        if values[question.root]:
            return False
    return True


def prices(c, m, bound):
    return clock_bound(
        c,
        m["prices"],
        m["credit"],
        m["weight"],
        max(m["allowance"] or 0, len(m["raw_cover"])),
        bound,
        m["corrections"],
    )


def trial_fixture(name):
    return Project(*load_project(ROOT / "examples/trial" / name / "project.json"))


def binary_rival(c, steps, f):
    sticky = 0
    for s in steps:
        if s is None:
            sticky = 0
            continue
        out = (f >> s["word"]) & 1
        sticky |= out
        if s["raw"] and s["alarm"] != out or s["read"] and s["sticky"] != sticky:
            return True
    return False


def redundant():
    # No productive observation is possible on the second or third one.
    # A viable lower bound still needs the edge spending a raw read there.
    moves = [(i, 1, 1, i + 1, 0) for i in range(3)] + [(3, 0, 0, 3, 0)]
    c = Campaign(1, [0], moves, "boolean")
    rows = [[0, 7, 0, 4], [3, 1, 0, 3], [0, 1, 0, 2], [5, 1, 0, 2], [5, 1, 1, 2]]
    return c, rows


class ModelTests(unittest.TestCase):
    def test_all_small_transducers(self):
        checked = 0
        for moves, cost in two_state_cases():
            usable = moves if any(m[3] for m in moves[:2]) else moves[:2]
            for family in ("cube", "boolean"):
                c = Campaign(1, [0], usable, family)
                for cap in range(cost[0] + 1):
                    path, _, _ = drive(
                        c, [0] * c.required, [0] * len(c.nodes), 0, cap, Budget(30), 5000
                    )
                    if cap < cost[0]:
                        self.assertIsNone(path)
                        continue
                    packing = trial_separation.choose(c)
                    k = trial_separation.check(c, packing)
                    self.assertTrue(closes(separation(c, packing)))
                    # With two legal words a single reading covers both
                    # singleton errors only along a quiet two-word prefix.
                    if len(c.table) == 2:
                        refs = {s: set() for s in (0, 1)}
                        roots = {(0, 0)}
                        queue = list(roots)
                        while queue:
                            s, mask = queue.pop()
                            for src, w, _, t, _ in usable:
                                if src != s:
                                    continue
                                after = mask | (1 << w)
                                refs[t].add(after)
                                if (t, after) not in roots:
                                    roots.add((t, after))
                                    queue.append((t, after))
                        both = not any(c.table.values()) and any(3 in x for x in refs.values())
                        self.assertEqual(k, 1 if both else 2)
                    steps = c.play(path)
                    self.assertEqual((sum(r for _, r in path), len(path)), cost)
                    for f in range(4):
                        if any((f >> w) & 1 != y for w, y in c.table.items()):
                            self.assertTrue(binary_rival(c, steps, f))
                    checked += 1
        self.assertEqual(checked, 2048)

    def test_negative_raw_and_extra_edges(self):
        c, rows = redundant()
        p, h = [1, 0, 1], [0] * len(c.nodes)
        self.assertEqual(c.clocks(p, h, 0, 1), 3)
        self.assertTrue(closes(clock_bound(c, p, h, 0, 1, 5, rows)))
        self.assertFalse(closes(clock_bound(c, p, h, 0, 1, 6, rows)))
        self.assertFalse(closes(clock_bound(c, p, h, 0, 1, 5, rows[:-1])))
        self.assertTrue(closes(minimum_raw(c, 1)))
        self.assertFalse(closes(minimum_raw(c, 2)))
        steps = c.play([[-1, 0], [0, 0], [1, 0], [2, 0], [3, 1]])
        self.assertTrue(closes(passes(c, steps)))
        steps[-1]["raw"] = False
        self.assertFalse(closes(passes(c, steps)))

    def test_one_site_cannot_pay_twice(self):
        # Two singleton witnesses at two low readings. Repeated coverage
        # at the unselected suffix invalidates a claimed packing.
        c = Campaign(1, [0], [(0, i, 0, 0, i) for i in (0, 1)], "boolean")
        steps = c.play([[-1, 0], [0, 0], [-1, 0], [1, 0], [-1, 0], [0, 0], [1, 0]])
        examples = trial_readings.apply(c, steps, [[3, [0]], [7, [1]]])
        self.assertTrue(closes(witnesses(c, steps, examples)))
        self.assertEqual(sum(x["packed"] for x in examples), 1)
        self.assertTrue(closes(passes(c, steps)))
        with self.assertRaisesRegex(Error, "deletion witness"):
            trial_readings.apply(c, steps, [[3, [0]], [7, [0]]])
        for x in examples:
            x["packed"] = True
        self.assertFalse(closes(witnesses(c, steps, examples)))

    def test_reject_repeated_rival_before_expansion(self):
        c = Campaign(0, [0], [(0, 0, 0, 0, 0)], "boolean")
        steps = c.play([[-1, 0], [0, 0]] * 32)
        with (
            patch.object(trial_readings, "different", side_effect=AssertionError("expanded")),
            self.assertRaisesRegex(Error, "Repeated deletion witness"),
        ):
            trial_readings.apply(c, steps, [[4 * i + 3, [0]] for i in range(32)])
        with patch.object(trial_readings, "MAX_RESPONSES", 32):
            with self.assertRaisesRegex(Limit, "clock and rival"):
                trial_readings.apply(c, steps, [[3, [0]]])
            with self.assertRaisesRegex(Limit, "clock and rival"):
                trial_readings.propose(c, steps, Budget(20))

    def test_marks_distinguish_alternative_prefixes(self):
        # Words 0 and 1 merge into the same state but never occur together
        # while the reference is low. Word 2 raises the latch.
        rows = [(0, 0, 0, 1, 0), (0, 1, 0, 1, 1), (1, 2, 1, 1, 0)]
        c = Campaign(2, [0], rows, "boolean")
        doc = trial_separation.choose(c)
        self.assertEqual(doc, {"groups": [0, 1, 2], "marks": [0, 4]})
        self.assertEqual(trial_separation.check(c, doc), 3)
        self.assertTrue(closes(separation(c, doc)))
        for marks in ([5, 4], [0, 1], [0, 5], [2, 4]):
            forged = dict(doc, marks=marks)
            with self.assertRaises(Error):
                trial_separation.check(c, forged)
            self.assertFalse(closes(separation(c, forged)))
        # A new false positive at state 1 would share a sticky sample
        # with an earlier one. Test this independently of reachability.
        other = Campaign(2, [0], [*rows, (1, 1, 0, 1, 1)], "boolean")
        with self.assertRaisesRegex(Error, "sticky reading"):
            trial_separation.check(other, doc)
        self.assertFalse(closes(separation(other, doc)))
        with self.assertRaisesRegex(Error, "separated rivals"):
            trial_separation.check(c, dict(doc, groups=[0, 0]))

    def test_compact_marks_against_decoded_sets(self):
        def decode(k, tag):
            if tag == k + 2:
                return None
            if tag == k + 1:
                return set(range(1, k + 1))
            return {tag} if tag else set()

        tested = accepted = conservative = 0
        for k in (1, 2, 3):
            for w, hit in itertools.product(range(4), (0, 1)):
                rows = [(0, 4, 1, 1, 4)]
                rows.extend((0, i, 1, 0, i) for i in range(4) if i != w)
                rows.append((1, w, hit, 2, w))
                c = Campaign(3, [0], rows, "boolean")
                for a, b in itertools.product(range(k + 3), repeat=2):
                    cert = {"groups": list(range(k)), "marks": [0, a, b]}
                    before, after = decode(k, a), decode(k, b)
                    fired = {w + 1} if w < k else set()
                    safe = (
                        hit
                        or before is None
                        or (
                            after is not None
                            and before | fired <= after
                            and all(i == j for i in before for j in fired)
                        )
                    )
                    tested += 1
                    try:
                        trial_separation.check(c, cert)
                    except Error:
                        self.assertFalse(closes(separation(c, cert)))
                        if safe:
                            # Mixed and singleton denote the same set when k=1.
                            self.assertEqual(k, 1)
                            conservative += 1
                    else:
                        accepted += 1
                        self.assertTrue(safe)
                        self.assertTrue(closes(separation(c, cert)))
        self.assertEqual((tested, accepted, conservative), (616, 440, 5))

    def test_not_every_lower_bound_is_tight(self):
        # After reset choose one word, then a second word which repeats.
        # Every pair of single-entry faults shares a sticky reading. No
        # reading sees all three. The packing proves just one, but two
        # suffice and are necessary.
        rows = [(0, w, 0, w + 1, w) for w in range(3)]
        for w in range(3):
            rows.extend((w + 1, v, 0, v + 4, v) for v in range(3) if v != w)
        rows.extend((w + 4, w, 0, w + 4, 0) for w in range(3))
        c = Campaign(2, [0], rows, "boolean")
        self.assertEqual(trial_separation.check(c, trial_separation.choose(c)), 1)
        steps = c.play([[-1, 0], [0, 0], [3, 0], [-1, 0], [2, 0]])
        self.assertEqual(len(trial_readings.selected(steps)), 2)
        self.assertTrue(closes(passes(c, steps)))
        for first, second in itertools.permutations(range(3), 2):
            missing = next(iter({0, 1, 2} - {first, second}))
            self.assertEqual(((1 << first) | (1 << second)) & (1 << missing), 0)

    def test_only_one_reset_image_and_combinational_events(self):
        with self.assertRaisesRegex(Error, "one reset image"):
            Campaign(1, [0, 1], [], "boolean")
        with self.assertRaisesRegex(Error, "more than"):
            Campaign(1, [0], [(0, 0, 0, 0, 0), (0, 0, 1, 0, 1)], "cube")
        with self.assertRaisesRegex(Error, "signed conjunction"):
            differences(2, {0: 0, 1: 1, 2: 1, 3: 0}, "cube")
        with self.assertRaisesRegex(Limit, "legal pin words"):
            Campaign(9, [0], [(0, i, 0, 0, i) for i in range(257)], "boolean")

    def test_unit_fees_skip_solver_only_on_a_tight_walk(self):
        c = Campaign(3, [0], [(0, i, int(i == 7), 0, i) for i in range(8)], "boolean")
        with patch("wirewitness.trial_search._solve", side_effect=AssertionError("solver")):
            record, _ = plan(c, Budget(30))
        steps, lower = _read_plan(c, record)
        self.assertEqual((lower, len(steps), record["corrections"]), (9, 9, []))
        self.assertTrue(closes(prices(c, record, lower)))
        self.assertTrue(closes(passes(c, steps)))
        with patch("wirewitness.trial_search.prices", side_effect=Limit("needs prices")):
            # The first word is forced to repeat before the second can occur.
            repeat = Campaign(1, [0], [(0, 0, 0, 1, 0), (1, 0, 0, 2, 0), (2, 1, 1, 0, 0)], "boolean")
            with self.assertRaisesRegex(Limit, "needs prices"):
                plan(repeat, Budget(30))

    def test_drive_limits_and_solver_budget(self):
        c = Campaign(1, [0], [(0, 0, 0, 1, 0), (1, 1, 1, 0, 0)], "boolean")
        from wirewitness import trial_search

        with (
            patch.object(trial_search, "execute", side_effect=AssertionError("launched solver")),
            self.assertRaisesRegex(Limit, "solver calls"),
        ):
            trial_search.prices(c, Budget(10, max_calls=0), 0)
        with patch.object(trial_search, "prices", return_value=([1, 1, 0], [0] * len(c.nodes), 0)):
            rec, expanded = plan(c, Budget(10), limit=0)
        self.assertEqual(expanded, 0)
        self.assertEqual(len(rec["path"]), 3)
        self.assertEqual(_read_plan(c, rec)[1], 3)

    def test_corrupt_schedules(self):
        c, rows = redundant()
        for bad in (rows + [rows[0]], rows[1:], [[0, 7, False, 4]], [[0, 0, 0, 1]], [[2, 7, 0, 2]]):
            with self.assertRaises(Error):
                c.corrections(3, bad, 1)
        for path in ([], [[0, 0]], [[-1, 0], [2, 0]], [[-1, 0], [0, 0]], [[-1, 0], [0, False]]):
            with self.assertRaises(Error):
                c.play(path)
        with self.assertRaisesRegex(Error, "potential"):
            c.clocks([20, 0, 0], [0] * len(c.nodes), 0, 1)

    def test_minimal_cube_differences(self):
        cases = 0
        for width in range(4):
            universe = range(1 << width)
            tables = {0}
            for choices in itertools.product((-1, 0, 1), repeat=width):
                tables.add(
                    sum(
                        1 << w
                        for w in universe
                        if all(sign < 0 or ((w >> j) & 1) == sign for j, sign in enumerate(choices))
                    )
                )
            for legal in range(1 << len(universe)):
                domain = {w for w in universe if legal >> w & 1}
                family = {t & legal for t in tables}
                for f in family:
                    wrong = {other ^ f for other in family - {f}}
                    minimal = {a for a in wrong if not any(a != b and a & b == b for b in wrong)}
                    groups = differences(width, {w: (f >> w) & 1 for w in domain}, "cube")
                    self.assertEqual({sum(1 << w for w in g) for g in groups}, minimal)
                    cases += 1
        self.assertEqual(cases, 2996)

    @unittest.skipUnless(Z3, "requires Z3 proposals")
    def test_stress_and_fallback(self):
        cases = 0
        for name, width, moves, cube, boolean in stress_cases():
            for family, cost in (("boolean", boolean), ("cube", cube)):
                with self.subTest(case=name, family=family):
                    c = Campaign(width, [0], moves, family)
                    m, _ = plan(c, Budget(60))
                    steps, bound = _read_plan(c, m)
                    self.assertEqual((sum(r for _, r in m["path"]), len(steps)), cost)
                    self.assertEqual(bound, len(steps))
                    self.assertTrue(closes(prices(c, m, bound)))
                    self.assertFalse(closes(prices(c, m, bound + 1)))
                    if m["corrections"]:
                        bad = deepcopy(m)
                        next(
                            row
                            for row in bad["corrections"]
                            if row[0:3] == [c.start, (1 << c.required) - 1, 0]
                        )[3] += 1
                        self.assertFalse(closes(prices(c, bad, bound)))
                    if c.missing:
                        self.assertTrue(closes(minimum_raw(c, cost[0])))
                        self.assertFalse(closes(minimum_raw(c, cost[0] + 1)))
                    if c.family == "boolean" or c.width <= 7:
                        self.assertTrue(closes(passes(c, steps)))
                    chosen = trial_readings.propose(c, steps, Budget(60))
                    explained = trial_readings.apply(c, steps, chosen)
                    self.assertTrue(closes(witnesses(c, steps, explained)))
                    self.assertTrue(closes(passes(c, steps)))
                    for x in explained:
                        self.assertEqual(
                            trial_readings.different(steps, x["flips"])
                            & trial_readings.selected(steps),
                            {2 * (x["edge"] - 1) + int(x["signal"] == "sticky")},
                        )
                    alt, _ = plan(c, Budget(60), 0)
                    slower, lower = _read_plan(c, alt)
                    self.assertLessEqual(lower, bound)
                    self.assertGreaterEqual(len(slower), bound)
                    self.assertEqual(sum(r for _, r in alt["path"]), cost[0])
                    if name == "triangle" and family == "cube":
                        self.assertLess(lower, len(slower))
                    cases += 1
        self.assertEqual(cases, 30)


@unittest.skipUnless(EDA, "requires Yosys, Z3 and Icarus")
class RTLTests(unittest.TestCase):
    def test_unusual_bus_ranges(self):
        cfg = {
            "top": "dut",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "sources": ["dut.sv"],
            "event": "hit",
            "observed": ["cmd"],
            "start": "reachable",
        }
        with self.assertRaises(Error):
            nets(["cmd[-1]"], "observed")
        for rng in ("[-1:0]", "[0:-1]", "[3:4]", "[4:3]"):
            src = {
                "dut.sv": f"module dut(input clk,rst,input {rng} cmd,output hit); assign hit=^cmd; endmodule\n"
            }
            project = Project(cfg, src)
            saved = project.fresh().search(Budget(120), full_model=True)
            for origin in (None, saved.record):
                result = Trial(project, origin=origin)
                record = json.loads(canonical(result.record))
                with (
                    patch("wirewitness.trial.plan", side_effect=AssertionError("planned again")),
                    patch(
                        "wirewitness.solver.Oracle.__init__", side_effect=AssertionError("queried Z3")
                    ),
                ):
                    again = Trial(project, record=record)
                    self.assertEqual(again.files(), result.files())
                    self.assertEqual(again.report()["clocks"], 6)
            again.validate(120)

    def test_wide_cube(self):
        cfg = {
            "top": "decode",
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "sources": ["decode.sv"],
            "event": "hit",
            "observed": ["pins"],
            "start": "reachable",
        }
        rtl = """module decode(input clk, rst, input [4:0] addr,
                     output [15:0] pins, output hit);
        for (genvar i = 0; i < 16; i = i + 1)
            assign pins[i] = addr != i;
        assign hit = &pins;
        endmodule
        """
        project = Project(cfg, {"decode.sv": rtl})
        trial = Trial(project, family="cube")
        self.assertEqual((len(trial.c.table), len(trial.steps), trial.lower), (17, 18, 18))
        query = next(p for p in trial.problems if p.label.startswith("No wrong cube"))
        self.assertIsNotNone(query.advice)
        self.assertEqual(query.summary(), passes(trial.c, trial.steps).summary())
        trial.validate(120)
        if PAIR:
            trial.certify()
            with patch("wirewitness.proposal.propose", side_effect=AssertionError("search")):
                repeated = Trial(project, record=trial.record)
                repeated.certify(trees=trial.trees)
                self.assertEqual(repeated.files(), trial.files())
            query.advice = [0]
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([query])

    def test_raw_tradeoff(self):
        p = trial_fixture("reserve")
        for allowance, paid, clocks in [(None, 1, 9), (0, 1, 9), (1, 1, 9), (2, 2, 5)]:
            trial = Trial(p, allowance=allowance, family="cube")
            r = trial.report()
            self.assertEqual(
                (len(r["raw_edges"]), r["clock_lower"], r["clocks"]), (paid, clocks, clocks)
            )
            self.assertEqual(r["minimum_raw"], 1)
            self.assertEqual(r["read_lower_on_drive"], 3)
            self.assertTrue(r["read_optimal_on_drive"])
            self.assertTrue(r["read_optimal"])
            self.assertEqual(len(r["separated_flips"]), 3)
            self.assertEqual(len(r["readings"]), 3)
            self.assertEqual(len(r["sticky_edges"]), 3 - paid)
            self.assertEqual(r["status"] == "over_budget", allowance == 0)
            trial.validate(120)

    @unittest.skipUnless(PAIR, "requires both Rattle programs")
    def test_native_replay_and_rehashed_changes(self):
        from wirewitness.engine import manifest, read_files

        p = trial_fixture("coverage")
        x = Trial(p, family="cube")
        x.certify()
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "trial"
            x.save(out)
            with patch("wirewitness.solver.Oracle.__init__", side_effect=AssertionError("search")):
                before = Trial.replay(p, out, 120)
                self.assertEqual(before.files(), x.files())
            data = read_files(out, p.binding)

            def tamper(k, body):
                (out / k).write_bytes(body)
                (out / "manifest.json").write_bytes(canonical(manifest(p.binding, {**data, k: body})))
                with self.assertRaises(Error):
                    Trial.replay(p, out, 120)
                (out / k).write_bytes(data[k])
                (out / "manifest.json").write_bytes(canonical(manifest(p.binding, data)))

            tamper("report.html", data["report.html"] + b"<script></script>")
            tamper("monitor.sv", data["alternative.sv"])
            tamper("trial.sv", data["trial.sv"].replace(b"!==", b"==="))
            tamper("closed.ww", data["closed.ww"] + b"\n")
            doc = json.loads(data["trial.json"])
            doc["plan"]["path"][0] = [0, 0]
            tamper("trial.json", canonical(doc))
            doc = json.loads(data["trial.json"])
            doc["separation"]["marks"] = [len(doc["separation"]["groups"]) + 2] * len(
                doc["separation"]["marks"]
            )
            tamper("trial.json", canonical(doc))
            receipt = json.loads(data["proof.json"])
            receipt.pop("replay_sha256")
            tamper("proof.json", canonical(receipt))

    @unittest.skipUnless(PAIR, "requires both Rattle programs")
    def test_native_sparse_rejection(self):
        c, rows = redundant()

        def question(rs, lower):
            return clock_bound(c, [1, 0, 1], [0] * len(c.nodes), 0, 1, lower, rs)

        table = Campaign(1, [0], [(0, 0, 0, 0, 0), (0, 1, 0, 0, 1)], "boolean")
        proof.check([question(rows, 5), separation(table, trial_separation.choose(table))])
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([separation(table, {"groups": [0, 1], "marks": [3]})])
        for goal in (question(rows[:-1], 5), question(rows, 6), minimum_raw(c, 2)):
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([goal])


if __name__ == "__main__":
    unittest.main()
