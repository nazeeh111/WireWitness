"""Single-bit flag diagnostics against independent sampled-execution oracles."""

import sys
import unittest
from itertools import product
from pathlib import Path
from random import Random
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_flag_quote import sample

from wirewitness.common import Budget
from wirewitness.flag_audit import Audit
from wirewitness.pipeline_scan import AlignedSweep


def recorded_rows():
    # Sampled observations only. The quotation reader does not use either
    # flag algorithm to construct them. Its output is checked in test_flag_quote.
    _, altered, _ = sample()
    return [(marks[::-1], data[::-1], flags) for _, _, marks, data, flags in altered[1:]]


def parallel(rows, ages, delay, history):
    """Simulate all single edits simultaneously, for binary marks and flags.

    Integer bit zero models the original capture. Each other bit represents
    a separate changed acquisition. A marked X/Z payload imposes no value
    constraint. A complete recorded alarm determines that launch's value
    if it was delivered, so we need no guessed event or sticky states.
    """
    hypotheses = []

    def faulted(symbol, where):
        hypotheses.append(where)
        return -int(symbol) ^ (1 << len(hypotheses))

    n = len(rows)
    delivered, low, high = [0] * n, [0] * n, [0] * n
    bad = sticky = 0
    for t, (markers, data, flags) in enumerate(rows):
        for j, age in enumerate(ages):
            u = t - age
            active = faulted(markers[j], (t, "present", j))
            if u >= 0:
                delivered[u] |= active
            if data[j] in "01":
                payload = faulted(data[j], (t, "probe", j))
                if u < 0:
                    bad |= active & payload  # the shift line starts at zero
                else:
                    low[u] |= active & ~payload
                    high[u] |= active & payload
                    bad |= low[u] & high[u]
        valid, known, alarm, held = (
            faulted(level, (t, "report", 3 - j)) for j, level in enumerate(flags)
        )
        source = t - delay
        due = source >= history
        bad |= valid ^ -int(due)
        bad |= known ^ (delivered[source] if due else 0)
        bad |= alarm & ~known
        if due:
            bad |= (alarm & low[source]) | (~alarm & high[source])
        bad |= held ^ sticky
        sticky |= alarm
    if not (bad & 1):
        raise ValueError("Expected a mismatching capture")
    return {pos for i, pos in enumerate(hypotheses, 1) if not (bad >> i & 1)}


def brute_force(rows, ages, delay, history, reset=None):
    """Try complete source and mark histories. Count constrained Hamming mismatches."""
    n = len(rows)
    lanes = len(ages)
    reset = (0,) * max(ages) if reset is None else reset
    changes = set()
    for source in product("01", repeat=n):
        for marks in product("01", repeat=n * lanes):
            delivered = [False] * n
            sticky = False
            different = []
            for t, (presence, payload, word) in enumerate(rows):
                for j, age in enumerate(ages):
                    u = t - age
                    mark = marks[t * lanes + j]
                    if presence[j] in "01" and presence[j] != mark:
                        different.append((t, "present", j))
                    if mark == "1":
                        if u >= 0:
                            delivered[u] = True
                        value = source[u] if u >= 0 else str(reset[-u - 1])
                        if payload[j] in "01" and payload[j] != value:
                            different.append((t, "probe", j))
                event = t - delay
                valid = event >= history
                known = valid and delivered[event]
                alarm = known and source[event] == "1"
                for j, flag in enumerate((sticky, alarm, known, valid)):
                    level = word[3 - j]
                    if level in "01" and bool(int(level)) != flag:
                        different.append((t, "report", j))
                sticky |= alarm
                if len(different) > 1:
                    break
            if not different:
                return None
            if len(different) == 1:
                changes.add(different[0])
    return changes


