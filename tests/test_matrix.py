"""Cross-check matrix translation without needing the SAT search or an FPGA toolchain."""

import unittest
from dataclasses import replace
from types import SimpleNamespace

from wirewitness import proof
from wirewitness.allocation_cuts import Clock
from wirewitness.common import Budget, Error, Limit, canonical, digest
from wirewitness.logic import TRUE, Graph
from wirewitness.matrix import Matrix
from wirewitness.scheduled import Scheduled


def bad(matrix, row):
    values = list(row)
    for x, y in matrix.gates:
        values.append(1 - (values[x] & values[y]))
    return values[matrix.root]


def toggle(row, index):
    other = bytearray(row)
    other[index] ^= 1
    return bytes(other)


def monitor(*, legacy=False):
    # The detector stores the last event. On x=1 the unobserved y
    # leaves two possible next states for the same current reading.
    graph = Graph()
    q, x, y = (graph.var(key) for key in ("q", "x", "y"))
    hit = graph.xor(q, x)
    w = SimpleNamespace(
        graph=graph,
        legal=graph.lor(x, -y),
        event=hit,
        origin=b"test",
        all_taps=[SimpleNamespace(label="event", age=0)],
    )
    p = SimpleNamespace(
        w=w,
        inputs=["x", "y"],
        state_names=["q"],
        ports=[hit],
        independent=0,
        after=[y],
        states=[0, 1],
        moves=[],
        out=[[], []],
    )
    for s in p.states:
        for value in (0, 1, 3):
            event = s ^ (value & 1)
            p.out[s].append(len(p.moves))
            p.moves.append((s, event, event, value >> 1, value))
    # All event sequences occur, even though only some drives are legal.
    live = {(0, 0, 0)}
    todo = list(live)
    rules = []
    for phase, flag, code in todo:
        for event in (0, 1):
            alarm = code if phase >= 2 else 0
            rules.append([phase, flag, code, event, alarm, event])
            nxt = phase + 1 if phase < 4 else 3, flag | alarm, event
            if nxt not in live:
                live.add(nxt)
                todo.append(nxt)
    record = {"states": 2, "transient": 3, "period": 2, "rules": sorted(rules)}
    return Scheduled(p, Clock(1, 1), [0], record, Budget(), legacy=legacy)


def constant(hold, period, fill, *, terminal=False):
    g = Graph()
    w = SimpleNamespace(graph=g, legal=TRUE, event=TRUE, origin=b"test", all_taps=[])
    p = SimpleNamespace(
        w=w,
        inputs=[],
        state_names=[],
        ports=[],
        independent=0,
        after=[],
        states=[0],
        moves=[(0, 0, 1, 0, 0)],
        out=[[0]],
    )
    if terminal:
        w.legal = -g.var("q")
        p.state_names, p.states, p.after = ["q"], [0, 1], [TRUE]
        p.out, p.moves = [[0], []], [(0, 0, 1, 1, 0)]
    x = flag = 0
    rules = []
    while True:
        row = [x, flag, 0, 0, int(x >= fill), 0]
        if row in rules:
            break
        rules.append(row)
        if terminal:
            break
        flag |= row[4]
        x = x + 1 if x + 1 < hold + period else hold
    return Scheduled(
        p,
        Clock(0, fill),
        [],
        {"states": 1, "transient": hold, "period": period, "rules": sorted(rules)},
        Budget(),
    )


