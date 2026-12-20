"""Channel references use small exhaustive functions and direct bit projections."""

from __future__ import annotations

import itertools
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from wirewitness import channel_graph as cg
from wirewitness import cli, proof
from wirewitness.channel import Channel
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import Project, read_files, write_files

TIME = 600
NATIVE = proof.executable()


def graph_rows(edges):
    # Give each edge a private context. Include even isolated sender words.
    rows = [[x, 10 + x, 0] for x in range(5)]
    for y, (x, z) in enumerate(edges):
        rows.extend([[x, y, 0], [z, y, 1]])
    return sorted(rows)


def reference(edges):
    # All assignments of one shared bit and of two bits to the five sender values.
    for width in range(4):
        if any(
            all(code[a] != code[b] for a, b in edges)
            for code in itertools.product(range(1 << width), repeat=5)
        ):
            break
    raw = min(mask.bit_count() for mask in range(8) if all((a ^ b) & mask for a, b in edges))
    return width, raw


class SmallGraphs(unittest.TestCase):
    def test_all_graphs_on_five_words(self):
        edges = list(itertools.combinations(range(5), 2))
        questions = []
        widths = [0] * 4
        for mask in range(1 << len(edges)):
            selected = [pair for k, pair in enumerate(edges) if mask >> k & 1]
            rows = graph_rows(selected)
            record = cg.solve(rows, 3, Budget(TIME))
            expected = reference(selected)
            self.assertEqual((record["width"], len(record["raw"])), expected)
            widths[record["width"]] += 1
            questions.extend(cg.check(rows, 3, record))
        self.assertEqual(widths, [1, 375, 647, 1])
        if NATIVE:
            self.assertEqual(len(proof.check(questions, timeout=TIME)), 2046)

    def test_clique_alone_cannot_exclude_one_bit_for_an_odd_cycle(self):
        rows = graph_rows([(0, 1), (1, 2), (2, 3), (3, 4), (0, 4)])
        record = cg.solve(rows, 3, Budget(TIME))
        self.assertEqual(record["width"], 2)
        self.assertEqual(len(record["clique"]), 2)
        self.assertEqual(cg.check(rows, 3, record)[-1].seeds.count(2), 3)
        with self.assertRaises(Limit):
            cg.solve(rows, 3, Budget(TIME, max_nodes=1))
        record["clique"] = [0, 1, 2]
        with self.assertRaisesRegex(Error, "clique"):
            cg.check(rows, 3, record)

    def test_duplicate_context_and_impossible_sender(self):
        rows = [[0, 0, 0], [0, 0, 1], [1, 0, 0]]
        plan = cg.solve(rows, 1, Budget(TIME))
        self.assertEqual(plan["hidden"], [0, 1])
        self.assertEqual(cg.check(rows, 1, plan), [])
        with self.assertRaisesRegex(Error, "conflict"):
            cg.check(rows, 1, {**plan, "hidden": [1, 2]})


def project(event="a && b && !stall", **changes):
    config = {
        "top": "unit",
        "sources": ["unit.sv"],
        "clock": "clk",
        "reset": {"signal": "rst", "active": 1},
        "observed": ["stall"],
        "event": event,
        **changes,
    }
    text = """module unit(input wire clk,rst,a,b,stall,input wire [3:0] bus,output reg flag);
always @(posedge clk) if(rst) flag<=0; else flag<=a&&b;
endmodule
"""
    return Project(config, {"unit.sv": text}, seconds=TIME)


