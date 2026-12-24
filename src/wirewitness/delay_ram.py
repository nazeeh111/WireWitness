"""Delay a factored two-sample event through a synchronous RAM.

Discovery can fail even when another observer exists. Replay checks the
row equation and address schedule independently of how the bit was chosen.
"""

from __future__ import annotations

from collections import deque

from . import temporal_code
from .common import Limit, canonical
from .hardware import probe_map
from .obligations import Network
from .plant import explicit_columns, pack_words
from .residual import _bits, _mux, _select
from .spacing import MAX_DELAY, MAX_WORD, _add, _bounded, _equal, _lift
from .spacing_ring_rtl import RingRTL
from .spec import integer, require


class NeedsCode(Limit):
    """A one-bit partition failed. Try a general channel certificate."""


def _members(mask):
    while mask:
        single = mask & -mask
        yield single.bit_length() - 1
        mask -= single


def factor(p, symbols, width, budget):
    """Color first readings that need opposite answers on a shared second reading.

    Group edges by their intermediate state. For each follow-up word keep
    two sets of possible first words, one per event polarity. This avoids
    materializing the Cartesian product of adjacent edges.
    """
    incoming = [[0, 0] for _ in p.states]
    for word, (_, _, hit, dest, _) in zip(symbols, p.moves, strict=True):
        incoming[dest][hit] |= 1 << word
    requirements = [[0, 0] for _ in range(1 << width)]
    for word, (src, *_) in zip(symbols, p.moves, strict=True):
        for hit in (0, 1):
            requirements[word][hit] |= incoming[src][hit]
    need = live = 0
    for no, yes in requirements:
        if no & yes:
            raise Limit(
                "Two consecutive readings on this bus do not resolve the event. Try --compact."
            )
        need |= yes
        live |= no | yes

    # Prefer a conjunction when it suffices. Otherwise each common
    # follow-up with both polarities forces opposite colors.
    if all(not yes or not (no & need) for no, yes in requirements):
        # Match the ordinary pulse gate on this entire bus alphabet.
        domain = set(symbols)
        tail = {y for y, (_, yes) in enumerate(requirements) if yes}
        return {
            "candidate": _lift(set(_members(need)), domain, width),
            "zero": [],
            "one": _lift(tail, domain, width),
        }
    else:
        adj = [0] * (1 << width)
        for no, yes in requirements:
            budget.remaining()
            for v in _members(no):
                adj[v] |= yes
            for v in _members(yes):
                adj[v] |= no
        high = known = 0
        for start in _members(live):
            if (known >> start) & 1:
                continue
            known |= 1 << start
            work = deque([start])
            while work:
                v = work.popleft()
                opposite = adj[v]
                marked = opposite & known
                if marked & (high if (high >> v) & 1 else ~high):
                    raise NeedsCode(
                        "This two-sample implementation needs more than one bit between readings."
                    )
                added = opposite & ~known
                if not ((high >> v) & 1):
                    high |= added
                work.extend(_members(added))
                known |= added
    candidate = _lift(set(_members(high)), set(_members(live)), width)

    def table(group):
        used = {y for y, (no, yes) in enumerate(requirements) if (no | yes) & group}
        hits = {y for y, (_, yes) in enumerate(requirements) if yes & group}
        return _lift(hits, used, width)

    return {"candidate": candidate, "zero": table(live & ~high), "one": table(high)}


def resolve_claim(p, chosen, record, budget):
    """Check all adjacent moves, independently of the bipartite graph."""
    explicit_columns(p, chosen)
    if len(p.moves) * (1 + len(chosen)) > 65534:
        raise Limit("Too many inputs to the RAM resolver proof")
    seeds = {}
    for i, (_, word, event, _, _) in enumerate(p.moves):
        seeds[f"event:{i}"] = int(event)
        for k in chosen:
            seeds[f"pin:{i}:{k}"] = word >> k & 1
    n = Network(seeds)
    masks = [set(record[key]) for key in ("candidate", "zero", "one")]
    table = [[int(i in mask) for mask in masks] for i in range(1 << len(chosen))]
    lookup = []
    for i in range(len(p.moves)):
        lookup.append(_select(n, [n.wire[f"pin:{i}:{k}"] for k in chosen], table))
        _bounded(n, budget)
    # At a given first bit and event polarity, every outgoing move
    # of the intermediate plant state must give the required answer.
    agree = [
        [
            [n.all(n.inv(n.xor(lookup[j][1 + c], hit)) for j in p.out[s]) for hit in (0, 1)]
            for c in (0, 1)
        ]
        for s in range(len(p.states))
    ]
    checks = []
    for i, (_, _, _, s, _) in enumerate(p.moves):
        hit = n.wire[f"event:{i}"]
        low, high = agree[s]
        checks.append(_mux(n, lookup[i][0], _mux(n, hit, *low), _mux(n, hit, *high)))
    question = n.problem(
        "Resolve the event from one stored bit and the next probe word", n.inv(n.all(checks))
    )
    _bounded(n, budget)
    return question


