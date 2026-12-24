"""Differential checks for encoded adjacent readings and synchronous delay RAM."""

from __future__ import annotations

import copy
import itertools
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from wirewitness import delay_ram, proof, spacing, temporal_code
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.plant import Plant
from wirewitness.spec import load_project


def model(rows):
    # Separate intermediate states for each pair of actual readings.
    moves = []
    out = [[], []]
    for x, y, hit in rows:
        middle = len(out)
        out[0].append(len(moves))
        out.append([len(moves) + 1])
        moves.extend([(0, x, hit, middle, 0), (middle, y, 0, 1, 0)])
    return SimpleNamespace(moves=moves, out=out, states=range(len(out)), ports=range(3), independent=0)


def run_nand(problem, assignment=0):
    values = []
    for seed in problem.seeds:
        if seed == 2:
            values.append(assignment & 1)
            assignment >>= 1
        else:
            values.append(seed)
    for a, b in problem.gates:
        values.append(1 - values[a] * values[b])
    return values[problem.root]


def accepts(rows, r):
    return all(bool(hit) == (y in r["one" if x in r["candidate"] else "zero"]) for x, y, hit in rows)


class Adjacent(unittest.TestCase):
    def test_all_partial_three_by_three_functions(self):
        # Independently enumerate binary partitions. Fix the first label
        # to zero to break complement symmetry. No graph coloring here.
        for entries in itertools.product((None, 0, 1), repeat=9):
            rows = [(i // 3, i % 3, v) for i, v in enumerate(entries) if v is not None]
            feasible = any(
                all(
                    len({v for x, y, v in rows if group[x] == c and y == w}) <= 1
                    for c in (0, 1)
                    for w in range(3)
                )
                for group in itertools.product((0, 1), repeat=3)
                if group[0] == 0
            )
            p = model(rows)
            try:
                r = delay_ram.factor(p, [m[1] for m in p.moves], 2, Budget())
            except Limit:
                self.assertFalse(feasible, entries)
            else:
                self.assertTrue(feasible and accepts(rows, r), entries)

    def test_resolver_checks_only_real_adjacencies(self):
        for rows in (
            [(0, 0, 0), (1, 1, 1)],
            [(0, 0, 0), (0, 0, 1)],
            [(0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 0)],
        ):
            p = model(rows)
            for groups in itertools.product([[], [0], [1], [0, 1]], repeat=3):
                r = dict(zip(("candidate", "zero", "one"), groups, strict=True))
                q = delay_ram.resolve_claim(p, [0], r, Budget())
                self.assertEqual(run_nand(q), int(not accepts(rows, r)))
        with self.assertRaisesRegex(Limit, "do not resolve"):
            delay_ram.factor(model([(0, 0, 0), (0, 0, 1)]), [0] * 4, 1, Budget())

    def test_every_total_three_by_three_function(self):
        # For total functions the distinct rows of the truth table are
        # exactly the distinguishable messages. Compare without a graph.
        for labels in itertools.product(range(8), repeat=3):
            rows = [(x, y, (k >> y) & 1) for x, k in enumerate(labels) for y in range(3)]
            p = model(rows)
            symbols = [m[1] for m in p.moves]
            try:
                r = delay_ram.factor(p, symbols, 2, Budget())
            except delay_ram.NeedsCode:
                self.assertEqual(len(set(labels)), 3)
                plan = temporal_code.discover(p, symbols, 2, Budget())
                code, checks = temporal_code.verify(p, [0, 1], symbols, plan, Budget())
                self.assertEqual(code.bits, 2)
                self.assertTrue(all(code.event(x, y) == e for x, y, e in rows))
                self.assertTrue(
                    all(not run_nand(q, i) for q in checks for i in range(1 << q.seeds.count(2)))
                )
            else:
                self.assertLessEqual(len(set(labels)), 2)
                self.assertTrue(accepts(rows, r))

    def test_odd_cycle_without_triangle_and_false_witnesses(self):
        rows = [(x, i, v) for i in range(5) for x, v in ((i, 0), ((i + 1) % 5, 1))]
        p = model(rows)
        symbols = [m[1] for m in p.moves]
        pins = [0, 1, 2]
        with self.assertRaises(delay_ram.NeedsCode):
            delay_ram.factor(p, symbols, 3, Budget())
        plan = temporal_code.discover(p, symbols, 3, Budget())
        code, checks = temporal_code.verify(p, pins, symbols, plan, Budget())
        self.assertEqual((len(plan["clique"]), code.bits), (2, 2))
        self.assertTrue(all(code.event(x, y) == e for x, y, e in rows))
        self.assertTrue(all(not run_nand(q, i) for q in checks for i in range(1 << q.seeds.count(2))))
        if proof.executable():
            proof.check(checks, timeout=180)
        pairs = temporal_code.relation(p, symbols, Budget())
        for forged in ((0, 3), (2, 3), (4, 5)):
            # Broken middle state, wrong first word or wrong second word.
            q = temporal_code.check_pairs(p, pins, {**pairs, (0, 0, 0): forged}, code, Budget())
            self.assertTrue(run_nand(q))
        broken = temporal_code.Code(code.bits, code.send, tuple(() for _ in code.accept))
        self.assertTrue(run_nand(temporal_code.check_pairs(p, pins, pairs, broken, Budget())))
        p = model([(0, 0, 0), (0, 0, 1)])
        with self.assertRaises(Limit):
            temporal_code.discover(p, [0] * 4, 1, Budget())

    def test_schedule_wrap_and_wrong_threshold(self):
        for d, prior in ((3, 0), (5, 3), (16, 1), (128, 128)):
            fill = d + prior
            width = (fill - 1).bit_length()
            record = {"address_bits": width, "stop": fill - 1, "distance": d - 2}
            q = delay_ram.schedule_claim(record, d, fill)
            self.assertEqual(q.seeds.count(2), width)
            self.assertFalse(any(run_nand(q, a) for a in range(1 << width)))
            for change in ({"stop": fill - 2}, {"distance": d - 3}, {"distance": d - 1}):
                bad = delay_ram.schedule_claim({**record, **change}, d, fill)
                self.assertTrue(run_nand(bad, (1 << width) - 1))


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class DelayRAM(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rtl = """module incoming(input clk,rst,x,y,output reg past_y);
           always @(posedge clk)
              if(rst) past_y<=0; else past_y<=y;
           endmodule"""
        config = {
            "top": "incoming",
            "sources": ["incoming.sv"],
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "event": "x ^ y",
            "observed": ["x", "past_y"],
        }
        cls.project = Project(config, {"incoming.sv": rtl}, seconds=240)

    def test_factor_xor_rearm_and_replay(self):
        h = Horizon(self.project, implement=5, lookback=2, delay_ram=True)
        m = h.ram
        self.assertEqual((m.delay, m.prior, m.fill, m.address_bits), (5, 2, 7, 3))
        self.assertTrue(m.when_zero and m.confirm)
        self.assertNotEqual(m.when_zero, m.confirm)
        for query in m.problems:
            self.assertFalse(run_nand(query))
        if not proof.executable():
            self.skipTest("requires Rattle")
        h.certify()
        eda = bool(shutil.which("iverilog") and shutil.which("vvp"))
        if eda:
            h.validate(240)
            self.assertEqual(h.eda["ring_relation"], "inductive_resolver_queue")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ring"
            h.save(path)
            with patch.object(delay_ram, "factor", side_effect=AssertionError):
                restored = Horizon.replay(self.project, path, eda=eda)
            self.assertEqual(h.record, restored.record)
            self.assertEqual(h.hardware(), restored.hardware())

    def test_reject_altered_maps_address_and_mode(self):
        h = Horizon(self.project, implement=6, delay_ram=True)
        m = h.ram
        for change in (
            {"candidate": [4]},
            {"zero": [2, 1]},
            {"distance": False},
            {"address_bits": 2},
            {"stop": 8},
            {"unknown": 1},
        ):
            with self.assertRaises(Error):
                Horizon(self.project, {**h.record, "ram": {**m.record, **change}})
        for kw in (
            {"implement": 1},
            {"implement": 3, "compact": True},
            {"implement": 4, "pulse_block": 2},
        ):
            with self.assertRaises(Error):
                Horizon(self.project, **kw, delay_ram=True)
        for i, change in [
            (0, {"zero": m.confirm}),
            (0, {"one": []}),
            (1, {"stop": 0}),
            (1, {"distance": 0}),
        ]:
            r = {**m.record, **change}
            broken = delay_ram.DelayedRAM(h.plant, m.chosen, 6, 0, Budget(), record=r)
            q = broken.problems[i]
            self.assertTrue(run_nand(q))
            if proof.executable():
                with self.assertRaisesRegex(Error, "did not close"):
                    proof.check([q], [[0]], timeout=180)
        mutated = copy.deepcopy(h.record)
        mutated["pulse"] = {}
        with self.assertRaises(Error):
            Horizon(self.project, mutated)
        m.record["candidate"].clear()
        with self.assertRaisesRegex(Error, "proof subject"):
            h.hardware()

    def test_serv_control_and_coded_resolver(self):
        # Transcribe the controller equations independently of the plant
        # extractor and of the SERV AnTT model. Use all legal adjacencies.
        spec = Path(__file__).resolve().parents[1] / "integration/serv/stray.json"
        project = Project(*load_project(spec), seconds=240)
        h = Horizon(project, implement=64, lookback="finite", delay_ram=True)
        m, code = h.ram, h.ram.code
        self.assertEqual(
            m.stats()["pending_code"], {"bits": 2, "raw_bits": 3, "messages": 3, "clique": [0, 1, 4]}
        )
        self.assertEqual((m.fill, m.address_bits, m.chosen), (64, 6, [1, 3, 4]))
        self.assertEqual(
            [x["net"] for x in m.pins], ["i_ibus_adr[2]", "o_wb_ibus_adr[2]", "o_wb_ibus_cyc"]
        )
        self.assertEqual(
            h.record["plant"]["inputs"],
            ["in:0:" + s for s in ("i_ibus_adr[1]", "i_ibus_adr[2]", "i_ibus_cyc", "i_wb_ibus_ack")],
        )
        self.assertEqual(
            h.record["menu"]["signals"],
            ["i_ibus_adr[1]", "i_ibus_adr[2]", "i_wb_ibus_ack", "o_wb_ibus_adr[2]", "o_wb_ibus_cyc"],
        )
        edges = []
        for phase, a2, a1, ack, cyc in itertools.product(range(2), repeat=5):
            advance = ack & a1
            bus = a1 + 2 * a2 + 4 * ack + 8 * (phase ^ a2) + 16 * cyc
            word = a1 + 2 * a2 + 4 * cyc + 8 * ack
            edges.append([phase, bus, advance & (1 - cyc), phase ^ advance, word])
        self.assertEqual(sorted(edges), sorted(h.record["plant"]["moves"]))

        def probe(b):
            return (b >> 1 & 1) + (b >> 2 & 6)

        self.assertEqual(code.send, (0, 1, 1, 0, 2, 2, 2, 2))
        self.assertEqual(code.accept, ((1, 2, 5, 6), (0, 3, 4, 7), (), ()))
        pairs = [
            (probe(b), probe(t), hit)
            for (_, b, hit, q, _), (r, t, *_) in itertools.product(edges, repeat=2)
            if q == r
        ]
        self.assertEqual((len(pairs), len(set(pairs))), (512, 64))
        self.assertTrue(all(code.event(x, y) == hit for x, y, hit in pairs))
        for bit in (1, 2, 4):
            self.assertTrue(
                any(
                    x ^ u == bit and y == v and a != b
                    for (x, y, a), (u, v, b) in itertools.product(set(pairs), repeat=2)
                )
            )
        self.assertEqual(len(m.problems), 4)
        for q in m.problems:
            self.assertFalse(any(run_nand(q, a) for a in range(1 << q.seeds.count(2))))
        for field, value in (
            ("raw", [0, 1]),
            ("width", True),
            ("width", 1),
            ("hidden", [0, 1]),
            ("clique", [0, 3]),
            ("encoder", [[x, 0] for x in range(8)]),
            ("decoder", []),
            ("other", None),
        ):
            rec = copy.deepcopy(h.record)
            rec["ram"]["channel"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(Error):
                Horizon(project, rec)
        if proof.executable():
            h.certify()
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "handoff"
                h.save(folder)
                with (
                    patch.object(temporal_code, "discover", side_effect=AssertionError),
                    patch.object(delay_ram, "factor", side_effect=AssertionError),
                ):
                    restored = Horizon.replay(project, folder, eda=False)
                self.assertEqual(restored.hardware(), h.hardware())
        m.record["channel"]["encoder"][0][1] = 1
        with self.assertRaisesRegex(Error, "proof subject"):
            h.hardware()

    def test_first_word_projection_before_deduplication(self):
        path = Path(__file__).resolve().parents[1] / "integration/serv/stray.json"
        p = Plant(Project(*load_project(path)), budget=Budget())
        chosen, symbols = p.project(p.mask([0]))
        # Compress one raw bit away before the join. Every retained row
        # can still have a good witness, while some real rows vanish.
        for wrong in (
            [1 if x == 2 else x for x in symbols],
            [(x & 4) | ((x ^ (x >> 1)) & 1) for x in symbols],
        ):
            plan = temporal_code.discover(p, wrong, 3, Budget())
            with self.assertRaisesRegex(Error, "Probe words disagree"):
                temporal_code.verify(p, chosen, wrong, plan, Budget())

    def test_reject_projected_column_and_install_on_right_design(self):
        path = Path(__file__).resolve().parents[1] / "integration/serv/stray.json"
        cfg, sources = load_project(path)
        cfg["observed"].extend(["i_wb_ibus_rdt[0]", "o_wb_ibus_cyc"])
        cfg["candidates"] = []
        project = Project(cfg, sources)
        p = Plant(project, budget=Budget(), independent=True)
        self.assertEqual(p.independent, 2)
        for columns in ([0, 1, 2, 3], [0, -1], [2, 2], [True, 0], [4]):
            with self.assertRaisesRegex(Error, "column"):
                delay_ram.DelayedRAM(p, columns, 3, 0, Budget())
            with self.assertRaisesRegex(Error, "column"):
                spacing.Spaced(p, columns, 3, 0, Budget(), cap=3)
        with self.assertRaisesRegex(Error, "projected independent"):
            p.check_pins([], [{"net": "i_wb_ibus_rdt[0]"}])
        h = Horizon(project, implement=3, delay_ram=True, independent=True)
        self.assertEqual(h.ram.chosen, [0, 2, 3])
        files = h.hardware()
        self.assertEqual(files, h.ram.files(project.fresh()))
        other = Project(
            cfg,
            {
                k: v.replace(
                    "else if(i_wb_ibus_ack & i_ibus_adr[1])", "else if(!i_wb_ibus_ack & i_ibus_adr[1])"
                )
                for k, v in sources.items()
            },
        )
        self.assertNotEqual(project.binding["netlist"], other.binding["netlist"])
        with self.assertRaisesRegex(Error, "Project or RTL changed"):
            h.ram.files(other)
        with self.assertRaisesRegex(Error, "Project or RTL changed"):
            h.ram.validate(other, files, 60)
        if not shutil.which("iverilog") or not shutil.which("vvp"):
            self.skipTest("requires Icarus")
        # Keep the ACK fault fixed and toggle only the invisible payload
        # in the following cycle. Both runs must report the same event.
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp)
            for name in ("monitor.sv", "attached.sv"):
                (wd / name).write_text(files[name])
            subprocess.run(
                [
                    "iverilog",
                    "-g2012",
                    "-s",
                    "serv_probe",
                    "-o",
                    "sim",
                    str(path.with_name("serv_aligner.v")),
                    "monitor.sv",
                    "attached.sv",
                    str(Path(__file__).resolve().with_name("serv_probe.sv")),
                ],
                cwd=wd,
                check=True,
                timeout=45,
            )
            subprocess.run(["vvp", "sim"], cwd=wd, check=True, timeout=45)

    def test_report_and_replay_inputs_do_not_own_the_proof(self):
        path = Path(__file__).resolve().parents[1] / "integration/serv/stray.json"
        p = Project(*load_project(path))
        record = Horizon(p, implement=3, delay_ram=True).record
        h = Horizon(p, record)
        one = h.report()
        one["bands"][-1]["selected"].clear()
        one["monitor"]["pins"].clear()
        record["frontier"]["bands"][-1]["selected"].clear()
        self.assertEqual(h.report()["bands"][-1]["selected"], [0])
        self.assertEqual(len(h.report()["monitor"]["pins"]), 3)
        h.frontier["bands"][-1]["selected"].clear()
        with self.assertRaisesRegex(Error, "proof subject"):
            h.report()
        with self.assertRaisesRegex(Error, "proof subject"):
            h.certify()

    def test_axil_contract(self):
        path = Path(__file__).resolve().parents[1] / "integration/axil_write/payload.json"
        h = Horizon(Project(*load_project(path)), implement=128, lookback="finite", delay_ram=True)
        m = h.report()["monitor"]
        self.assertEqual((m["candidate"], m["confirm_one"], m["confirm_zero"]), ([6, 7], [0], []))
        self.assertEqual((m["address_bits"], m["register_bits"], m["ram_bits"]), (7, 11, 128))
        self.assertEqual(m["kind"], "ram")
