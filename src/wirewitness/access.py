"""Certify memory bounds on legal streams after a sampled clear.

One fixed prefix per vertex is crucial. Different pairs may choose
different hidden continuations, but cannot change their prefixes. See
theory/access/Lib.antt. Use move indices in chronological order.
Lower witnesses start from sampled reset. The upper invariant supports
an independent monitor clear at any reachable plant state.
"""

from __future__ import annotations

from collections import deque
from itertools import combinations, pairwise, product

from .causal import MAX_ARCS, MAX_PAIRS
from .common import Limit
from .horizon_graph import depths
from .obligations import Network
from .residual import _read, _select
from .spec import integer, require

MAX_CUT = 256
MAX_CODES = 64
MAX_STEPS = 16384
MAX_GATES = 800_000
MAX_SEEDS = 65_536


class _Split:
    """A continuation either reads a queued event or reaches a new disagreement."""

    def __init__(self, p, mask, delay, fill, budget):
        self.n = n = len(p.states)
        self.delay = delay
        groups = {}
        for i, (a, word, event, b, _) in enumerate(p.moves):
            groups.setdefault(word & mask, {}).setdefault((a, event, b), i)
        if sum(len(row) ** 2 for row in groups.values()) > MAX_ARCS:
            raise Limit("Too many matched continuations for the legal data bound")
        edges = [{} for _ in range(n * n)]
        marked = [{} for _ in range(n * n)]
        reverse = [[] for _ in range(n * n)]
        for row in groups.values():
            budget.remaining()
            for ((a, h, b), i), ((c, k, d), j) in product(row.items(), repeat=2):
                u, v = a * n + c, b * n + d
                if v not in edges[u]:
                    edges[u][v] = i, j
                    reverse[v].append(u)
                if h != k:
                    marked[u].setdefault(v, (i, j))
        # Ranks are one plus the longest common run or zero for infinite runs.
        self.ranks = depths(edges, reverse)
        self.more = {
            u: next((e, v) for v, e in row.items() if self.ranks[v] == max(0, self.ranks[u] - 1))
            for u, row in enumerate(edges)
            if row
        }
        # Reverse BFS for a differing event followed by D common words.
        self.later = {}
        if fill > delay:
            for u, row in enumerate(marked):
                for v, e in row.items():
                    if self.available(v, delay):
                        self.later[u] = delay + 1, e, v
                        break
            queue = deque(self.later)
            while queue:
                v = queue.popleft()
                count = self.later[v][0]
                if count < fill:
                    for u in reverse[v]:
                        if u not in self.later:
                            self.later[u] = count + 1, edges[u][v], v
                            queue.append(u)

    def available(self, u, steps):
        return not self.ranks[u] or self.ranks[u] > steps

    def length(self, left, right):
        a, x = left
        b, y = right
        u = a * self.n + b
        if x != y:
            # Oldest queued event is the most significant of the D bits.
            count = self.delay + 1 - (x ^ y).bit_length()
            return count if self.available(u, count) else 0
        return self.later[u][0] if u in self.later else 0

    def witness(self, left, right):
        u = left[0] * self.n + right[0]
        steps = self.length(left, right)
        xs, ys = [], []
        while steps:
            if steps > self.delay:
                _, (i, j), u = self.later[u]
            else:
                (i, j), u = self.more[u]
            xs.append(i)
            ys.append(j)
            steps -= 1
        return [xs, ys]


def _clique(cuts, graph, goal, lower, budget):
    """Color by greedy independent sets to prune the bounded clique search."""
    adj = [0] * len(cuts)
    for i, j in combinations(range(len(cuts)), 2):
        if graph.length(cuts[i], cuts[j]):
            adj[i] |= 1 << j
            adj[j] |= 1 << i
    best = []

    def visit(path, pool):
        nonlocal best
        budget.branches += 1
        if budget.branches > budget.max_nodes:
            raise Limit("Exceeded legal packing search budget")
        budget.remaining()
        if len(path) > max(len(best), lower):
            best = path
        order = []
        colors = 0
        remaining = pool
        while remaining:
            colors += 1
            same = remaining
            while same:
                bit = same & -same
                v = bit.bit_length() - 1
                order.append((v, colors))
                remaining ^= bit
                same &= remaining & ~adj[v]
        for v, bound in reversed(order):
            if len(best) == goal or len(path) + bound <= max(lower, len(best)):
                break
            visit([*path, v], pool & adj[v])
            pool ^= 1 << v

    visit([], (1 << len(cuts)) - 1)
    return [cuts[i] for i in best]