def actual(rows, ages, delay, history, reset=None):
    pins = [{"net": f"p{j}", "index": j, "age": a} for j, a in enumerate(ages)]
    model = SimpleNamespace(
        rtl=SimpleNamespace(delay=delay, fill=delay + history),
        pins=pins,
        record={"plan": "reference"},
        files=lambda: {"monitor.sv": b""},
    )
    audit = Audit(model, "flags", single_flips=True)
    for mark, payload, flags in rows:
        audit.start(flags)
        for j, pin in enumerate(pins):
            audit.lane(pin["net"], mark[j], payload[j])
    sweep = SimpleNamespace(conflict=None)
    if reset is not None:
        line = SimpleNamespace(depth=len(reset), ages=ages, reset=reset)
        patterns = []
        for marks, data, _ in rows:
            known = sum(1 << j for j, m in enumerate(marks) if m == "1" and data[j] in "01")
            word = sum(1 << j for j, v in enumerate(data) if v == "1")
            patterns.append((known, word & known))
        sweep = AlignedSweep(line, patterns, "reset", Budget(60))
    audit.check(sweep, list(range(len(rows))), Budget(60))
    if audit.summary["status"] in ("match", "compatible"):
        return None
    options = {
        (t, field, j)
        for field, mask in audit.flips.masks.items()
        for t, bits in enumerate(mask)
        for j in range(bits.bit_length())
        if bits >> j & 1
    }
    result = audit.summary["single_flips"]
    if len(options) != result["count"]:
        raise AssertionError("Total disagrees with acquisition masks")
    for example in result["examples"]:
        t, field, j = example["sample"], example["field"], example["bit"]
        if (t, field, j) not in options:
            raise AssertionError("Preview includes an impossible edit")
        pos = {"present": 0, "probe": 1, "report": 2}[field]
        old = int(rows[t][pos][3 - j if field == "report" else j])
        source = t - (delay if field == "report" else ages[j])
        due = t if field == "report" else source + delay
        if field != "report" and (source < history or due >= len(rows)):
            due = None
        if source < 0 or (field == "report" and source < history):
            source = None
        if (example["before"], example["after"], example["report"], example["source"]) != (
            old,
            1 - old,
            due,
            source,
        ):
            raise AssertionError("Preview changed the wrong sample or bit")
    return options


def short_capture(rng, ages, delay, history, errors, *, partial):
    """Mask a legal capture, then perturb its flags. All original taps remain feasible."""
    bits = [rng.choice("01") for _ in range(3)]
    seen = set()
    sticky = False
    rows = []

    def mask(s):
        return "".join(rng.choice("xz") if rng.randrange(4) == 0 else v for v in s)

    for t in range(3):
        marks = "".join(rng.choice("01") for _ in ages)
        data = []
        for mark, age in zip(marks, ages, strict=True):
            if mark == "1":
                seen.add(t - age)
                data.append(bits[t - age] if t >= age else "0")
            else:
                data.append(rng.choice("01xz"))
        u = t - delay
        word = "000" if u < history else "11" + bits[u] if u in seen else "100"
        flags = word + str(int(sticky))
        rows.append((mask(marks) if partial else marks, mask(data), mask(flags) if partial else flags))
        sticky |= word == "111"
    fixed = [(i, j) for i, row in enumerate(rows) for j, v in enumerate(row[2]) if v in "01"]
    for i, j in rng.sample(fixed, min(errors, len(fixed))):
        marks, data, flags = rows[i]
        flipped = "1" if flags[j] == "0" else "0"
        rows[i] = (marks, data, flags[:j] + flipped + flags[j + 1 :])
    return rows


