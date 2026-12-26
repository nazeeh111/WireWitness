"""Diagnose a captured delay line without its exponential state table.

All the copies of event u constrain one bit. A known reading of pin i
at clock t contributes to the slot u = t - age[i]. The earliest 0 and
earliest 1 in each slot determine every prefix verdict and conflict.
The native check traverses the same samples in the opposite direction,
gathering each slot by its predicted arrival times.
"""

from __future__ import annotations

from .common import Limit
from .hindsight import Sweep
from .matrix import MAX_ROWS, MAX_WORK, Matrix
from .obligations import Network
from .spec import require

FORMAT = "wirewitness.scan/pipeline/1"


def _bits(value, width):
    return [(value >> j) & 1 for j in range(width)]


def _columns(ages, empty):
    """A priority encoder for each observed polarity, including backfill."""
    width = empty.bit_length()
    names = [
        "initial:0",
        "initial:1",
        *(f"{v}@{a}:{i}" for v in range(2) for a, i in ages),
        *(f"first:{v}:{j}" for v in range(2) for j in range(width)),
    ]
    net = Network(dict.fromkeys(names, 2))
    checks = []
    for v in range(2):
        seen = net.wire[f"initial:{v}"]
        first = []
        for a, i in ages:
            present = net.wire[f"{v}@{a}:{i}"]
            first.append((a, net.land(net.inv(seen), present)))
            seen = net.inv(net.land(net.inv(seen), net.inv(present)))
        # An initial bit, when present, wins at code zero. All nonnegative
        # clocks have both initial flags clear.
        first.append((empty, net.inv(seen)))
        for j in range(width):
            absent = net.all(net.inv(wire) for a, wire in first if a >> j & 1)
            checks.append(net.xor(net.inv(absent), net.wire[f"first:{v}:{j}"]))
    root = net.inv(net.all(net.inv(x) for x in checks))
    return net, root