def _discover(p, mask, delay, fill, goal, budget):
    """Keep one legal prefix per control state and pending event queue."""
    graph = _Split(p, mask, delay, fill, budget)
    frontier = {(q, 0): [] for q in p.initial}
    hold = (1 << delay) - 1
    best = None
    lower = 1
    for time in range(MAX_CUT):
        budget.remaining()
        later = {}
        for (q, pending), prefix in frontier.items():
            for i in p.out[q]:
                _, _, alarm, b, _ = p.moves[i]
                shifted = (pending << 1) | alarm
                if time >= fill and shifted >> delay:
                    # After startup each prior report must be clear. This
                    # keeps sticky false even at a later common cut.
                    continue
                key = b, shifted & hold
                if key not in later:
                    if len(later) >= MAX_PAIRS:
                        raise Limit("Too many distinct pending histories for a legal packing")
                    later[key] = [*prefix, i]
        if not later or (time >= fill and later.keys() == frontier.keys()):
            break
        frontier = later
        if time + 1 >= fill and len(frontier) > lower:
            rows = _clique(list(frontier), graph, goal, lower, budget)
            if rows:
                best = {
                    "prefixes": [frontier[row] for row in rows],
                    "pairs": [graph.witness(a, b) for a, b in combinations(rows, 2)],
                }
                lower = len(rows)
                if lower == goal:
                    break
    return best


def _pins(p, tail):
    require(tail is not None and tail.memory is not None, "Legal memory requires a window encoding")
    index = {tap.label: i for i, tap in enumerate(p.w.all_taps)}
    require(
        len(index) == len(p.ports)
        and all(pin["net"] in index and pin["index"] == j for j, pin in enumerate(tail.pins)),
        "Window pins do not match the control table",
    )
    bits = [index[pin["net"]] for pin in tail.pins]
    require(
        len(set(bits)) == len(bits) == tail.memory.width
        and all(not (p.independent >> i & 1) for i in bits),
        "Legal memory needs the explicit control pins",
    )
    if tail.memory.k > MAX_CODES:
        raise Limit(f"Legal memory certificates support at most {MAX_CODES} total codes")
    return bits


def _step(memory, pins, code, word):
    ref = memory.record["roots"][code]
    while ref >= 0:
        bit, lo, hi = memory.record["step"][ref]
        ref = hi if word >> pins[bit] & 1 else lo
    return ~ref


def _close(p, pins, memory, budget):
    """Allow the monitor to clear at any reachable plant state."""
    masks = [1 << memory.initial] * len(p.states)
    todo = deque((q, memory.initial) for q in range(len(p.states)))
    while todo:
        budget.remaining()
        q, code = todo.popleft()
        for edge in p.out[q]:
            _, word, _, after, _ = p.moves[edge]
            step = _step(memory, pins, code, word) >> 1
            if not (masks[after] >> step & 1):
                masks[after] |= 1 << step
                todo.append((after, step))
    return masks