class GroundRows(unittest.TestCase):
    def test_protocol(self):
        m = Matrix("test", ("false", "true", "x"), ((2, 1),), 3, (bytes([0, 1, 1]),))
        self.assertEqual(m.header(), [0, 0, 515, 3, 1, 2, 1, 3, 1, 0, 1, 1])
        self.assertEqual(proof.frame([m]), proof.frame([m], [[0]]))
        self.assertEqual(m.summary()["sha256"], digest(canonical(m.header())))
        self.assertEqual(m.encode(), b" ".join(str(n).encode() for n in m.header()))
        with self.assertRaises(Error):
            proof.frame([m], [[1, 0, 0, 0]])
        for invalid in (
            {"rows": ()},
            {"rows": (bytes([0, 0, 1]),)},
            {"rows": (bytes([0, 1]),)},
            {"rows": (bytes([0, 1, 2]),)},
            {"root": 4},
            {"gates": ((1, 3),)},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(Error):
                replace(m, **invalid)
        Matrix.check_size(2, 1022, 16384)
        for size in ((2, 1023, 16384), (65537, 0, 1), (2, 0, 16385)):
            with self.subTest(size=size), self.assertRaises(Limit):
                Matrix.check_size(*size)

    def test_every_step_and_field(self):
        q = monitor()
        m = q.problems[0]
        self.assertEqual(len(m.rows), q.transitions)
        self.assertGreater(q.transitions, len(q.rules))
        for row in m.rows:
            self.assertEqual(bad(m, row), 0)
            age = sum(row[m.inputs.index(f"source.phase:{j}")] << j for j in range(3))
            for index in range(2, len(row)):
                # At D=1 the only older event falls off the tape every
                # step. While cold it affects neither the alarm nor the
                # successor. The predecessor still checks the shift.
                ignored = m.inputs[index] == "source.queue:0" and age < q.fill
                self.assertEqual(bad(m, toggle(row, index)), int(not ignored), m.inputs[index])
        old = monitor(legacy=True).problems[0]
        self.assertEqual(bad(old, old.seeds), 0)
        self.assertLess(len(m.header()), len(old.header()))

    def test_illegal_drive_even_with_matching_target(self):
        m = monitor().problems[0]
        row = m.rows[0]
        self.assertEqual(row[m.inputs.index("move.drive:0")], 0)
        # Change y to one and consistently change the control successor.
        # Only the legal-input predicate excludes this assignment.
        for name in ("move.drive:1", "target.control:0", "move.target:0"):
            row = toggle(row, m.inputs.index(name))
        self.assertTrue(bad(m, row))

    def test_unchanged_key_equality_is_insufficient(self):
        m = monitor().problems[0]
        # Move the source and the key together, keeping the successor fixed.
        # Both phases are cold. The clock transition must still fail.
        row = m.rows[0]
        for name in ("rule.phase:0", "source.phase:0"):
            row = toggle(row, m.inputs.index(name))
        self.assertTrue(bad(m, row))

    def test_constant_clock_wrap_and_cold_answer(self):
        for t, p, h in (
            (0, 1, 0),
            (0, 2, 0),
            (1, 2, 1),
            (5, 3, 4),
            (7, 2, 3),
            (64, 191, 64),
            (255, 1, 52),
        ):
            with self.subTest(start=t, period=p, fill=h):
                m = constant(t, p, h).problems[0]
                self.assertFalse(any(bad(m, row) for row in m.rows))

    def test_independent_clear_at_dead_state(self):
        q = constant(0, 1, 0, terminal=True)
        self.assertEqual(q.transitions, 1)
        m = q.problems[0]
        self.assertEqual(len(m.rows), 2)
        self.assertFalse(any(bad(m, row) for row in m.rows))
        self.assertTrue(bad(m, toggle(m.rows[1], m.inputs.index("initial.control:0"))))

    @unittest.skipUnless(proof.executable(), "requires the matrix-capable Rattle checker")
    def test_native(self):
        m = monitor().problems[0]
        trees = proof.check([m])
        self.assertEqual(trees, [[0]])
        proof.check([m], trees)
        # An irrelevant cold queue bit leaves this row true, but the
        # accepted transcript must still bind every serialized bit.
        cold = toggle(m.rows[0], m.inputs.index("source.queue:0"))
        other = replace(m, rows=(cold, *m.rows[1:]))
        self.assertFalse(bad(other, cold))
        with self.assertRaisesRegex(Error, "Question or proof changed"):
            proof.receipt([other], trees)
        broken = toggle(m.rows[-1], m.inputs.index("rule.alarm:0"))
        with self.assertRaisesRegex(Error, "did not close"):
            proof.check([replace(m, rows=(*m.rows[:-1], broken))], trees)
