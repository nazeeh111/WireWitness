"""Check a captured qualified reporter without using its flags as evidence for the event.

For one source time, a view either lost every copy, delivered clear, or
delivered failure. Mark X/Z means either choice of delivery. A concrete
payload constrains that choice only if the lane was used. The prior sticky
bit is the only information that carries across qualified deadlines.
"""

from __future__ import annotations

from .common import canonical, digest
from .matrix import Matrix
from .obligations import Network
from .spec import require

# valid, known, alarm then prior sticky in decreasing significance.
PREFIX = (0b0000, 0b1000, 0b1100, 0b1110)
WORDS = tuple(base + held for base in PREFIX for held in range(2))


def _bits(value, width):
    return [(value >> j) & 1 for j in range(width)]


def _network(fields):
    return Network({f"{name}[{i}]": 2 for name, n in fields for i in range(n)})


def _matrix(label, net, expected, rows):
    start = len(net.inputs) - len(expected)
    correct = net.all(net.inv(net.xor(j, x)) for j, x in enumerate(expected, start))
    return Matrix(label, tuple(net.inputs), tuple(net.gates), net.inv(correct), tuple(sorted(rows)))


def _reading(rows):
    """An optional copy cannot contradict a required one. It may be absent."""
    net = _network([("before", 3), ("mark", 2), ("data", 2), ("after", 3)])
    miss, zero, one, fixed, marked, binary, value = range(2, 9)
    both, neg = net.land, net.inv

    def either(a, b):
        return net.nand(neg(a), neg(b))

    def retain(old, reading):
        possible = neg(both(binary, neg(reading)))
        # If marked, the reading must be consistent with earlier required copies.
        must = net.all([marked, either(miss, old), possible])
        may = both(neg(marked), either(old, net.all([miss, neg(fixed), possible])))
        return either(must, may)

    expected = [both(miss, neg(marked)), retain(zero, neg(value)), retain(one, value)]
    return _matrix("Combine a marked or optional pipeline reading", net, expected, rows)


def _transition(rows):
    """Check all eight legal report words and both next sticky possibilities."""
    net = _network(
        [("event", 4), ("prior", 2), ("mask", 4), ("recorded", 4), ("forecast", 8), ("next", 2)]
    )
    possible = []
    next_bits = [[], []]
    # Derive the flags from the event class, independently of WORDS.
    for event in range(4):
        for held in range(2):
            active = net.land(net.wire[f"event[{event}]"], net.wire[f"prior[{held}]"])
            possible.append(active)
            matches = [active]
            for i, level in enumerate((held, event == 3, event >= 2, event >= 1)):
                raw = net.wire[f"recorded[{i}]"]
                differs = net.inv(raw) if level else raw
                matches.append(net.nand(net.wire[f"mask[{i}]"], differs))
            next_bits[held or int(event == 3)].append(net.all(matches))
    for group in next_bits:
        possible.append(net.inv(net.all(net.inv(x) for x in group)))
    return _matrix("Advance every compatible prior sticky value", net, possible, rows)


def merge(old, flag, value):
    """Bit zero permits all-absent, bits one and two permit clear and failure."""
    possible = 2 if value == "0" else 4 if value == "1" else 6
    if flag == "1":
        return possible if old & 1 else old & possible
    if flag == "0" or not old & 1:
        return old
    return old | possible