def _reduce(p, pins, memory, masks, live, lower, budget):
    """Greedily reuse a representative with compatible legal transitions.

    No merge is needed to establish a lower bound. This search is incomplete,
    and neither the order nor the resulting representative choices are trusted.
    """
    table = [i if i in live else live[0] for i in range(memory.k)]
    if len(live) == lower:
        return table
    words = {i: set() for i in live}
    mask = sum(1 << bit for bit in pins)
    for s, word, _, _, _ in p.moves:
        for i in live:
            if masks[s] >> i & 1:
                words[i].add(word & mask)

    def agrees(c, r):
        def step(code, word):
            reply = _step(memory, pins, code, word)
            after = table[reply >> 1]
            return reply & 1, r if after == c else after

        return all(step(c, w) == step(r, w) for w in words[c])

    retained = []
    for c in sorted(live, key=lambda i: (-len(words[i]), i)):
        budget.remaining()
        for r in retained:
            if agrees(c, r):
                # Preserve idempotence even for the unused codes.
                table = [r if t == c else t for t in table]
                if len(set(table)) == lower:
                    return table
                break
        else:
            retained.append(c)
    return table


def _invariant(p, pins, memory, masks, reduce, encode, width, budget):
    """Check closure, then both observations and packed successors on the relation."""
    if len(p.moves) * (memory.k**2 + len(memory.record["step"])) > MAX_GATES:
        raise Limit("Legal data invariant exceeds the native work limit")
    codes = range(memory.k)
    if memory.k * (len(p.states) + width) + len(p.moves) * len(pins) > MAX_SEEDS:
        raise Limit("Legal data invariant exceeds the native input limit")
    seeds = {f"in:{i}:{c}": mask >> c & 1 for i, mask in enumerate(masks) for c in codes}
    for i, (_, word, _, _, _) in enumerate(p.moves):
        for bit in pins:
            seeds[f"port:{i}:{bit}"] = word >> bit & 1
    for c in codes:
        for j in range(width):
            seeds[f"pack:{c}:{j}"] = encode[c] >> j & 1
    n = Network(seeds)
    dense = [[n.wire[f"pack:{c}:{j}"] for j in range(width)] for c in codes]
    member = [[n.wire[f"in:{i}:{c}"] for c in codes] for i in range(len(p.states))]
    # Every represented DUT state must support an independent sampled clear.
    checks = [row[memory.initial] for row in member]
    # With paired encoders many legal transitions can share one probe
    # symbol. Keep a separate input for every pin of every transition.
    # Native equalities justify reusing the first symbol's transition logic.
    shared = {}
    mask = sum(1 << bit for bit in pins)
    for i, (a, word, _, b, _) in enumerate(p.moves):
        budget.remaining()
        here = [n.wire[f"port:{i}:{bit}"] for bit in pins]
        if memory.record.get("identity") == "paired":
            previous = shared.setdefault(word & mask, here)
            if previous is not here:
                checks.extend(n.inv(n.xor(x, y)) for x, y in zip(here, previous, strict=True))
                here = previous
        next_rows = _read(n, memory.record["step"], memory.record["roots"], here, memory.bits + 1)
        allowed = [[v] for v in member[b]] + [[0]] * ((1 << memory.bits) - memory.k)
        for c in codes:
            alarm, *step = next_rows[c]
            valid = _select(n, step, allowed)[0]
            if c != reduce[c]:
                other, *alternative = next_rows[reduce[c]]
                same = [n.inv(n.xor(alarm, other))]
                for a_bit, b_bit in zip(
                    _select(n, step, dense), _select(n, alternative, dense), strict=True
                ):
                    same.append(n.inv(n.xor(a_bit, b_bit)))
                valid = n.land(valid, n.all(same))
            checks.append(n.nand(member[a][c], n.inv(valid)))
        if len(n.gates) + 2 * len(checks) > MAX_GATES:
            raise Limit("Legal data invariant exceeds the native question size")
    return n.problem("Legal memory invariant and representative transitions", n.inv(n.all(checks)))


