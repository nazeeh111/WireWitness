"""Independent pulse histories, optimal partitions and deliberately broken evidence."""

from __future__ import annotations

import copy
import itertools
import shutil
import tempfile
import unittest
from collections import deque
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from wirewitness import proof, spacing
from wirewitness.common import Budget, Error, Limit
from wirewitness.engine import Project
from wirewitness.horizon import Horizon
from wirewitness.spec import load_project

TIME = 480
PROJECT = Path(__file__).resolve().parents[1] / "integration/axil_write/payload.json"


def evaluate(p, bits=()):
    values = iter(bits)
    v = [next(values) if x == 2 else x for x in p.seeds]
    for a, b in p.gates:
        v.append(1 - v[a] * v[b])
    return v[p.root]


def slices(n, cap):
    if n == 0:
        yield ()
        return
    for k in range(1, min(cap, n) + 1):
        for parts in slices(n - k, cap):
            yield k, *parts


def words(n, gap):
    for row in itertools.product("01", repeat=n):
        pos = [i for i, b in enumerate(row) if b == "1"]
        if all(y - x >= gap for x, y in itertools.pairwise(pos)):
            yield int("".join(row) or "0", 2)


class LocalCoding(unittest.TestCase):
    def test_integer_recurrence_and_optimal_partition(self):
        for gap in (1, 2, 3, 4, 8, 12):
            for length in range(1, 11):
                card = spacing.cardinalities(length, gap)
                self.assertEqual(card[-1], len(list(words(length, gap))))
                self.assertFalse(evaluate(spacing.number_claim(card, gap)))
                for cap in (1, 3, 10):
                    chosen, lower = spacing.choose_blocks(card, cap)
                    allowed = [
                        row
                        for row in slices(length, cap)
                        if all(card[k] <= spacing.MAX_ENTRIES for k in row)
                    ]

                    def price(row, card=card):
                        return sum((card[k] - 1).bit_length() for k in row)

                    self.assertIn(tuple(chosen), allowed)
                    self.assertEqual(price(chosen), min(map(price, allowed)))
                    self.assertEqual(price(chosen), lower[-1])
                    rec = {"counts": card, "cap": cap, "potential": lower}
                    self.assertFalse(evaluate(spacing.price_claim(rec, lower[-1])))
        card = spacing.cardinalities(128, 3)
        self.assertEqual(card[-1], 2329656394758689636371)
        false = card.copy()
        false[96] += 1
        self.assertTrue(evaluate(spacing.number_claim(false, 3)))
        chosen, lower = spacing.choose_blocks(card, 3)
        rec = {"counts": card, "cap": 3, "potential": lower}
        self.assertFalse(evaluate(spacing.price_claim(rec, lower[-1])))
        self.assertTrue(evaluate(spacing.price_claim({**rec, "cap": 10}, lower[-1])))
        self.assertTrue(evaluate(spacing.price_claim(rec, lower[-1] + 1)))

    def test_exhaustive_local_transitions_including_spares(self):
        claims = []
        for gap in (1, 2, 3, 5, 11):
            for length in range(1, 11):
                rows = list(words(length, gap))
                if len(rows) > spacing.MAX_ENTRIES:
                    continue
                for front in (False, True):
                    b = spacing.Block.build(length, gap, front)
                    self.assertEqual(list(b.words), rows)
                    for q, step in enumerate(b.table):
                        for pair, value in enumerate(step):
                            r = rows[q] if q < len(rows) else 0
                            if front and pair < 2:
                                r -= r % 2
                            shifted = (r * 2 + pair % 2) % (1 << length)
                            index = rows.index(shifted) if shifted in rows else 0
                            self.assertEqual(divmod(value, 2), (index, int(r >= (1 << (length - 1)))))
                    if gap == 3 and length in (1, 3, 4, 8, 10):
                        claims.append(spacing.block_claim(b, gap))
        if proof.executable():
            checked = proof.check(claims, timeout=TIME)
            # Change only the outgoing bit of a spare code.
            b = spacing.Block.build(4, 3, True)
            table = [list(x) for x in b.table]
            self.assertGreater(len(table), len(b.words))
            table[-1][2] ^= 1
            bad = spacing.block_claim(replace(b, table=table), 3)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([bad], [checked[5]], timeout=TIME)