class FlipReference(unittest.TestCase):
    def test_900_recorded_edges(self):
        rows = recorded_rows()
        self.assertEqual(sum(v in "01" for row in rows for field in row for v in field), 8317)
        options = parallel(rows, (0, 127, 31), 127, 7)
        self.assertEqual(options, {(45, "present", 2), (141, "present", 1), (141, "report", 2)})
        self.assertEqual(actual(rows, (0, 127, 31), 127, 7), options)

    def test_before_and_after_the_first_conflict(self):
        # A changed sticky at sample 1 repairs the first two words but would
        # require sticky high again at sample 2. Only the earlier alarm works.
        rows = [("1", "z", "1110"), ("1", "0", "1100"), ("1", "0", "1100")]
        self.assertEqual(actual(rows[:2], (0,), 0, 0), {(0, "report", 1), (1, "report", 0)})
        self.assertEqual(actual(rows, (0,), 0, 0), {(0, "report", 1)})
        # Deferred sticky can admit many distinct causes at earlier clocks.
        long = [("1", "0", "11xx")] * 40 + [("1", "0", "1101")]
        options = {(i, "probe", 0) for i in range(40)} | {(40, "report", 0)}
        self.assertEqual(actual(long, (0,), 0, 0), options)

    def test_missing_and_optional_readings(self):
        for row, expected in (
            (("0", "1", "1100"), {(0, "report", 2)}),
            (("0", "x", "1100"), {(0, "report", 2), (0, "present", 0)}),
            (("z", "0", "1110"), {(0, "report", 1), (0, "probe", 0)}),
        ):
            self.assertEqual(brute_force([row], (0,), 0, 0), expected)
            self.assertEqual(actual([row], (0,), 0, 0), expected)
        # A known payload behind a missing mark can exclude a proposed flip.
        rows = [("000", "z1x", "0000"), ("000", "0xz", "0000"), ("000", "0x1", "1100")]
        options = {(1, "present", 2), (2, "present", 0), (2, "report", 2)}
        self.assertEqual(brute_force(rows, (2, 0, 1), 2, 0), options)
        self.assertEqual(actual(rows, (2, 0, 1), 2, 0), options)

    def test_initial_phase_and_unrepairable_trace(self):
        rows = [("1", "1", "1000"), ("1", "0", "0000")]
        self.assertEqual(actual(rows, (0,), 1, 1), {(0, "report", 3)})
        self.assertEqual(actual(rows, (0,), 5, 0), {(0, "report", 3)})
        self.assertEqual(actual([rows[0]] * 2, (0,), 5, 0), set())

    def test_contradictory_taps_and_later_sticky(self):
        rows = [("01", "x0", "0000"), ("10", "1x", "11xx")]
        early = {(0, "present", 1), (0, "probe", 1)}
        late = {(1, "present", 0), (1, "probe", 0)}
        for flag, options in (("", early | late), ("1001", early), ("1000", late), ("1110", set())):
            trial = rows + ([("00", "xx", flag)] if flag else [])
            args = (trial, (1, 0), 1, 0, (0,))
            self.assertEqual(brute_force(*args), options)
            self.assertEqual(actual(*args), options)

    def test_resets_skipped_launches_and_pending_deadlines(self):
        rng = Random(5913)
        for ages, delay, history in (((1, 0), 1, 0), ((0, 2), 2, 1), ((2, 0, 1), 3, 0)):
            for _ in range(36):
                reset = tuple(rng.randrange(2) for _ in range(max(ages)))
                rows = short_capture(rng, ages, delay, history, 0, partial=True)
                i, j = rng.randrange(len(rows)), rng.randrange(len(ages))
                marks, data, report = rows[i]
                # Force a recorded value even at a previously erased site.
                mark = marks[:j] + "1" + marks[j + 1 :]
                payload = data[:j] + str(int(data[j] != "1")) + data[j + 1 :]
                rows[i] = (mark, payload, report)
                args = rows, ages, delay, history, reset
                self.assertEqual(actual(*args), brute_force(*args), args)

    def test_every_partial_word_at_one_deadline(self):
        for mark, data, *flags in product("01xz", repeat=6):
            rows = [(mark, data, "".join(flags))]
            self.assertEqual(actual(rows, (0,), 0, 0), brute_force(rows, (0,), 0, 0), rows)

    def test_every_small_concrete_history(self):
        rng = Random(91573)
        for ages, delay, history in (
            ((0,), 0, 0),
            ((0,), 1, 1),
            ((1, 0), 1, 0),
            ((0, 1), 2, 0),
            ((2, 0, 1), 2, 0),
        ):
            for i in range(24):
                rows = short_capture(rng, ages, delay, history, i % 3, partial=i >= 6)
                with self.subTest(rows=rows, ages=ages, delay=delay, history=history):
                    expected = brute_force(rows, ages, delay, history)
                    self.assertEqual(actual(rows, ages, delay, history), expected)
                    if expected is not None and all(set(m + f) <= set("01") for m, _, f in rows):
                        self.assertEqual(parallel(rows, ages, delay, history), expected)


if __name__ == "__main__":
    unittest.main()
