"""Find single recorded bit changes that would explain an entire qualified trace.

One physical reading belongs to one source and can only affect that source's
report row. The prior sticky bit couples successive rows. Never edit a VCD or
use the observations hypothesized here to change the actual event verdicts.
"""

from __future__ import annotations

from .flag_audit import _bits, _matrix, _network, merge, step
from .spec import require

FIELDS = ("report", "present", "probe")
LEVELS = "01x"
PREVIEW = 12


def join(a, b):
    """Join the supports on either side of a single reading of the same launch."""
    return (a & b) | (b if a & 1 else 0) | (a if b & 1 else 0)


def _groups(rows):
    """Two delivered values must agree. An absent side contributes no value."""
    net = _network([("left", 3), ("right", 3), ("joined", 3)])
    possible = [[] for _ in range(3)]
    for i in range(3):
        for j in range(3):
            if i and j and i != j:
                continue
            possible[i or j].append(net.nand(net.wire[f"left[{i}]"], net.wire[f"right[{j}]"]))
    expected = [net.inv(net.all(xs)) for xs in possible]
    frames = {bytes([0, 1, *_bits(a, 3), *_bits(b, 3), *_bits(c, 3)]) for a, b, c in rows}
    return _matrix("Combine two groups of readings of the same launch", net, expected, frames)


def _intersection(rows):
    net = _network([("outgoing", 2), ("suffix", 2), ("fits", 1)])
    result = net.nand(net.nand(2, 4), net.nand(3, 5))
    frames = {bytes([0, 1, *_bits(a, 2), *_bits(b, 2), int(c)]) for a, b, c in rows}
    return _matrix("A sticky value must survive both parts of the trace", net, [result], frames)


def _code(level):
    return int(level) if level in "01" else 2


class Flips:
    def __init__(self, ages):
        self.raw = {label: bytearray() for label in ages}
        self.masks = {}

    def observe(self, label, mark, data):
        self.raw[label].append(3 * _code(mark) + _code(data))

    def payloads(self, label):
        """Expose the captured payloads separately from trusted readings."""
        return "".join("01?"[code % 3] for code in self.raw[label])

    def timeline(self, i):
        if not self.masks:
            return ("", "", "")
        return tuple(hex(self.masks[k][i]) for k in FIELDS)

    def _changes(self, audit, source, joins, initial=None):
        """At each pin, reuse every other pin via two linear scans."""
        values = [
            (bit, source + age, *divmod(self.raw[label][source + age], 3))
            for bit, (label, age) in enumerate(audit.ages.items())
            if 0 <= source + age < len(audit.recorded)
        ]

        def extend(group, mark, data):
            a, b = LEVELS[mark], LEVELS[data]
            merged = merge(group, a, b)
            audit.readings.add((group, a, b, merged))
            return merged

        # Before sample zero the sampled reset is an immutable copy. It can
        # constrain the value but has no reporter row or editable lane.
        left = [1 if initial is None else 2 << initial]
        for _, _, mark, data in values:
            left.append(extend(left[-1], mark, data))
        expected = audit.allowed[source] if source >= 0 else 0
        require(left[-1] == expected, "Lane order changed event support")
        right = 1
        for j in reversed(range(len(values))):
            bit, at, mark, data = values[j]
            other = join(left[j], right)
            joins.add((left[j], right, other))
            if mark < 2:
                yield "present", at, bit, extend(other, 1 - mark, data) << 1
            if data < 2 and mark != 0:
                yield "probe", at, bit, extend(other, mark, 1 - data) << 1
            right = extend(right, mark, data)

    def search(self, audit, sweep, times, prefix, rows, budget):
        """Cut each trial between the unchanged prefix and the unchanged suffix."""
        n = len(times)
        require(all(len(r) == n for r in self.raw.values()), "Missing physical reading")
        self.masks = {k: [0] * n for k in FIELDS}
        joins, intersections = set(), set()
        if sweep.conflict is not None:
            # One physical bit belongs to one launch. Distinct broken
            # launches cannot be repaired by a single change.
            broken = (
                k - sweep.line.depth for k, pair in enumerate(sweep.first) if max(pair) < sweep.empty
            )
            source = next(broken, None)
            require(source is not None, "Missing conflicting launch")
            if next(broken, None) is not None:
                return []
            if not audit.first_due <= source + audit.delay < n:
                # Reset padding, a skipped launch or a still pending report.
                # The edit can only restore the tap group. All reports must
                # already fit, including those after the first bad reading.
                if prefix[-1]:
                    for field, at, j, new in self._changes(
                        audit, source, joins, sweep.initial(source)
                    ):
                        if new:
                            self.masks[field][at] |= 1 << j
                return [_groups(joins)] if joins else []
            # A conflicting due group has no events. Prefix and suffix
            # supports can meet only at that deadline, through a lane edit.
            require(audit.allowed[source] == 0, "Conflicting group still admits an event")
        live = 3
        # prefix ends at the first contradiction. Later edits cannot undo it.
        for t in range(n - 1, -1, -1):
            if t % 256 == 0:
                budget.remaining()
            mask, value = divmod(audit.recorded[t], 16)
            events = audit._events(t)

            def fits(active, prior, recorded, mask=mask, live=live):
                forecast, after = step(active, prior, mask, recorded)
                rows.add((active, prior, mask, recorded, forecast, after))
                ok = bool(after & live)
                intersections.add((after, live, ok))
                return ok

            if t + 1 < len(prefix):
                before = prefix[t]
                for k in range(4):
                    if mask >> k & 1 and fits(events, before, value ^ (1 << k)):
                        self.masks["report"][t] |= 1 << k
                if t >= audit.first_due:
                    for field, at, j, new in self._changes(audit, t - audit.delay, joins):
                        if new != events and fits(new, before, value):
                            self.masks[field][at] |= 1 << j
            # Only the untouched row can constrain an edit at an earlier deadline.
            live = sum(bit for bit in (1, 2) if fits(events, bit, value))
            if not live:
                break
        return [*([_groups(joins)] if joins else []), _intersection(intersections)]

    def summary(self, audit, times):
        if not self.masks:
            return {"status": "not_needed", "count": None}
        totals = {k: sum(v.bit_count() for v in self.masks[k]) for k in FIELDS}
        examples = []
        names = list(audit.ages)
        for i, time in enumerate(times):
            for field in FIELDS:
                bits = self.masks[field][i]
                while bits and len(examples) < PREVIEW:
                    j = (bits & -bits).bit_length() - 1
                    if field == "report":
                        name = audit.subject["order"][3 - j]
                        old = (audit.recorded[i] >> j) & 1
                        due = i
                        source = i - audit.delay if i >= audit.first_due else None
                    else:
                        name = names[j]
                        mark, data = divmod(self.raw[name][i], 3)
                        old = mark if field == "present" else data
                        source = i - audit.ages[name]
                        due = source + audit.delay
                        if not audit.first_due <= due < len(times):
                            due = None
                        if source < 0:
                            source = None
                    examples.append(
                        {
                            "sample": i,
                            "time": time,
                            "field": field,
                            "bit": j,
                            "name": name,
                            "before": old,
                            "after": 1 - old,
                            "report": due,
                            "source": source,
                        }
                    )
                    bits &= bits - 1
            if len(examples) == PREVIEW:
                break
        return {
            "status": "checked",
            "count": sum(totals.values()),
            "counts": totals,
            "examples": examples,
        }