def product_check(m, p):
    """Independently take every physical branch from all entries to closure."""
    q0 = (0,) * len(m.blocks)
    seen = {(s, q0, ()) for s in range(len(p.states))}
    todo = deque(seen)
    while todo:
        q, codes, history = todo.popleft()
        for i in p.out[q]:
            _, bus, event, s, _ = p.moves[i]
            w = sum(((bus >> bit) & 1) << j for j, bit in enumerate(m.chosen))
            feed = int(w in m.candidate)
            rows = []
            for b, code in zip(m.blocks, codes, strict=True):
                after, feed = divmod(b.table[code][2 * int(w in m.confirm) + feed], 2)
                rows.append(after)
            if len(history) == m.delay and feed != history[0]:
                raise ValueError("Wrong delayed answer")
            node = (s, tuple(rows), (*history, event)[-m.delay :])
            if node not in seen:
                seen.add(node)
                todo.append(node)
    return len({row[1] for row in seen})


@unittest.skipUnless(shutil.which("yosys") and shutil.which("z3"), "requires Yosys and Z3")
class PulseIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = Project(*load_project(PROJECT), seconds=TIME)
        cls.h = Horizon(cls.project, implement=4, pulse_block=3, lookback="finite", timeout=TIME)
        cls.p = cls.h.plant
        cls.m = cls.h.pulse

    def test_find_resolver_and_reconstruct(self):
        m = self.m
        self.assertEqual(m.record["gap"], 3)
        self.assertEqual((m.candidate, m.confirm), ([6, 7], [0]))
        self.assertEqual((m.minimum, m.bits, m.lower), (6, 3, 3))
        for d, count in [(1, 2), (2, 3), (4, 6), (7, 19), (8, 28)]:
            for cap in (1, 3, 10):
                b = spacing.Spaced(self.p, m.chosen, d, 0, Budget(TIME), cap=cap)
                self.assertEqual(b.minimum, count)
                self.assertGreaterEqual(product_check(b, self.p), count)
        with (
            patch.object(spacing, "discover", side_effect=AssertionError),
            patch.object(spacing, "choose_blocks", side_effect=AssertionError),
        ):
            rebuilt = Horizon(self.project, self.h.record, timeout=TIME)
        self.assertEqual(rebuilt.hardware(), self.h.hardware())
        self.assertEqual(
            [q.header() for q in rebuilt.pulse.problems], [q.header() for q in m.problems]
        )
        with self.assertRaisesRegex(Error, "positive delay"):
            Horizon(self.project, implement=0, pulse_block=3)
        for invalid in (0, 11, True):
            with self.assertRaises(Error):
                Horizon(self.project, implement=3, pulse_block=invalid)
        with self.assertRaisesRegex(Error, "Pulse blocks require"):
            Horizon(self.project, implement=4, pulse_block=3, min_data=True)

    def test_large_delay_and_arithmetic(self):
        m = spacing.Spaced(self.p, self.m.chosen, 64, 0, Budget(TIME), cap=3)
        self.assertEqual((m.minimum, m.lower, m.bits), (55315679788, 36, 43))
        self.assertEqual(len(m.problems), 6)
        for index in (0, 1, 2, -1):
            self.assertFalse(evaluate(m.problems[index]))
        changed = copy.deepcopy(m.record)
        changed["potential"][-2] = 0
        bad = spacing.Spaced(self.p, m.chosen, 64, 0, Budget(TIME), record=changed)
        self.assertTrue(evaluate(bad.problems[-1]))
        if proof.executable():
            proof.check(m.problems, timeout=TIME)
            with self.assertRaisesRegex(Error, "did not close"):
                proof.check([bad.problems[-1]], [[0]], timeout=TIME)

    def test_forged_age_resolver_loop_or_charge(self):
        m = self.m
        altered = copy.deepcopy(m.record)
        age = altered["age"]
        age[age.index(0)] = 1
        for index, changes in (
            (0, {"age": age}),
            (0, {"candidate": [7]}),
            (0, {"confirm": [6]}),
            (1, {"cycle": [m.record["hold"]] * 3}),
            (1, {"hold": m.record["cycle"][0]}),
            (2, {"counts": [1, 2, 3, 4, 7]}),
            (-1, {"potential": [0, 1, 2, 0, 3]}),
        ):
            with self.subTest(changes=changes):
                bad = spacing.Spaced(
                    self.p, m.chosen, 4, 0, Budget(TIME), record={**m.record, **changes}
                )
                self.assertTrue(evaluate(bad.problems[index]))
                if proof.executable():
                    with self.assertRaisesRegex(Error, "did not close"):
                        proof.check([bad.problems[index]], [[0]], timeout=TIME)
        for invalid in (
            {"seed": [-1]},
            {"hold": True},
            {"sizes": [2, 1]},
            {"age": []},
            {"candidate": [7, 7]},
            {"gap": False},
            {"cycle": []},
            {"counts": [0]},
            {"size": 4},
            {"potential": [0, 0, 2, 3, 5]},
        ):
            with self.assertRaises(Error):
                spacing.Spaced(self.p, m.chosen, 4, 0, Budget(TIME), record={**m.record, **invalid})

    def test_emitter_cannot_change_the_verified_contract(self):
        h = self.h
        h.hardware()  # exercise the populated cache too
        m = h.pulse
        for attr, changed in (
            ("confirm", [1]),
            ("candidate", [7]),
            ("fill", m.fill + 1),
            ("prior", 1),
            ("pins", m.pins[::-1]),
            ("chosen", m.chosen[::-1]),
            ("blocks", m.blocks[::-1]),
            ("blocks", [replace(m.blocks[0], table=()), *m.blocks[1:]]),
            ("minimum", 5),
        ):
            with self.subTest(attr=attr), patch.object(m, attr, changed):
                for emit in (m.rtl, h.report, h.certify, h.hardware):
                    with self.assertRaisesRegex(Error, "proof subject"):
                        emit()
        for changed in (
            patch.dict(h.record, pulse={**m.record, "confirm": [7]}),
            patch.object(h, "implement", h.implement + 1),
            patch.object(h, "monitor", None),
        ):
            with changed:
                for emit in (h.report, h.certify, h.hardware):
                    with self.assertRaisesRegex(Error, "Changed pulse implementation"):
                        emit()
        # Mutating the shared list in place also changes the record itself.
        with (
            patch.object(m, "record", copy.deepcopy(m.record)),
            patch.object(m, "confirm", m.record["confirm"]),
        ):
            m.confirm[0] = 1
            with self.assertRaisesRegex(Error, "proof subject"):
                m.rtl()

    def test_last_hit_can_be_adjacent_but_unreportable(self):
        # Stopping immediately after a regular hit produces two consecutive
        # events. No next active sample exists to deliver that second answer.
        cfg = {
            "top": "lastbeat",
            "sources": ["terminal.sv"],
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "event": "fire || stop",
            "assume": ["!done"],
            "observed": ["fire"],
        }
        rtl = """module lastbeat(input clk, rst, go, stop, output reg fire, done);
          always @(posedge clk)
            if (rst) begin fire <= 0; done <= 0; end
            else begin
              fire <= !fire && go && !stop;
              done <= !fire && stop;
            end
        endmodule"""
        h = Horizon(
            Project(cfg, {"terminal.sv": rtl}, seconds=TIME),
            implement=1,
            pulse_block=3,
            lookback="finite",
            timeout=TIME,
        )
        p = h.plant
        pairs = [
            (b, p.moves[j][3])
            for _, _, event, b, _ in p.moves
            if event
            for j in p.out[b]
            if p.moves[j][2]
        ]
        self.assertTrue(pairs)
        self.assertTrue(all(not p.out[c] for _, c in pairs))
        self.assertEqual(product_check(h.pulse, p), 2)
        self.assertEqual(h.report()["monitor"]["pulse_scope"], "reportable_events")
        self.assertEqual(h.report()["monitor"]["pulse_distance"], 2)
        h.record["pulse"]["confirm"][0] = 1
        with self.assertRaisesRegex(Error, "proof subject"):
            h.certify()

    def test_a_new_controller_and_a_failed_cycle_search(self):
        rtl = """module pending(input clk,rst,offer,accepted,drain,output pending, output reg busy);
           assign pending = offer && !busy;
           always @(posedge clk)
             if(rst) busy <= 1;
             else if(!busy) busy <= offer && accepted;
             else if(drain) busy <= 0;
           endmodule"""
        cfg = {
            "top": "pending",
            "sources": ["flow.sv"],
            "clock": "clk",
            "reset": {"signal": "rst", "active": 1},
            "start": "reachable",
            "event": "pending && accepted",
            "observed": ["pending", "busy"],
        }

        def project(text):
            return Project(cfg, {"flow.sv": text}, seconds=TIME)

        h = Horizon(project(rtl), implement=5, pulse_block=3, timeout=TIME)
        self.assertEqual((h.pulse.record["gap"], h.pulse.minimum), (2, 13))
        self.assertEqual(product_check(h.pulse, h.plant), 13)
        if proof.executable():
            h.certify(timeout=TIME)
            if shutil.which("iverilog") and shutil.which("vvp"):
                h.validate(TIME)
                self.assertEqual(h.eda["block_relation"], "all_binary_transitions")
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "observer"
                h.save(folder)
                replay = Horizon.replay(h.project, folder, timeout=TIME, eda=False)
                self.assertEqual(replay.record, h.record)
        with self.assertRaisesRegex(Limit, "quiet loop"):
            Horizon(
                project(rtl.replace("else if(drain)", "else")),
                implement=5,
                pulse_block=3,
                timeout=TIME,
            )