def _shape(p, tail, record, pins):
    """Bound the structural translation and index each fixed prefix once."""
    require(
        isinstance(record, dict) and set(record) == {"prefixes", "pairs", "invariant", "reduce"},
        "Invalid legal memory certificate",
    )
    prefixes, pairs, masks = record["prefixes"], record["pairs"], record["invariant"]
    require(
        isinstance(prefixes, list) and 2 <= len(prefixes) <= tail.memory.k,
        "Invalid number of legal histories",
    )
    count = len(prefixes)
    require(
        isinstance(pairs, list) and len(pairs) == count * (count - 1) // 2,
        "Missing or extra legal history pairs",
    )
    require(isinstance(masks, list) and len(masks) == len(p.states), "Invalid legal code invariant")
    used = 0
    for mask in masks:
        used |= integer(mask, "code mask", 0, (1 << tail.memory.k) - 1)
    reduce = record["reduce"]
    require(isinstance(reduce, list) and len(reduce) == tail.memory.k, "Invalid code map")
    for r in reduce:
        integer(r, "representative code", 0, tail.memory.k - 1)
        require(used >> r & 1 and reduce[r] == r, "Invalid representative")
    require(len(set(reduce)) >= count, "Fewer representatives than distinguishing histories")

    def path(row, low, high):
        require(isinstance(row, list) and low <= len(row) <= high, "Invalid legal history length")
        for edge in row:
            integer(edge, "move index", 0, len(p.moves) - 1)
        require(
            all(p.moves[i][3] == p.moves[j][0] for i, j in pairwise(row)),
            "Disconnected legal history",
        )

    cut = None
    for prefix in prefixes:
        path(prefix, cut or max(1, tail.fill), cut or MAX_CUT)
        cut = len(prefix)
        require(p.moves[prefix[0]][0] in p.initial, "Legal history must begin at reset")
        require(
            not any(p.moves[j][2] for j in prefix[tail.prior : cut - tail.delay]),
            "Sticky is not clear at the common cut",
        )
    total = cut * count
    diff = 0
    for (a, b), pair in zip(combinations(prefixes, 2), pairs, strict=True):
        require(isinstance(pair, list) and len(pair) == 2, "Expected two legal continuations")
        xs, ys = pair
        path(xs, 1, tail.fill)
        path(ys, len(xs), len(xs))
        total += 2 * len(xs)
        if total > MAX_STEPS:
            raise Limit("Legal memory certificate exceeds the step limit")
        for start, suffix in ((a, xs), (b, ys)):
            require(
                p.moves[start[-1]][3] == p.moves[suffix[0]][0],
                "Continuation does not follow its fixed prefix",
            )
        for i, j in zip(xs, ys, strict=True):
            diff |= p.moves[i][1] ^ p.moves[j][1]
        x, y = (a + xs)[-1 - tail.delay], (b + ys)[-1 - tail.delay]
        require(p.moves[x][2] != p.moves[y][2], "Lagged targets agree")
    require(not any(diff >> j & 1 for j in pins), "Continuation observations differ")
    return tuple(i for i in range(tail.memory.k) if used >> i & 1), diff == 0