def step(events, prior, mask, value):
    forecast = after = 0
    for j, word in enumerate(WORDS):
        if (events >> (j // 2)) & 1 and (prior >> (word & 1)) & 1:
            forecast |= 1 << j
            if not ((word ^ value) & mask):
                after |= 1 << int(bool(word & 3))
    return forecast, after


def spell(mask, value):
    return "".join(str(value >> i & 1) if mask >> i & 1 else "?" for i in reversed(range(4)))


def choices(forecast):
    return [f"{word:04b}" for j, word in enumerate(WORDS) if forecast >> j & 1]


class Audit:
    """One reset-anchored recording. Keep both possible sticky values until a flag excludes one."""

    def __init__(self, qualification, bus, *, single_flips=False):
        require(
            isinstance(bus, str) and bus and len(bus) <= 2048 and bus.isprintable(),
            "Invalid report bus",
        )
        self.bus = bus
        self.delay = qualification.rtl.delay
        self.first_due = qualification.rtl.fill
        self.ages = {p["net"]: p["age"] for p in qualification.pins}
        self.subject = {
            "bus": bus,
            "order": ["valid", "known", "alarm", "sticky"],
            "qualification_sha256": digest(canonical(qualification.record)),
            "monitor_sha256": digest(qualification.files()["monitor.sv"]),
            "plan": qualification.record["plan"],
            "delay": self.delay,
            "first_due": self.first_due,
        }
        self.allowed = bytearray()
        self.recorded = bytearray()
        self.readings = set()
        self.forecast = bytearray()
        self.summary = None
        self.flips = None
        if single_flips:
            from .flag_flips import Flips

            self.flips = Flips(self.ages)

    def start(self, levels):
        """VCD vector levels are already in descending significance."""
        mask = value = 0
        for x in levels:
            mask = mask * 2 + int(x in "01")
            value = value * 2 + int(x == "1")
        self.recorded.append(mask * 16 + value)
        self.allowed.append(1)

    def lane(self, label, flag, data):
        if self.flips:
            self.flips.observe(label, flag, data)
        u = len(self.allowed) - 1 - self.ages[label]
        if u < 0:
            return
        old = self.allowed[u]
        after = merge(old, flag, data)
        self.allowed[u] = after
        self.readings.add((old, flag, data, after))

    def timeline(self, i):
        mask, value = divmod(self.recorded[i], 16)
        fields = spell(mask, value), " ".join(choices(self.forecast[i]))
        return (*fields, *self.flips.timeline(i)) if self.flips else fields

    def _events(self, i):
        # One bit for warm-up followed by missing, clear and failed.
        return 1 if i < self.first_due else self.allowed[i - self.delay] << 1

    def _suffix(self, end, rows, budget):
        """Find the shortest conflicting suffix of report words, keeping the taps fixed.

        Work back from either final sticky state. Until the predecessor
        set empties, at least one incoming sticky value explains the suffix.
        If the whole prefix still admits sticky true, the measured reset
        is essential. Use the same native step questions in both directions.
        """
        live = 3
        for t in range(end, -1, -1):
            if not t % 4096:
                budget.remaining()
            mask, value = divmod(self.recorded[t], 16)
            events = self._events(t)
            earlier = 0
            for prior in (1, 2):
                forecast, after = step(events, prior, mask, value)
                rows.add((events, prior, mask, value, forecast, after))
                if after & live:
                    earlier |= prior
            if not earlier:
                return {"start": t, "needs_reset": False}
            live = earlier
        require(live == 2, "Conflicting prefix still admits sticky false at reset")
        return {"start": 0, "needs_reset": True}

    def check(self, sweep, times, budget):
        require(len(times) == len(self.allowed) == len(self.recorded), "Missing reported edge")
        self.forecast = bytearray(len(times))
        conflict = sweep.conflict is not None
        if conflict:
            self.summary = {
                **self.subject,
                "status": "inconsistent_inputs",
                "input_conflict": sweep.conflict,
            }
            if not self.flips:
                return []
        # Keep a support at each cut, including the end of the scanned prefix.
        # One contradictory group can become feasible under a single lane edit.
        prefix = bytearray([1])
        prior = 1  # only sticky false after measured reset
        exact = partial = 0
        failure = None
        rows = set()
        for i, recorded in enumerate(self.recorded):
            if not i % 4096:
                budget.remaining()
            mask, value = divmod(recorded, 16)
            source = i - self.delay if i >= self.first_due else None
            events = self._events(i)
            require(events or conflict, "No qualified input completion")
            forecast, after = step(events, prior, mask, value)
            if self.flips:
                prefix.append(after)
            if not conflict:
                self.forecast[i] = forecast
            rows.add((events, prior, mask, value, forecast, after))
            if not after:
                if conflict:
                    break
                failure = {
                    "sample": i,
                    "time": times[i],
                    "source": source,
                    "observed": spell(mask, value),
                    "expected": choices(forecast),
                    "reports": self._suffix(i, rows, budget),
                }
                break
            if mask == 15 and forecast.bit_count() == 1:
                exact += 1
            else:
                partial += 1
            prior = after
        if not conflict:
            self.summary = {
                **self.subject,
                "status": "mismatch" if failure else "compatible" if partial else "match",
                "exact": exact,
                "partial": partial,
                "first_mismatch": failure,
            }
        extra = []
        if self.flips:
            if failure or conflict:
                extra = self.flips.search(self, sweep, times, prefix, rows, budget)
            self.summary["single_flips"] = self.flips.summary(self, times)
        readings = {
            bytes(
                [
                    0,
                    1,
                    *_bits(old, 3),
                    int(m in "01"),
                    int(m == "1"),
                    int(v in "01"),
                    int(v == "1"),
                    *_bits(new, 3),
                ]
            )
            for old, m, v, new in self.readings
        }
        frames = {
            bytes(
                [
                    0,
                    1,
                    *_bits(e, 4),
                    *_bits(p, 2),
                    *_bits(m, 4),
                    *_bits(v, 4),
                    *_bits(f, 8),
                    *_bits(s, 2),
                ]
            )
            for e, p, m, v, f, s in rows
        }
        return [*([_reading(readings)] if readings else []), _transition(frames), *extra]
