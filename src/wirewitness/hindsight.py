"""Exact prefix and hindsight verdicts for a contiguous finite capture."""

from .spec import require

NAMES = ("inconsistent", "clear", "failure", "ambiguous")


def status(bits):
    return int(bool(bits[0])) | (int(bool(bits[1])) << 1)


def either(bits):
    return bits[0] | bits[1]


def member(mask):
    return (mask & -mask).bit_length() - 1


def by_distance(target, end):
    """Nearest samples first, taking an earlier clock before a later one at the same distance."""
    yield target
    for step in range(1, max(target + 1, end - target)):
        if step <= target:
            yield target - step
        if target + step < end:
            yield target + step


class Sweep:
    """Reverse horizons are exclusive. A losing end h means sample h decides."""

    def __init__(self, tables, patterns, initial, *, physical=None, positions=None):
        require(patterns and initial, "A scan needs an initial state and a nonempty trace")
        self.tables, self._queries, self.initial = tables, patterns, initial
        # Tables can pack a strict subset of the physical capture pins.
        self.patterns = patterns if physical is None else physical
        self._positions = positions
        self.count = n = len(patterns)
        self.online = bytearray(n)
        self.final = bytearray(n)
        self.ends = [None] * n
        self.conflict = None
        self.width = 0
        front = [initial]
        for i, p in enumerate(patterns):
            next_states = tables.checked("post", *p, front[-1])
            if not either(next_states):
                # No unconditional reports survive a contradictory suffix.
                self.conflict = i
                return
            self.online[i] = status(next_states)
            front.append(either(next_states))

        # For increasing exclusive ends retain only the last occurrence
        # of each nonempty set. The sets are nested, so there are at most
        # as many pairs here as states, independent of trace length.
        full = tables.all_states
        future = [(n, full)]
        for i in reversed(range(n)):
            ends = [i, i]
            here = [(i, full)]
            for until, mask in future:
                before = tables.checked("pre", *patterns[i], mask)
                if not either(before):
                    break
                hits = tables.checked("overlap", front[i], *before)
                # Update both event horizons *before* merging. A value can
                # disappear at a boundary where the source union is unchanged.
                for b in (0, 1):
                    if hits[b]:
                        ends[b] = until
                if here[-1][1] == either(before):
                    here[-1] = (until, either(before))
                else:
                    here.append((until, either(before)))
            require(max(ends) == n, "Forward and reverse capture passes disagree")
            self.ends[i] = tuple(ends)
            self.final[i] = status([h == n for h in ends])
            self.width = max(self.width, len(here))
            future = here

    def decided(self, i):
        return min(self.ends[i]) if self.final[i] in (1, 2) else None

    def focus(self):
        if self.conflict is not None:
            return self.conflict
        delayed = [i for i, (a, b) in enumerate(zip(self.online, self.final, strict=True)) if a != b]
        if delayed:
            return max(delayed, key=lambda i: self.decided(i) - i)
        for kind in (3, 2):
            if kind in self.final:
                return self.final.index(kind)
        return 0

    def histories(self, target, event, end):
        """Recover a legal path and keep the two masks flanking each sampled edge."""
        tables = self.tables
        forward = [self.initial]
        for i in range(end):
            children = tables.checked("post", *self._queries[i], forward[-1])
            forward.append(children[event] if i == target else either(children))
        require(forward[-1], "Expected a surviving history")
        dest = member(forward[-1])
        edges, reverse = [None] * end, [None] * end
        back = tables.all_states
        memo = {}
        for i in reversed(range(end)):
            known, value = self._queries[i]
            allowed = 1 << event if i == target else 3
            reverse[i] = back
            # The witness stops at the same capture boundary as its rival.
            key = known, value, forward[i], allowed, dest
            if key not in memo:
                for index, (s, w, b, d, _) in enumerate(tables.plant.moves):
                    if d == dest and w & known == value and forward[i] >> s & 1 and allowed >> b & 1:
                        memo[key] = index
                        break
                require(key in memo, "No witness for the chosen suffix")
            edge = edges[i] = memo[key]
            dest = tables.plant.moves[edge][0]
            parents = tables.checked("pre", known, value, back)
            back = parents[event] if i == target else either(parents)
        require(self.initial >> dest & 1, "History does not start in the selected domain")
        return edges, forward, reverse

    def explain(self, target, cap=32):
        """Find every single missing tap/clock that separates the two sets of histories."""
        require(0 <= target < self.count, "Target is outside the capture")
        if self.conflict is not None or self.online[target] != 3:
            return None
        end = self.decided(target) if self.final[target] != 3 else self.count
        clear, f0, r0 = self.histories(target, 0, end)
        failure, f1, r1 = self.histories(target, 1, end)
        moves = self.tables.plant.moves
        total = 0
        selected = []
        for i in by_distance(target, end):
            # One shared word refutes every single reading at this clock.
            # A difference only makes it worth checking all histories.
            if moves[clear[i]][1] == moves[failure[i]][1]:
                continue
            known, value = self._queries[i]
            a = self.tables.checked("read", known, value, f0[i], r0[i], 1 if i == target else 3)
            b = self.tables.checked("read", known, value, f1[i], r1[i], 2 if i == target else 3)
            require(either(a) == either(b) == self.tables.all_pins, "No compatible reading")
            # A binary reading decides in both directions exactly when
            # neither 0 nor 1 is shared by opposite histories.
            low, high = self.tables.checked("decisive", known, *a, *b)
            useful = low | high
            total += useful.bit_count()
            while useful and len(selected) < cap:
                j = member(useful)
                selected.append({"sample": i, "pin": j, "failure_if": high >> j & 1})
                useful &= useful - 1
        if self._positions is not None:
            for reading in selected:
                reading["pin"] = self._positions[reading["pin"]]
        return {
            "target": target,
            "end": end,
            "clear": clear,
            "failure": failure,
            "single_reads": total,
            "nearest": selected,
        }
