"""Replay a finite observer driven by elapsed phase, pre-edge sticky and data.

A cycle in the phase counter permits unbounded operation. Each related
configuration has one obligation per plant move, including realizations
hidden by the bus. The solver's support relation is never trusted.
"""

from __future__ import annotations

from collections import deque

from .access import MAX_GATES, MAX_SEEDS
from .common import Limit, canonical, digest
from .hardware import probe_map
from .obligations import Network
from .plant import explicit_columns, pack_words
from .scheduled_rtl import ScheduledRTL
from .spec import integer, require

MAX_RULES = 4096
MAX_EDGES = 16384


def _closure(p, t, budget):
    """Reconstruct the inductive relation from the submitted rules."""
    words = pack_words(p.moves, t.chosen)
    by_key = {row[:4]: j for j, row in enumerate(t.rules)}
    work = deque((0, 0, q, 0, 0) for q in range(len(p.states)))
    index = {u: i for i, u in enumerate(work)}
    used, edges = set(), []
    while work:
        budget.remaining()
        row = work.popleft()
        age, sticky, q, pending, code = row
        for i in p.out[q]:
            rule = by_key.get((age, sticky, code, words[i]))
            require(rule is not None, "Missing a scheduled rule on a legal path")
            used.add(rule)
            _, _, hit, dst, _ = p.moves[i]
            alarm, after = t.rules[rule][-2:]
            phase = age + 1 if age + 1 < t.transient + t.period else t.transient
            queue = ((pending << 1) | hit) % (1 << t.delay)
            new = phase, sticky | (alarm if age >= t.fill else 0), dst, queue, after
            if new not in index:
                index[new] = len(index)
                work.append(new)
            edges.append((index[row], i, rule, index[new]))
            if len(edges) > MAX_EDGES:
                raise Limit("Scheduled observer relation exceeds the transition limit")
    require(len(used) == len(t.rules), "Unused scheduled rule")
    require(len({u[-1] for u in index}) == t.states, "Unused scheduled code")
    return list(index), edges


def _step_problem(p, t, rows, edges, budget):
    """Base and step checks on every row of a finite relation.

    The host chooses the incidence lists and translates the RTL. Rattle
    evaluates the one-step graph and matches each reading, event, queue,
    register and control successor against the actual table and relation.
    """
    seeds = {}
    a = (t.transient + t.period - 1).bit_length()
    b = (t.states - 1).bit_length()

    def fields(prefix, values, widths):
        if len(seeds) + sum(widths) > MAX_SEEDS:
            raise Limit("Scheduled observer exceeds the native input limit")
        vectors = []
        for k, (x, count) in enumerate(zip(values, widths, strict=True)):
            bits = []
            for j in range(count):
                bits.append(2 + len(seeds))
                seeds[f"{prefix}:{k}:{j}"] = x >> j & 1
            vectors.append(bits)
        return vectors

    relation = [
        fields(
            f"row:{i}", (age, flag, p.states[q], queue, data), (a, 1, len(p.state_names), t.delay, b)
        )
        for i, (age, flag, q, queue, data) in enumerate(rows)
    ]
    table = [
        fields(f"rule:{j}", rule, (a, 1, b, len(t.chosen), 1, b)) for j, rule in enumerate(t.rules)
    ]
    inputs = [fields(f"move:{i}", [move[4]], [len(p.inputs)])[0] for i, move in enumerate(p.moves)]
    n = Network(seeds)
    checks = []

    def equal(left, right):
        checks.extend(n.inv(n.xor(x, y)) for x, y in zip(left, right, strict=True))

    def match(bits, value):
        checks.append(n.matches(bits[::-1], value))

    for i, (phase, flag, state, queue, data) in enumerate(relation):
        match(state, p.states[rows[i][2]])
        if i < len(p.states):
            match(phase + flag + queue + data, 0)
            match(state, p.states[i])

    roots = [p.w.legal, p.w.event, *(p.ports[j] for j in t.chosen), *p.after]
    for src, idx, rule, dst in edges:
        budget.remaining()
        phase, flag, state, queue, data = relation[src]
        later, held, target, shifted, code = relation[dst]
        clock, sticky, key, symbol, reply, step = table[rule]
        # One table row serves every hidden realization of its key.
        equal(phase + flag + data, clock + sticky + key)
        match(state, p.states[p.moves[idx][0]])
        drives = dict(zip(p.state_names, state, strict=True))
        drives.update(zip(p.inputs, inputs[idx], strict=True))
        mapping = {k: drives[name] for k, name in p.w.graph.names.items()}
        legal, hit, *values = n.lower(p.w.graph, roots, mapping)
        checks.append(legal)
        equal(values, symbol + target)
        equal(step, code)
        delayed = [hit, *queue]
        equal(delayed[:-1], shifted)
        # A deterministic public counter is independent of observed data.
        age = rows[src][0]
        match(phase, age)
        match(later, t.transient if age + 1 == t.transient + t.period else age + 1)
        equal(reply, [delayed[-1] if age >= t.fill else 0])
        equal(held, [n.nand(n.inv(flag[0]), n.inv(reply[0]))])
        if len(n.gates) + 2 * len(checks) > MAX_GATES:
            raise Limit("Scheduled observer exceeds the native question limit")
    return n.problem(
        "Scheduled rules on every legal step from any reachable entry", n.inv(n.all(checks))
    )