def schedule_claim(record, delay, fill):
    """A write is first read D-2 clocks later, and fill is first set at F-1.

    All additions here are modular. Testing an arbitrary origin includes
    starts adjacent to a pointer wrap. There are at most eight free bits.
    """
    w = record["address_bits"]
    k = delay - 2
    seeds = {f"cursor:{i}": 2 for i in range(w)}
    for key in ("distance", "stop"):
        for i in range(w):
            seeds[f"{key}:{i}"] = (record[key] >> i) & 1
    n = Network(seeds)

    def word(key):
        return [n.wire[f"{key}:{i}"] for i in range(w)]

    one = _bits(1, w)
    minus, _ = _add(n, [n.inv(v) for v in word("distance")], one)
    start = cursor = word("cursor")
    checks = []
    for j in range(k + 1):
        read, _ = _add(n, cursor, minus)
        back = _equal(n, read, start)
        checks.append(back if j == k else n.inv(back))
        cursor, _ = _add(n, cursor, one)
    age = _bits(0, w)
    stop = word("stop")
    for j in range(fill):
        ready = _equal(n, age, stop)
        checks.append(ready if j + 1 == fill else n.inv(ready))
        age, _ = _add(n, age, one)
    return n.problem(
        "Check every wrap, first read and startup threshold of the circular buffer",
        n.inv(n.all(checks)),
    )


class DelayedRAM(RingRTL):
    """A one-bit-per-word circular recorder with no clear on the RAM contents."""

    def __init__(self, p, chosen, delay, prior, budget, *, record=None):
        self.delay = integer(delay, "RAM delay", 3, MAX_DELAY)
        self.prior = integer(prior, "RAM lookback", 0, MAX_DELAY)
        self.fill = delay + prior
        if not 1 <= len(chosen) <= MAX_WORD:
            raise Limit("The RAM implementation needs one to eight explicit pins")
        explicit_columns(p, chosen)
        self._origin = p.w.origin
        self.chosen = sorted(chosen, key=lambda k: p.w.all_taps[k].label)
        self.pins = probe_map(p.w, self)
        self.width = len(self.pins)
        require(self.width == len(chosen), "Aliased RAM tap")
        symbols = pack_words(p.moves, self.chosen)
        if record is None:
            try:
                record = factor(p, symbols, self.width, budget)
            except NeedsCode:
                record = {"channel": temporal_code.discover(p, symbols, self.width, budget)}
            record.update(
                address_bits=(self.fill - 1).bit_length(), distance=delay - 2, stop=self.fill - 1
            )
        require(
            isinstance(record, dict)
            and set(record) - {"address_bits", "distance", "stop"}
            in ({"candidate", "zero", "one"}, {"channel"})
            and {"address_bits", "distance", "stop"} <= record.keys(),
            "Malformed RAM certificate",
        )
        for key in () if "channel" in record else ("candidate", "zero", "one"):
            values = record[key]
            require(
                isinstance(values, list) and len(values) <= 1 << self.width, "Invalid resolver table"
            )
            for value in values:
                integer(value, "resolver word", 0, (1 << self.width) - 1)
            require(values == sorted(set(values)), "Repeated or unordered resolver word")
        self.address_bits = integer(record["address_bits"], "RAM address bits", 1, 8)
        require(self.address_bits == (self.fill - 1).bit_length(), "Incorrect RAM address width")
        for key in ("distance", "stop"):
            integer(record[key], key, 0, (1 << self.address_bits) - 1)
        self.record = record
        self._subject = canonical([record, self.chosen, self.pins, delay, prior])
        if "channel" in record:
            self.code, self.problems = temporal_code.verify(
                p, self.chosen, symbols, record["channel"], budget
            )
        else:
            self.candidate = record["candidate"]
            self.confirm = record["one"]
            self.when_zero = record["zero"]
            self.problems = [resolve_claim(p, self.chosen, record, budget)]
        self._verified_code = self.code
        self.problems.append(schedule_claim(record, self.delay, self.fill))
        budget.remaining()

    def check_binding(self):
        r = self.record
        require(
            self._subject == canonical([r, self.chosen, self.pins, self.delay, self.prior])
            and self.fill == self.delay + self.prior
            and self.width == len(self.chosen)
            and self.address_bits == r["address_bits"]
            and r["stop"] == self.fill - 1
            and r["distance"] == self.delay - 2
            and self.code == self._verified_code
            and (
                self.code is not None
                or canonical([self.candidate, self.when_zero, self.confirm])
                == canonical([r["candidate"], r["zero"], r["one"]])
            ),
            "RAM implementation differs from the proof subject",
        )

    def rtl(self):
        self.check_binding()
        return super().rtl()

    def stats(self):
        self.check_binding()
        depth = 1 << self.address_bits
        registers = self.address_bits + 3 + (self.code.bits if self.code else 1)
        if self.code:
            plan = self.record["channel"]
            info = {
                "pending_code": {
                    "bits": self.code.bits,
                    "raw_bits": len(plan["raw"]),
                    "clique": plan["clique"],
                    "messages": len({k for _, k in plan["encoder"]}),
                }
            }
        else:
            info = {
                "candidate": self.candidate,
                "confirm_zero": self.when_zero,
                "confirm_one": self.confirm,
            }
        return {
            "kind": "ram",
            "valid": "warm",
            "delay": self.delay,
            "previous_samples": self.prior,
            "address_bits": self.address_bits,
            "ram_bits": depth,
            "register_bits": registers,
            "state_bits": depth + registers,
            "sticky_bits": 1,
            **info,
        }
