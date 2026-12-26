"""Compare aligned copies to explicit register updates on every compatible stream."""

from __future__ import annotations

import itertools
import random
import unittest
from types import SimpleNamespace

from wirewitness.common import Budget
from wirewitness.pipeline_scan import AlignedSweep


def completions(line, n, anchor):
    """Explicit simulation, with no time-to-event indexing."""
    depth = len(line.reset)
    for buf in (line.reset,) if anchor == "reset" else itertools.product(range(2), repeat=depth):
        for launches in itertools.product(range(2), repeat=n):
            q, readings = tuple(buf), []
            for x in launches:
                before = (x, *q)
                readings.append(sum(before[a] << j for j, a in enumerate(line.ages)))
                q = before[:depth]
            yield launches, tuple(readings)


def line_of(ages, *reset):
    return SimpleNamespace(ages=ages, depth=len(reset), reset=reset, model={"drive": [[0], [1]]})


class PipelineReadings(unittest.TestCase):
    def check_stream(self, line, masks, anchor, streams):
        n = len(masks)
        diagnostic = (line, masks, anchor)
        sweep = AlignedSweep(line, masks, anchor, Budget(30))
        front = [streams]
        for i, (known, word) in enumerate(masks):
            front.append([e for e in front[-1] if e[1][i] & known == word])
            if not front[-1]:
                self.assertEqual(sweep.conflict, i, diagnostic)
                self.assertEqual(sweep.focus(), i)
                self.assertIsNone(sweep.explain(0))
                self.assertFalse(any(sweep.final))
                return
            possible = {bits[i] for bits, _ in front[-1]}
            self.assertEqual(sweep.online[i], sum(1 << x for x in possible), diagnostic)
        self.assertIsNone(sweep.conflict, diagnostic)
        for t in range(n):
            possible = {bits[t] for bits, _ in front[-1]}
            self.assertEqual(sweep.final[t], sum(1 << x for x in possible), diagnostic)
            for b in (0, 1):
                last = max(h for h, rows in enumerate(front) if any(seq[t] == b for seq, _ in rows))
                self.assertEqual(sweep.ends[t][b], last, diagnostic)
            detail = sweep.explain(t)
            if sweep.online[t] != 3:
                self.assertIsNone(detail)
                continue
            end = min(sweep.ends[t])
            self.assertEqual(detail["end"], end)
            decisive = []
            for i in range(end):
                for pin in range(len(line.ages)):
                    classes = [
                        {(words[i] >> pin) & 1 for seq, words in front[end] if seq[t] == b}
                        for b in (0, 1)
                    ]
                    if classes[0].isdisjoint(classes[1]):
                        decisive.append(
                            {"sample": i, "pin": pin, "failure_if": next(iter(classes[1]))}
                        )
            self.assertEqual(detail["nearest"], decisive, diagnostic)
            self.assertEqual(detail["single_reads"], len(decisive))
            for event, side in enumerate(("clear", "failure")):
                path = [sweep.move(detail, side, i) for i in range(end)]
                self.assertEqual(path[t][2], event)
                if anchor == "reset":
                    self.assertEqual(path[0][0], sum(x << j for j, x in enumerate(line.reset)))
                for i, (s, w, x, q, drive) in enumerate(path):
                    if i:
                        self.assertEqual(path[i - 1][3], s)
                    self.assertEqual(q, (2 * s + x) % (1 << line.depth))
                    self.assertEqual(x, drive)
                    self.assertEqual(w & masks[i][0], masks[i][1])
                    self.assertEqual(
                        w, sum(((2 * s + x) >> a & 1) << j for j, a in enumerate(line.ages))
                    )

    def test_all_two_pin_ternary_captures_and_aliased_stages(self):
        two = [
            ((a != 2) + 2 * (b != 2), (a == 1) + 2 * (b == 1))
            for a, b in itertools.product(range(3), repeat=2)
        ]
        rng = random.Random(381)
        for anchor in ("reset", "reachable"):
            line = line_of((2, 0), 1, 0)
            streams = list(completions(line, 3, anchor))
            for masks in itertools.product(two, repeat=3):
                self.check_stream(line, masks, anchor, streams)
            for line in (
                line_of((0, 0)),
                line_of((3, 2, 2, 1), 1, 0, 1),
                line_of((1, 3, 0, 1), 0, 1, 1),
            ):
                streams = list(completions(line, 5, anchor))
                for k in range(80):
                    word = rng.choice(streams)[1]
                    masks = []
                    for i in range(5):
                        known = rng.randrange(1 << len(line.ages))
                        value = rng.getrandbits(len(line.ages)) if k % 3 == 0 else word[i]
                        masks.append((known, known & value))
                    self.check_stream(line, masks, anchor, streams)

    def test_no_physical_reads_and_many_missing_copies(self):
        line = line_of(
            (),
        )
        s = AlignedSweep(line, [(0, 0)] * 3, "reset", Budget(5))
        self.assertEqual(s.explain(0)["nearest"], [])
        line = line_of(tuple(reversed(range(513))), *([1] * 512))
        s = AlignedSweep(line, [(0, 0)] * 512 + [(1, 1)], "reset", Budget(5))
        self.assertEqual(s.decided(0), 512)
        self.assertEqual(s.explain(0)["single_reads"], 512)
        self.assertEqual(len(s.explain(0)["nearest"]), 32)
