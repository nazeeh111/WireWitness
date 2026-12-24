"""A delay line for events that resolve in one clock with a known minimum spacing.

Unknown search outcomes carry no negative result. An accepted plan needs
an exact resolver, a separation invariant and a physically legal pulse
cycle. All of them refer to the same already certified transition rows.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .common import Limit, canonical
from .hardware import probe_map
from .obligations import Network
from .plant import explicit_columns, pack_words
from .residual import _bits, _mux, _select
from .spacing_rtl import SpacedRTL
from .spec import integer, require

MAX_DELAY = 128
MAX_WORD = 8
MAX_BLOCK = 10
MAX_ENTRIES = 128
MAX_RANK = 32
MAX_GATES = 800_000


def _distances(p, start, *, quiet=False):
    """Shortest directed paths. A quiet path contains no firing edge."""
    prev = {i: None for i in sorted(start)}
    distance = dict.fromkeys(prev, 0)
    todo = deque(prev)
    while todo:
        state = todo.popleft()
        for i in p.out[state]:
            _, _, event, b, _ = p.moves[i]
            if b not in prev and not (quiet and event):
                distance[b] = distance[state] + 1
                prev[b] = i
                todo.append(b)
    return distance, prev


def _path(p, prev, q):
    path = []
    while prev[q] is not None:
        i = prev[q]
        path.append(i)
        q = p.moves[i][0]
    return path[::-1]


def _lift(positive, domain, width):
    """Simplify on don't-care words without suppressing a real input."""
    mask = (1 << width) - 1
    for bit in range(width):
        rest = mask ^ 1 << bit
        if not ({x & rest for x in positive} & {x & rest for x in domain - positive}):
            mask = rest
    keys = {x & mask for x in positive}
    return [x for x in range(1 << width) if x & mask in keys]


def discover(plant, symbols, width, budget):
    """Infer the two-factor predicate and an exact cooldown certificate."""
    p = plant
    fired = {b for _, _, e, b, _ in p.moves if e}
    # A firing edge into a terminal state can never be reported at a
    # positive delay. Its word need not be a candidate. Preserve this
    # distinction in the public spacing claim as well as in rule_claim.
    heads = {symbols[i] for i, (_, _, e, b, _) in enumerate(p.moves) if e and p.out[b]}
    tails = {symbols[j] for b in fired for j in p.out[b]}
    could_confirm = {a for i, (a, *_) in enumerate(p.moves) if symbols[i] in tails}
    for i, (_, _, event, b, _) in enumerate(p.moves):
        if not event and symbols[i] in heads and b in could_confirm:
            raise Limit("No two-factor resolver found on this bus. Try --legal-data.")
    ranks, _ = _distances(p, fired)
    h = min(
        (ranks[a] for i, (a, *_) in enumerate(p.moves) if symbols[i] in heads and a in ranks),
        default=MAX_RANK + 1,
    )
    if h > MAX_RANK:
        raise Limit("No repeating pulse found within the spacing limit. Try --compact.")
    reachable, entry = _distances(p, p.initial, quiet=True)
    # A quiet loop pads every history to the same age. A path of h
    # quiet samples followed by a pulse returns to its starting state.
    for s in reachable:
        budget.remaining()
        hold = next((i for i in p.out[s] if not p.moves[i][2] and p.moves[i][3] == s), None)
        if hold is None or s not in fired:
            continue
        dist, prev = _distances(p, [s], quiet=True)
        for j, (a, _, event, b, _) in enumerate(p.moves):
            if event and b == s and dist.get(a) == h:
                return {
                    "candidate": _lift(heads, set(symbols), width),
                    "confirm": _lift(tails, set(symbols), width),
                    "gap": h + 1,
                    "age": [min(h, ranks.get(q, h)) for q in range(len(p.states))],
                    "seed": _path(p, entry, s),
                    "hold": hold,
                    "cycle": [*_path(p, prev, a), j],
                }
    raise Limit("No matching quiet loop and pulse cycle found. Try --legal-data.")


def cardinalities(delay, gap):
    """Count binary words with at least gap-1 zeroes between set bits."""
    counts = [1]
    for d in range(1, delay + 1):
        counts.append(counts[d - 1] + counts[max(0, d - gap)])
    return counts