@unittest.skipUnless(shutil.which("yosys"), "needs Yosys")
class SourceTests(unittest.TestCase):
    def test_two_events_share_one_bit(self):
        p = project()
        c = Channel(p, ["a", "b"], ["(a && b) && stall"])
        info = c.report()
        self.assertEqual(info["raw"], ["a", "b"])
        self.assertEqual(info["width"], 1)
        self.assertEqual(info["events"][0], p.spec.event)
        self.assertEqual(info["projected_rows"], 8)
        self.assertEqual(c.record["encoder"], [[0, 0], [1, 0], [2, 0], [3, 1]])
        self.assertEqual(len([q for q in c.problems if q.summary().get("kind") == "optimum"]), 2)
        info["raw"].append("foreign")
        record = c.record
        record["rows"].clear()
        self.assertEqual(len(c.rows), 8)
        self.assertEqual(c.report()["raw"], ["a", "b"])
        if NATIVE:
            c.certify(timeout=TIME)

    def test_bit_order_and_capacity(self):
        c = Channel(project("bus[2] && !stall"), ["bus"])
        self.assertEqual(c.sender, ["bus[3]", "bus[2]", "bus[1]", "bus[0]"])
        self.assertEqual(c.record["raw"], [1])
        self.assertEqual(c.record["width"], 1)
        self.assertTrue(all((k >> 2) & 1 == v for k, v in c.record["encoder"]))
        with self.assertRaisesRegex(Error, "combinational"):
            Channel(project(delay=1), ["a"])
        with self.assertRaises(Error):
            Channel(project(), ["a", "a"])
        with self.assertRaises(Error):
            Channel(project(), ["a"], ["a && b && !stall"])

    def test_hidden_and_free_and_reachable(self):
        hidden = Channel(project("a"), ["a"], ["b"])
        self.assertIsNone(hidden.report()["width"])
        self.assertIsNone(hidden.report()["raw"])
        self.assertIsNotNone(hidden.report()["hidden"])
        self.assertEqual(hidden.hardware(), {})
        self.assertEqual(hidden.problems[-1].summary()["kind"], "hidden")
        free = Channel(project("!stall"), ["a"])
        self.assertEqual(free.report()["width"], 0)
        self.assertEqual(free.record["raw"], [])
        if NATIVE:
            proof.check(hidden.problems + free.problems, timeout=TIME)
        if shutil.which("z3"):
            p = project("flag", start="reachable", observed=[])
            visible = Channel(p, ["flag"], timeout=TIME)
            self.assertEqual(visible.report()["control"]["reachable_states"], 2)
            self.assertEqual(visible.rows, [[0, 0, 0], [1, 0, 1]])
            with patch("wirewitness.reach.Oracle", side_effect=AssertionError("rediscovery")):
                Channel(p, ["flag"], record=visible.record)
            with self.assertRaisesRegex(Error, "domain"):
                Channel(p, ["flag"], record={**visible.record, "domain": None})

    @unittest.skipUnless(NATIVE, "needs Rattle")
    def test_multiple_sender_arguments_are_an_ordered_union(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            p = project("a", observed=[])
            config = folder / "design.json"
            config.write_bytes(canonical(p.cfg))
            (folder / "unit.sv").write_text(p.sources["unit.sv"])
            base = ["encode", str(config), "--timeout", str(TIME), "--no-eda", "--json"]
            for option, pins in [
                ("-o", ["--send", "a", "--send", "b"]),
                ("--replay", ["--send", "a", "b"]),
                ("--replay", ["--send", "a", "--send", "b"]),
            ]:
                with redirect_stdout(StringIO()) as output:
                    status = cli.main([*base, *pins, option, str(folder / "checked")])
                self.assertEqual(status, 0)
                report = json.loads(output.getvalue())
                self.assertEqual(
                    (report["sender"], report["raw"], report["width"]), (["a", "b"], ["a"], 1)
                )
                self.assertEqual(report["proof"], "rattle")

    @unittest.skipUnless(shutil.which("z3"), "needs Z3 for the wider pair")
    def test_wide_ambiguity_only_needs_a_pair(self):
        for bits in (9, 16):
            cfg = {"top": "wide", "sources": ["wide.sv"], "clock": "clk", "event": "b", "observed": []}
            text = f"module wide(input wire clk,b, input wire [{bits - 1}:0] a); endmodule"
            project = Project(cfg, {"wide.sv": text}, seconds=TIME)
            channel = Channel(project, ["a"], timeout=TIME)
            self.assertTrue(channel.hidden)
            self.assertEqual(channel.report()["row_scope"], "conflicting_pair")
            self.assertEqual(len(channel.rows), 2)
            self.assertEqual(channel.rows[0][:2], channel.rows[1][:2])
            self.assertEqual(len(channel.problems), 3)
            with patch("wirewitness.channel_table.Oracle", side_effect=AssertionError("no search")):
                replay = Channel(project, ["a"], record=channel.record)
            if NATIVE:
                replay.certify(timeout=TIME)
                wrong = channel.record
                wrong["witnesses"][1] = wrong["witnesses"][0]
                with self.assertRaisesRegex(Error, "did not close"):
                    Channel(project, ["a"], record=wrong).certify(timeout=TIME)

    @unittest.skipUnless(NATIVE, "needs Rattle")
    def test_replay_and_wrong_proposals(self):
        p = project()
        c = Channel(p, ["a", "b"])
        c.certify(timeout=TIME)
        forged = c.record
        forged["witnesses"][0] = forged["witnesses"][-1]
        with self.assertRaisesRegex(Error, "did not close"):
            Channel(p, ["a", "b"], record=forged).certify(timeout=TIME)
        omitted = c.record
        omitted["rows"].pop(0)
        omitted["witnesses"].pop(0)
        # Re-solve the *altered* table so that its coloring is locally valid.
        omitted.update(cg.solve(omitted["rows"], 2, Budget(TIME)))
        with self.assertRaisesRegex(Error, "did not close"):
            Channel(p, ["a", "b"], record=omitted).certify(timeout=TIME)
        costly = c.record
        costly["width"] = 2
        with self.assertRaisesRegex(Error, "did not close"):
            Channel(p, ["a", "b"], record=costly).certify(timeout=TIME)
        for key in ("raw", "encoder", "decoder", "inputs"):
            bad = c.record
            bad[key].pop()
            with self.assertRaises(Error):
                Channel(p, ["a", "b"], record=bad)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "bundle"
            c.save(path)
            with (
                patch.object(cg, "solve", side_effect=AssertionError("no optimization")),
                patch(
                    "wirewitness.channel_table.Oracle", side_effect=AssertionError("no enumeration")
                ),
            ):
                fresh = Channel.replay(p, ["a", "b"], [], path, eda=False, timeout=TIME)
                self.assertEqual(fresh.record, c.record)
                with self.assertRaises(Error):
                    Channel.replay(p, ["b", "a"], [], path, eda=False)
                files = read_files(path, c.binding)
                files["channel.json"] = canonical(None)
                bad = Path(d) / "null"
                write_files(bad, c.binding, files)
                with self.assertRaises(Error):
                    Channel.replay(p, ["a", "b"], [], bad, eda=False)