def _verify(sweep, budget):
    """Deduplicate concrete rows. No guessed mask, time or proof is loaded."""
    union = 0
    for mask, _ in sweep.patterns:
        union |= mask
    ages = sorted((a, i) for i, a in enumerate(sweep.line.ages) if union >> i & 1)
    if len(ages) * len(sweep.first) > 32_000_000:
        raise Limit("Too many pipeline capture cells. Shorten the recording or narrow the bus.")
    net, root = _columns(ages, sweep.empty)
    width = sweep.empty.bit_length()
    size = len(net.inputs) + len(net.gates)
    cap = min(MAX_ROWS, MAX_WORK // size)
    rows = {}
    for col, (zero, one) in enumerate(sweep.first):
        if not col % 1024:
            budget.remaining()
        source = col - sweep.line.depth
        init = sweep.initial(source)
        z, o = 0, 0
        for j, (age, pin) in enumerate(ages):
            t = source + age
            if 0 <= t < sweep.count:
                known, word = sweep.patterns[t]
                if known >> pin & 1:
                    if word >> pin & 1:
                        o |= 1 << j
                    else:
                        z |= 1 << j
        key = (init, z, o, zero, one)
        if key not in rows:
            if len(rows) >= cap * 4:
                raise Limit("Pipeline scan exceeds the matrix work limit. Use a shorter capture.")
            rows[key] = bytes(
                [
                    0,
                    1,
                    int(init == 0),
                    int(init == 1),
                    *_bits(z, len(ages)),
                    *_bits(o, len(ages)),
                    *_bits(zero, width),
                    *_bits(one, width),
                ]
            )
    values = tuple(rows.values())
    return [
        Matrix(
            "First zero and first one on aligned pipeline taps",
            tuple(net.inputs),
            tuple(net.gates),
            root,
            values[start : start + cap],
        )
        for start in range(0, len(values), cap)
    ]


class Delivery:
    """Audit reliability separately from what can be concluded from the data.

    Count all complete diagonals, including launches before any report
    is owed. No assumption about delivery enters a verdict.
    """

    labels = ("lost", "received", "uncertain", "pending")

    def __init__(self, line, flags, budget):
        ages = {t.label: a for t, a in zip(line.w.all_taps, line.ages, strict=True)}
        columns = [(ages[k], mask) for k, mask in flags.items()]
        require(
            len(columns) >= 1 and len({a for a, _ in columns}) == len(columns),
            "A marked capture must have distinct ages",
        )
        self.lanes = len(columns)
        n = len(columns[0][1])
        stop = max(0, n - max(a for a, _ in columns))
        self.states = bytearray([3]) * n
        for i in range(stop):
            if i % 4096 == 0:
                budget.remaining()
            state = 0
            for a, mask in columns:
                flag = mask[i + a]
                if flag == 1:
                    state = 1
                    break
                if flag == 2:
                    state = 2
            self.states[i] = state

    def status(self, i):
        return self.labels[self.states[i]]

    def loss_note(self, schedule, *, qualified=False):
        """Describe lost launches without assuming an unrecorded monitor reset."""
        first = self.states.find(b"\x00")
        if first < 0:
            return ""
        note = f"All copies of event {first} were marked missing. "
        if schedule is None:
            return (
                note
                + "Only owed events can affect valid alarms. Check the monitor reset and deadline."
            )
        prior, delay = schedule
        # A deadline at the first edge after the recording is still outside.
        end = max(0, len(self.states) - delay)
        at = self.states.find(b"\x00", prior, end)
        if at < 0:
            return (
                note
                + "If the monitor shared this reset, no fully lost event has a report due in this capture."
            )
        effect = (
            "The monitor should report unknown."
            if qualified
            else "That alarm can miss a failure even when valid is high."
        )
        return note + (
            f"If the monitor shared this reset, the first affected deadline is sample {at + delay} "
            f"for event {at}. {effect}"
        )

    def summary(self):
        first = self.states.find(b"\x00")
        return {
            "lanes": self.lanes,
            "first_lost": first if first >= 0 else None,
            **{name: self.states.count(q) for q, name in enumerate(self.labels)},
        }


class AlignedSweep(Sweep):
    compressed = False

    def __init__(self, line, patterns, anchor, budget):
        self.line, self.patterns = line, patterns
        self.anchor = anchor
        self.count = n = len(patterns)
        self.empty = none = line.depth + 1
        self.first = first = [[none, none] for _ in range(n + line.depth)]
        for j in range(-line.depth, 0):
            b = self.initial(j)
            if b is not None:
                first[line.depth + j][b] = 0
        self.online, self.final = bytearray(n), bytearray(n)
        self.ends = [None] * n
        self.conflict = None
        for t, (known, word) in enumerate(patterns):
            if not t % 1024:
                budget.remaining()
            while known:
                j = (known & -known).bit_length() - 1
                known &= known - 1
                age = line.ages[j]
                slot = first[line.depth + t - age]
                value = (word >> j) & 1
                if slot[value] == none:
                    slot[value] = age
                if slot[1 - value] != none and self.conflict is None:
                    self.conflict = t
            if self.conflict is None:
                z, o = first[line.depth + t]
                self.online[t] = 1 if z == 0 else 2 if o == 0 else 3
        self.problems = _verify(self, budget)
        check = min(
            (j - line.depth + max(pair) for j, pair in enumerate(first) if max(pair) < none),
            default=None,
        )
        require(check == self.conflict, "Inconsistent pipeline conflict time")
        if self.conflict is None:
            for t in range(n):
                z, o = first[line.depth + t]
                self.final[t] = 1 if z < none else 2 if o < none else 3
                self.ends[t] = (t + o if o < none else n, t + z if z < none else n)

    def initial(self, t):
        return self.line.reset[-t - 1] if t < 0 and self.anchor == "reset" else None

    def explain(self, target, cap=32):
        if self.conflict is not None or self.online[target] != 3:
            return None
        end = self.decided(target) if self.final[target] != 3 else self.count
        # A single missing reading helps exactly when it is another
        # copy of the requested bit in the still ambiguous prefix.
        copies = sorted((target + a, j) for j, a in enumerate(self.line.ages) if target + a < end)
        for t, j in copies:
            require(not (self.patterns[t][0] >> j & 1), "A decisive copy is already present")
        # Use a common compatible completion everywhere except target.
        # Initial ranks are ordered oldest to newest. Any backfill is
        # reachable by preceding the capture with that many free events.
        events = "".join(
            "1" if o < self.empty and j - self.line.depth + o < end else "0"
            for j, (_, o) in enumerate(self.first[: self.line.depth + end])
        )
        return {
            "target": target,
            "end": end,
            "events": events,
            "single_reads": len(copies),
            "nearest": [{"sample": t, "pin": j, "failure_if": 1} for t, j in copies[:cap]],
        }

    def move(self, detail, side, t):
        line = self.line

        def bit(j):
            if j == detail["target"]:
                return int(side == "failure")
            return int(detail["events"][line.depth + j])

        b = bit(t)
        word = sum(bit(t - age) << i for i, age in enumerate(line.ages))
        src = sum(bit(t - j - 1) << j for j in range(line.depth))
        dst = ((src << 1) | b) & ((1 << line.depth) - 1)
        stimulus = sum(v << j for j, v in enumerate(line.model["drive"][b]))
        return [src, word, b, dst, stimulus]