def choose_blocks(counts, cap):
    """Minimize register bits for this block family. Break ties by total table size."""
    best = [(0, 0, ())]
    for i in range(1, len(counts)):
        options = []
        for span in range(1, min(i, cap) + 1):
            if counts[span] > MAX_ENTRIES:
                break
            w, entries, parts = best[i - span]
            bits = (counts[span] - 1).bit_length()
            options.append((w + bits, entries + (bits + 1) * (1 << bits), (*parts, span)))
        best.append(min(options))
    return list(best[-1][2]), [item[0] for item in best]


def sparse(word, gap):
    return not any(word & (word >> j) for j in range(1, gap))


@dataclass(frozen=True)
class Block:
    size: int
    bits: int
    words: tuple[int, ...]
    table: tuple[tuple[int, ...], ...]
    first: bool

    @classmethod
    def build(cls, size, gap, first):
        words = tuple(w for w in range(1 << size) if sparse(w, gap))
        require(len(words) <= MAX_ENTRIES, "Pulse block exceeds the local word limit")
        enc = {word: i for i, word in enumerate(words)}
        bits = (len(words) - 1).bit_length()

        def step(q, pair):
            old = words[q] if q < len(words) else 0
            if first and not (pair & 2):
                old &= ~1
            nxt = ((old << 1) | (pair & 1)) & ((1 << size) - 1)
            return (enc.get(nxt, 0) << 1) | (old >> (size - 1))

        rows = tuple(tuple(step(q, pair) for pair in range(4)) for q in range(1 << bits))
        return cls(size, bits, words, rows, first)


def _bounded(net, budget):
    budget.remaining()
    if len(net.gates) > MAX_GATES:
        raise Limit("Pulse certificate exceeds the native gate budget")


def _equal(net, a, b):
    return net.all(net.inv(net.xor(x, y)) for x, y in zip(a, b, strict=True))


def block_claim(block, gap):
    """Check a whole local transition, independent of the other registers.

    The interface is one incoming bit, one confirmation bit and one
    outgoing bit. The first block resolves the previous candidate. On
    legal histories every new local word satisfies the spacing condition.
    """
    b = block
    n = Network({f"bit:{i}": 2 for i in range(b.bits + 2)})
    ins, ok, *q = range(2, len(n.seeds))
    decoder = [_bits(x, b.size) for x in b.words]
    old = _select(n, q, decoder)
    if b.first:
        old[0] = n.land(old[0], ok)
    expected = [ins, *old[:-1]]
    carry = old[-1]
    table = [_bits(v, b.bits + 1) for row in b.table for v in row]
    out, *dest = _select(n, [ins, ok, *q], table)
    after = _select(n, dest, decoder)

    def fits(word):
        return n.all(
            n.nand(word[i], word[j])
            for i in range(len(word))
            for j in range(i + 1, min(i + gap, len(word)))
        )

    legal = fits(expected)
    correct = _equal(n, after, expected)
    valid = _select(n, dest, [[int(i < len(b.words))] for i in range(1 << b.bits)])[0]
    checks = [
        n.matches(_select(n, [0] * b.bits, decoder), 0),
        n.inv(n.xor(carry, out)),
        valid,
        fits(after),
        _mux(n, legal, n.matches(dest, 0), correct),
    ]
    label = "newest" if b.first else "older"
    return n.problem(f"Every transition of a {b.size}-clock {label} pulse block", n.inv(n.all(checks)))


def _add(n, a, b):
    carry = 0
    out = []
    for x, y in zip(a, b, strict=True):
        pair = n.xor(x, y)
        out.append(n.xor(pair, carry))
        carry = n.nand(n.nand(pair, carry), n.nand(x, y))
    return out, carry


def _less(n, a, b):
    # Scan least significant first so the highest differing bit wins.
    lt = 0
    for x, y in zip(a, b, strict=True):
        lt = _mux(n, n.xor(x, y), lt, y)
    return lt