class Scheduled(ScheduledRTL):
    def __init__(self, p, time, chosen, record, budget):
        require(
            isinstance(record, dict) and set(record) == {"transient", "period", "states", "rules"},
            "Invalid scheduled implementation",
        )
        self.delay, self.prior, self.fill = time.delay, time.prior, time.fill
        self.states = integer(record["states"], "scheduled codes", 1, 64)
        self.transient = integer(record["transient"], "scheduled transient", self.fill, 255)
        self.period = integer(record["period"], "scheduled period", 1, 256 - self.transient)
        self._origin = p.w.origin
        explicit_columns(p, chosen)
        self.chosen = tuple(sorted(chosen, key=lambda i: p.w.all_taps[i].label))
        self.pins = probe_map(p.w, self)
        self.width = max(1, len(self.pins))
        rules = record["rules"]
        require(
            isinstance(rules, list)
            and 1 <= len(rules) <= MAX_RULES
            and all(isinstance(row, list) and len(row) == 6 for row in rules),
            "Invalid scheduled rule table",
        )
        self.rules = tuple(tuple(row) for row in rules)
        self.record = record
        self._bound = self._identity()
        self._shape()
        rows, edges = _closure(p, self, budget)
        self.relation, self.transitions = len(rows), len(edges)
        self.problems = [_step_problem(p, self, rows, edges, budget)]

    def _identity(self):
        return digest(
            canonical(
                [
                    self.record,
                    self.rules,
                    self.pins,
                    self.chosen,
                    self.delay,
                    self.prior,
                    self.fill,
                    self.transient,
                    self.period,
                    self.states,
                    self.width,
                ]
            )
        )

    def check_binding(self):
        require(self._identity() == self._bound, "Changed scheduled proof subject")

    def stats(self):
        self.check_binding()
        phase_bits = (self.transient + self.period - 1).bit_length()
        bits = (self.states - 1).bit_length()
        return {
            "kind": "scheduled",
            "valid": "warm",
            "delay": self.delay,
            "previous_samples": self.prior,
            "transient": self.transient,
            "period": self.period,
            "phase_bits": phase_bits,
            "sticky_bits": 1,
            "data_states": self.states,
            "data_bits": bits,
            "state_bits": phase_bits + bits + 1,
            "rules": len(self.rules),
            "relation": self.relation,
            "transitions": self.transitions,
        }