def _packing(p, tail, record, pins, budget):
    """Re-evaluate actual reset and active inputs in the original one-step graph."""
    prefixes, pairs = record["prefixes"], record["pairs"]
    used = {i for row in prefixes for i in row}
    used.update(i for pair in pairs for row in pair for i in row)
    starts = sorted({p.moves[row[0]][0] for row in prefixes})
    graph = p.reset.graph
    if len(starts) * len(graph.names) + len(used) * len(p.inputs) > MAX_SEEDS:
        raise Limit("Legal continuation proof exceeds the native input limit")
    seeds = {
        f"reset:{q}:{name}": int(p.domain.rows[q]["model"][name])
        for q in starts
        for name in graph.names.values()
    }
    for i in sorted(used):
        bits = p.moves[i][4]
        for j, name in enumerate(p.inputs):
            seeds[f"move:{i}:{name}"] = bits >> j & 1
    n = Network(seeds)
    checks = []
    roots = [p.w.legal, p.w.event, *(p.ports[j] for j in pins), *p.after]

    def follow(state, edges):
        events, readings = [], []
        for i in edges:
            budget.remaining()
            drives = dict(zip(p.state_names, state, strict=True))
            drives.update({name: n.wire[f"move:{i}:{name}"] for name in p.inputs})
            actual = {k: drives[key] for k, key in p.w.graph.names.items()}
            legal, hit, *after = n.lower(p.w.graph, roots, actual)
            checks.append(legal)
            events.append(hit)
            readings.extend(after[: len(pins)])
            state = after[len(pins) :]
            checks.append(n.matches(state[::-1], p.states[p.moves[i][3]]))
            if len(n.gates) + 2 * len(checks) > MAX_GATES:
                raise Limit("Legal continuation proof exceeds the native question size")
        return state, events, readings

    def begin(prefix):
        q = p.moves[prefix[0]][0]
        controls = {k: n.wire[f"reset:{q}:{name}"] for k, name in graph.names.items()}
        reset = n.lower(graph, p.reset.after, controls)
        checks.append(n.matches(reset[::-1], p.states[q]))
        state, events, _ = follow(reset, prefix)
        checks.extend(n.inv(hit) for hit in events[tail.prior : len(events) - tail.delay])
        return state, events

    def extend(start, suffix):
        state, events = start
        _, hits, words = follow(state, suffix)
        return (events + hits)[-1 - tail.delay], words

    cuts = [begin(row) for row in prefixes]
    for (a, b), (xs, ys) in zip(combinations(cuts, 2), pairs, strict=True):
        x, left = extend(a, xs)
        y, right = extend(b, ys)
        checks.append(n.xor(x, y))
        checks.extend(n.inv(n.xor(i, j)) for i, j in zip(left, right, strict=True))
        if len(n.gates) + 2 * len(checks) > MAX_GATES:
            raise Limit("Legal continuation proof exceeds the native question size")
    return n.problem(
        "Quiet reset histories, common legal continuations and differing delayed events",
        n.inv(n.all(checks)),
    )


class Packing:
    """Structural replay. Include both problems in the horizon Rattle batch.

    Invariant row q admits original code c at bit c. The union gives live_codes,
    possibly a superset of the reachable codes. A dense implementation
    starts at initial. For code i, use the original rule at representatives[i],
    preserving its alarm and applying encode to its original successor.
    """

    def __init__(self, plant, tail, budget, record):
        pins = _pins(plant, tail)
        self.live_codes, self.all_menu = _shape(plant, tail, record, pins)
        self.representative_map = tuple(record["reduce"])
        self.representatives = tuple(sorted(set(self.representative_map)))
        self.upper = len(self.representatives)
        self.bits = (self.upper - 1).bit_length()
        self.encode = tuple(self.representatives.index(c) for c in self.representative_map)
        self.initial = self.encode[tail.memory.initial]
        bus = list(range(len(plant.ports))) if self.all_menu else pins
        self.problems = [
            _packing(plant, tail, record, bus, budget),
            _invariant(
                plant,
                pins,
                tail.memory,
                record["invariant"],
                self.representative_map,
                self.encode,
                self.bits,
                budget,
            ),
        ]
        self.record = record

    def stats(self):
        lower = len(self.record["prefixes"])
        return {
            "cut": len(self.record["prefixes"][0]),
            "pairs": len(self.record["pairs"]),
            "all_menu": self.all_menu,
            "data_states_lower": lower,
            "data_states_upper": self.upper,
            "data_bits_lower": (lower - 1).bit_length(),
            "data_bits_upper": self.bits,
        }


def find(plant, tail, budget):
    """None means no nontrivial packing found. It says nothing about feasibility."""
    pins = _pins(plant, tail)
    if tail.memory.k == 1 or not tail.fill:
        return None
    masks = _close(plant, pins, tail.memory, budget)
    used = 0
    for mask in masks:
        used |= mask
    if used.bit_count() < 2:
        return None
    record = _discover(
        plant, sum(1 << i for i in pins), tail.delay, tail.fill, used.bit_count(), budget
    )
    if record is None:
        return None
    live = tuple(i for i in range(tail.memory.k) if used >> i & 1)
    table = _reduce(plant, pins, tail.memory, masks, live, len(record["prefixes"]), budget)
    return Packing(plant, tail, budget, {**record, "invariant": masks, "reduce": table})