def number_claim(counts, gap):
    """Check the claimed integer for every prefix length without machine overflow."""
    width = max(c.bit_length() for c in counts)
    seeds = {f"size:{d}:{i}": c >> i & 1 for d, c in enumerate(counts) for i in range(width)}
    n = Network(seeds)
    terms = [[n.wire[f"size:{d}:{j}"] for j in range(width)] for d in range(len(counts))]
    checks = [n.matches(terms[0][::-1], 1)]
    for d in range(1, len(counts)):
        total, carry = _add(n, terms[d - 1], terms[max(0, d - gap)])
        checks.extend([n.inv(carry), _equal(n, total, terms[d])])
    return n.problem("Exact pulse-word recurrence with no discarded carry", n.inv(n.all(checks)))


def price_claim(record, actual):
    """A lower bound against *every* partition into admitted local blocks.

    V(0)=0 and V(t+k) <= V(t)+cost(k) telescope along any partition.
    Only the proposed plan must attain the bound. Neither its score for
    tie-breaking nor the optimizer is trusted by replay.
    """
    c, v = record["counts"], record["potential"]
    last = len(c) - 1
    cap = min(last, record["cap"])
    width = (last + MAX_BLOCK).bit_length()
    seeds = {f"V:{d}:{i}": w >> i & 1 for d, w in enumerate(v) for i in range(width)}
    seeds.update({f"words:{k}:{j}": c[k] >> j & 1 for k in range(1, cap + 1) for j in range(cap + 1)})
    n = Network(seeds)
    terms = [[n.wire[f"V:{d}:{j}"] for j in range(width)] for d in range(last + 1)]
    checks = [n.matches(terms[0][::-1], 0), n.matches(terms[-1][::-1], actual)]
    for k in range(1, cap + 1):
        count = [n.wire[f"words:{k}:{j}"] for j in range(cap + 1)]
        if c[k] > MAX_ENTRIES:
            checks.append(_less(n, _bits(MAX_ENTRIES, cap + 1), count))
            continue
        cost = (c[k] - 1).bit_length()
        require(cost > 0, "Empty pulse alphabet")
        checks.append(_less(n, _bits(1 << (cost - 1), cap + 1), count))
        checks.append(n.inv(_less(n, _bits(1 << cost, cap + 1), count)))
        for t in range(last - k + 1):
            total, carry = _add(n, terms[t], _bits(cost, width))
            checks.extend([n.inv(carry), n.inv(_less(n, total, terms[t + k]))])
    return n.problem("No admissible pulse block partition uses fewer data bits", n.inv(n.all(checks)))


def rule_claim(p, chosen, plan, budget):
    """Prove the one-clock resolver and cooldown by induction over moves.

    age[s] lower-bounds the number of previous quiet moves on every
    path to s since the last hit. Before the first hit no restriction
    is needed. After a hit, age is zero and can grow by at most one.
    """
    explicit_columns(p, chosen)
    h = plan["gap"] - 1
    seeds = {f"quiet:{s}:{j}": int(value > j) for s, value in enumerate(plan["age"]) for j in range(h)}
    for i, (_, word, hit, _, _) in enumerate(p.moves):
        seeds[f"hit:{i}"] = int(hit)
        for k in chosen:
            seeds[f"tap:{i}:{k}"] = word >> k & 1
    if len(seeds) > 65534:
        raise Limit("Too many inputs to pulse spacing proof")
    n = Network(seeds)
    quiet = [[n.wire[f"quiet:{s}:{j}"] for j in range(h)] for s in range(len(p.states))]

    def mask(key):
        indices = set(plan[key])
        return [[int(i in indices)] for i in range(1 << len(chosen))]

    ready, answer = mask("candidate"), mask("confirm")
    x, y = [], []
    checks = []
    for i, (s, _, _, t, _) in enumerate(p.moves):
        word = [n.wire[f"tap:{i}:{k}"] for k in chosen]
        x.append(_select(n, word, ready)[0])
        y.append(_select(n, word, answer)[0])
        hit = n.wire[f"hit:{i}"]
        if h:
            checks.append(n.nand(x[-1], n.inv(quiet[s][-1])))
        for j, after in enumerate(quiet[t]):
            # after implies this edge is quiet and a path to its source
            # has at least j preceding quiet moves (or no earlier hit).
            enough = n.land(n.inv(hit), quiet[s][j - 1] if j else 1)
            checks.append(n.nand(after, n.inv(enough)))
        _bounded(n, budget)
    all_high = [n.all(y[j] for j in p.out[s]) for s in range(len(p.states))]
    all_low = [n.all(n.inv(y[j]) for j in p.out[s]) for s in range(len(p.states))]
    for i, (_, _, _, t, _) in enumerate(p.moves):
        if p.out[t]:
            flag = n.wire[f"hit:{i}"]
            on = n.land(x[i], all_high[t])
            off = n.nand(x[i], n.inv(all_low[t]))
            checks.append(_mux(n, flag, off, on))
    question = n.problem(
        "Resolve each pulse at the next sample and preserve the spacing", n.inv(n.all(checks))
    )
    _bounded(n, budget)
    return question


def cycle_claim(p, plan, budget):
    """Replay a concrete reset, the quiet entry, a hold and the entire pulse cycle."""
    hold = plan["hold"]
    cycle = plan["cycle"]
    seed = plan["seed"]
    root = p.moves[hold][0]
    start = p.moves[seed[0]][0] if seed else root
    require(start in p.initial, "Pulse entry must begin at sampled reset")
    graph = p.reset.graph
    drives = p.domain.rows[start]["model"]
    seeds = {f"reset:{name}": int(drives[name]) for name in graph.names.values()}
    for i in sorted({*seed, hold, *cycle}):
        for j, name in enumerate(p.inputs):
            seeds[f"move:{i}:{name}"] = p.moves[i][4] >> j & 1
    if len(seeds) > 65534:
        raise Limit("Too many inputs to pulse cycle proof")
    n = Network(seeds)
    state = n.lower(
        graph, p.reset.after, {k: n.wire[f"reset:{name}"] for k, name in graph.names.items()}
    )
    checks = [n.matches(state[::-1], p.states[start])]

    def follow(current, i, hit):
        a, _, _, b, _ = p.moves[i]
        checks.append(n.matches(current[::-1], p.states[a]))
        bits = dict(zip(p.state_names, current, strict=True))
        bits.update({name: n.wire[f"move:{i}:{name}"] for name in p.inputs})
        refs = {k: bits[name] for k, name in p.w.graph.names.items()}
        allowed, event, *after = n.lower(p.w.graph, [p.w.legal, p.w.event, *p.after], refs)
        checks.extend([allowed, event if hit else n.inv(event), n.matches(after[::-1], p.states[b])])
        _bounded(n, budget)
        return after

    for i in seed:
        state = follow(state, i, False)
    checks.append(_equal(n, follow(state, hold, False), state))
    rest = state
    for k, i in enumerate(cycle):
        state = follow(state, i, k + 1 == len(cycle))
    checks.append(_equal(n, state, rest))
    return n.problem("Reset reaches a quiet loop and a repeatable pulse cycle", n.inv(n.all(checks)))


def _validate(p, plan, width, delay):
    require(
        isinstance(plan, dict)
        and set(plan)
        == {
            "hold",
            "cycle",
            "seed",
            "gap",
            "candidate",
            "confirm",
            "age",
            "counts",
            "sizes",
            "cap",
            "potential",
        },
        "Malformed pulse plan",
    )
    gap = integer(plan["gap"], "pulse distance", 1, MAX_RANK + 1)
    cap = integer(plan["cap"], "pulse block limit", 1, MAX_BLOCK)

    def row(key, lo, hi):
        values = plan[key]
        require(isinstance(values, list) and lo <= len(values) <= hi, f"Invalid pulse {key}")
        return values

    integer(plan["hold"], "hold move", 0, len(p.moves) - 1)
    for edge in [*row("cycle", gap, gap), *row("seed", 0, len(p.states))]:
        integer(edge, "pulse move", 0, len(p.moves) - 1)
    for value in row("age", len(p.states), len(p.states)):
        integer(value, "quiet age", 0, gap - 1)
    for name in ("candidate", "confirm"):
        values = row(name, 1, 1 << width)
        for w in values:
            integer(w, "pulse input", 0, (1 << width) - 1)
        require(values == sorted(set(values)), "Duplicate or unordered pulse word")
    for d, count in enumerate(row("counts", delay + 1, delay + 1)):
        integer(count, "pulse cardinality", 1, 1 << d)
    for d, potential in enumerate(row("potential", delay + 1, delay + 1)):
        integer(potential, "pulse width potential", 0, d)
    sizes = row("sizes", 1, delay)
    for size in sizes:
        integer(size, "pulse block length", 1, cap)
    require(sum(sizes) == delay, "Pulse blocks do not cover the delay")


class Spaced(SpacedRTL):
    """A local shift proof per distinct block, independent of the global state count."""

    def __init__(self, p, chosen, delay, prior, budget, *, cap=None, record=None):
        self.delay = integer(delay, "pulse delay", 1, MAX_DELAY)
        self.prior = integer(prior, "pulse lookback", 0, MAX_DELAY)
        self.fill = delay + prior
        if not 1 <= len(chosen) <= MAX_WORD:
            raise Limit("Pulse coding needs from one to eight explicit bus bits")
        explicit_columns(p, chosen)
        self._origin = p.w.origin
        self.chosen = sorted(chosen, key=lambda i: p.w.all_taps[i].label)
        self.pins = probe_map(p.w, self)
        self.width = len(self.pins)
        require(self.width == len(self.chosen), "Aliased pulse pins")
        if record is None:
            cap = integer(cap, "pulse block limit", 1, MAX_BLOCK)
            symbols = pack_words(p.moves, self.chosen)
            record = discover(p, symbols, self.width, budget)
            counts = cardinalities(delay, record["gap"])
            sizes, potential = choose_blocks(counts, cap)
            record.update(counts=counts, cap=cap, sizes=sizes, potential=potential)
        _validate(p, record, self.width, delay)
        # Capture the inputs to the native questions before the emitter
        # sees them. A shared mutation must not change the implementation,
        # SAT reference and simulation oracle while leaving the claim fixed.
        self._subject = canonical([record, self.chosen, self.pins, delay, prior])
        self.record = record
        self.candidate = record["candidate"]
        self.confirm = record["confirm"]
        gap = record["gap"]
        self.problems = [
            rule_claim(p, self.chosen, record, budget),
            cycle_claim(p, record, budget),
            number_claim(record["counts"], gap),
        ]
        templates = {}
        self.blocks = []
        for i, size in enumerate(record["sizes"]):
            key = (size, i == 0)
            if key not in templates:
                b = templates[key] = Block.build(size, gap, i == 0)
                require(len(b.words) == record["counts"][size], "Different local pulse cardinality")
                self.problems.append(block_claim(b, gap))
            self.blocks.append(templates[key])
        self._codebooks = tuple(self.blocks)  # frozen tables used by block_claim
        self.bits = sum(b.bits for b in self.blocks)
        self.problems.append(price_claim(record, self.bits))
        self.minimum = record["counts"][-1]
        self.lower = (self.minimum - 1).bit_length()
        require(self.lower <= self.bits, "Pulse cardinality exceeds implemented capacity")
        budget.remaining()

    def check_binding(self):
        """Tie the physical lookup tables and controls to the proof subject."""
        r = self.record
        require(
            self._subject == canonical([r, self.chosen, self.pins, self.delay, self.prior])
            and canonical([self.candidate, self.confirm]) == canonical([r["candidate"], r["confirm"]])
            and self.width == len(self.chosen)
            and self.fill == self.delay + self.prior
            and tuple(self.blocks) == self._codebooks
            and [b.size for b in self.blocks] == r["sizes"]
            and all(b.first == (i == 0) for i, b in enumerate(self.blocks))
            and self.bits == sum(b.bits for b in self.blocks)
            and self.minimum == r["counts"][-1]
            and self.lower == (self.minimum - 1).bit_length(),
            "Pulse implementation differs from the native proof subject",
        )

    def rtl(self):
        self.check_binding()
        return super().rtl()

    def stats(self):
        self.check_binding()
        return {
            "kind": "pulse",
            "valid": "warm",
            "delay": self.delay,
            "previous_samples": self.prior,
            "state_bits": self.bits + self.fill.bit_length() + 1,
            "startup_bits": self.fill.bit_length(),
            "sticky_bits": 1,
            "data_bits": self.bits,
            # Decimal text avoids losing integer precision in a web viewer.
            "minimum_states": str(self.minimum),
            "minimum_bits": self.lower,
            "pulse_distance": self.record["gap"],
            "pulse_scope": "reportable_events",
            "block_lengths": self.record["sizes"],
            "block_limit": self.record["cap"],
            "candidate": self.candidate,
            "confirm": self.confirm,
        }
