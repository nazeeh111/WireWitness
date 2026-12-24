"""Compile fixed-delay observation to sparse sets of pending positive histories.

A separate product certificate must establish separation at the chosen delay.
This module implements its decoder and checks the local transition logic.
"""

from __future__ import annotations

from collections import defaultdict, deque

from .common import Limit
from .hardware import probe_map
from .obligations import Network
from .spec import integer, require
from .stream_rtl import Monitor

LEGAL, HIT = -1, -2
MAX_DELAY = 512
MAX_EDGES = 65536
MAX_LIVE = 8192
MAX_SAMPLES = 32768


def closure(initial, graph):
    seen = set(initial)
    queue = deque(seen)
    while queue:
        for node in graph[queue.popleft()]:
            if node not in seen:
                seen.add(node)
                queue.append(node)
    return seen


def partition(nodes, edges, reset=None, budget=None):
    """Merge equal future behaviour, or equal incoming equations with equal resets."""
    adj = defaultdict(list)
    for q, word, r in edges:
        if reset is None:
            adj[q].append((word, r))
        elif r >= 0:
            adj[r].append((word, q))
    color = {q: int(reset is not None and q in reset) for q in nodes}
    while True:
        if budget is not None:
            budget.remaining()
        groups, refined = {}, {}
        for q in nodes:
            sig = frozenset((w, color.get(r, r)) for w, r in adj[q])
            refined[q] = groups.setdefault((color[q], sig), len(groups))
        if refined == color:
            return color
        color = refined


def layers(plant, symbols, delay):
    """Node age 0 tracks all histories. Age k tracks a positive k clocks ago."""
    n = len(plant.states)
    if delay > MAX_DELAY or (delay + 3) * len(plant.moves) > MAX_EDGES:
        raise Limit("Too many pending transition terms to build the delayed monitor")
    arcs = set()
    for (q, _, event, r, _), word in zip(plant.moves, symbols, strict=True):
        arcs.add((q, word, LEGAL))
        arcs.add((q, word, r))
        if event:
            arcs.add((q, word, n + r if delay else HIT))
        for k in range(1, delay + 1):
            arcs.add((n * k + q, word, n * (k + 1) + r if k < delay else HIT))
    # Remove pending bits that can never be set or can never contribute
    # to either output. A final legal edge still counts at a dead end.
    forward, reverse = defaultdict(set), defaultdict(set)
    for q, _, r in arcs:
        forward[q].add(r)
        reverse[r].add(q)
    keep = closure(plant.initial, forward) & closure([LEGAL, HIT], reverse)
    nodes = sorted(keep - {LEGAL, HIT})
    require(nodes, "No active clock is possible from reset")
    if len(nodes) > MAX_LIVE:
        raise Limit("Too many live state and age pairs for a delayed monitor")
    edges = sorted((q, w, r) for q, w, r in arcs if q in keep and r in keep)
    return nodes, edges


def project(edges, group):
    return sorted({(group[q], w, group.get(r, r)) for q, w, r in edges})


def cubes(words, width):
    """Pair neighbouring patterns differing in just one fixed probe bit."""
    terms = {((1 << width) - 1, w) for w in words}
    for j in range(width):
        bit = 1 << j
        merged = set()
        for mask, word in terms:
            if (mask, word ^ bit) in terms:
                merged.add((mask ^ bit, word & ~bit))
            else:
                merged.add((mask, word))
        terms = merged
    return sorted(terms)


def predicate_problem(words, terms, width, index):
    """A universal question over physical probe codes, including every absent word."""
    g = Network({f"probe[{j}]": 2 for j in range(width)})

    def match(mask, word):
        return g.all(
            g.wire[f"probe[{j}]"] if word >> j & 1 else g.inv(g.wire[f"probe[{j}]"])
            for j in range(width)
            if mask >> j & 1
        )

    direct = g.all(g.inv(match((1 << width) - 1, word)) for word in words)
    folded = g.all(g.inv(match(mask, word)) for mask, word in terms)
    result = g.problem(
        f"Delay predicate {index} agrees with exact observation words", g.xor(direct, folded)
    )

    def split(j, active):
        if j == width or not active:
            return [0]
        parts = (split(j + 1, [x for x in active if (x >> j) & 1 == b]) for b in (0, 1))
        return [1, j + 2, *(x for child in parts for x in child)]

    # This is an untrusted covering proposal. Every nonmatching subtree
    # must close even with its unexamined probe bits left free.
    result.advice = split(0, words)
    return result


def disj(terms):
    return " || ".join(terms) or "1'b0"


def vector(bits):
    return "{" + ", ".join(reversed(bits)) + "}"


class DelayedMonitor(Monitor):
    """Use only after the caller has checked observational separation."""

    def __init__(self, plant, chosen, symbols, delay, *, budget=None):
        self.delay = integer(delay, "detection delay")
        self._origin = getattr(plant.w, "origin", None)
        self.plant = plant
        self.chosen = list(chosen)
        self.symbols = list(symbols)
        require(
            all(type(j) is int and 0 <= j < len(plant.w.all_taps) for j in self.chosen)
            and all(type(v) is int for v in self.symbols)
            and plant.project(sum(1 << j for j in self.chosen)) == (self.chosen, self.symbols),
            "Delayed monitor received the wrong symbol projection",
        )
        self.async_clear = False
        self.pins = probe_map(plant.w, self)
        require(
            [p["net"] for p in self.pins] == [t.label for t in self.taps(plant.w)],
            "Pin order does not agree with the projected words",
        )
        self.width = max(1, len(self.pins))
        nodes, self.raw = layers(plant, self.symbols, delay)
        self.vertices = nodes
        self.group = partition(nodes, self.raw, budget=budget)
        reduced = project(self.raw, self.group)
        initials = {self.group[x] for x in plant.initial if x in self.group}
        self.groups = sorted(set(self.group.values()))
        self.slot = partition(self.groups, reduced, initials, budget=budget)
        self.bits = len(set(self.slot.values()))
        self.count = delay.bit_length()
        self.memory = self.bits + self.count
        self.initial = sum(1 << bit for bit in {self.slot[g] for g in initials})
        relation = defaultdict(list)
        for q, w, r in project(reduced, self.slot):
            relation[q, r].append(w)
        words = sorted({tuple(v) for v in relation.values()})
        if sum(len(v) for v in words) * self.width > MAX_EDGES:
            raise Limit("Delayed monitor has too many distinct observation predicates")
        self.terms = [cubes(v, len(self.pins)) for v in words]
        ids = {v: k for k, v in enumerate(words)}
        self.actions = defaultdict(list)
        for (q, r), v in relation.items():
            self.actions[r].append((q, ids[tuple(v)]))
        self.equations, self.problems = self.coefficients()
        # Keep the full additional native relation question small.
        # The external step miter still checks every support vector.
        self.full_support = len(self.vertices) + len(self.pins) <= 12
        if self.full_support:
            self.problems.append(self.support_problem())
        self.rules = self.vectors()
        if budget is not None:
            budget.remaining()

    def coefficients(self):
        """Derive each register's input predicates directly from raw edges.

        OR the members of each equal-future class. Two classes may share
        a register only when reset and every predecessor coefficient agree.
        Compare per-class equations to the actual emitted predicates, even
        when a full miter over all simultaneous support bits is too large.
        """
        future = defaultdict(set)
        incoming = defaultdict(lambda: defaultdict(set))
        for x, w, y in self.raw:
            dest = self.group.get(y, y)
            future[x].add((w, dest))
            incoming[dest][self.slot[self.group[x]]].add(w)
        signature = {}
        for x in self.vertices:
            require(
                signature.setdefault(self.group[x], future[x]) == future[x],
                "Merged support vertices have different futures",
            )

        initial = {self.group[x] for x in self.plant.initial if x in self.group}
        for c in self.groups:
            require(
                bool((self.initial >> self.slot[c]) & 1) == (c in initial),
                "Shared support register has the wrong reset",
            )
        require(set(self.actions) <= {HIT, LEGAL, *range(self.bits)}, "Invalid register target")

        uses = {}
        equations = []
        for dest in [LEGAL, HIT, *self.groups]:
            compact = {}
            for slot, predicate in self.actions.get(self.slot.get(dest, dest), ()):
                require(
                    slot not in compact and 0 <= slot < self.bits and 0 <= predicate < len(self.terms),
                    "Invalid input to compact register",
                )
                compact[slot] = predicate
            require(set(incoming[dest]) == set(compact), "Missing or extra support coefficient")
            for slot, idx in sorted(compact.items()):
                words = incoming[dest][slot]
                require(uses.setdefault(idx, words) == words, "Inconsistent shared input predicate")
                equations.append([dest, slot, idx])
        require(set(uses) == set(range(len(self.terms))), "Unused support predicate")
        questions = [
            predicate_problem(sorted(uses[i]), terms, len(self.pins), i)
            for i, terms in enumerate(self.terms)
        ]
        return equations, questions

    def certificate(self):
        return {
            "format": "wirewitness.support/1",
            "classes": [[x, self.group[x]] for x in self.vertices],
            "registers": [self.slot[g] for g in self.groups],
            "reset": self.initial,
            "equations": self.equations,
            "predicates": self.terms,
            "legal": LEGAL,
            "hit": HIT,
        }

    def support_problem(self):
        """A full local set update on arbitrary raw support, under the alias relation.

        A register is represented by one arbitrary nonempty class of
        vertices. All other classes sharing it must agree on their OR.
        Every physical register assignment has such a representation.
        """
        labels = [f"probe[{j}]" for j in range(len(self.pins))]
        g = Network({k: 2 for k in [*labels, *(f"support[{v}]" for v in self.vertices)]})
        membership = {v: g.wire[f"support[{v}]"] for v in self.vertices}

        def any_of(values):
            return g.inv(g.all(g.inv(v) for v in values))

        owners = {}
        agreement = []
        for c in self.groups:
            summary = any_of(membership[q] for q in self.vertices if self.group[q] == c)
            k = self.slot[c]
            if k in owners:
                agreement.append(g.inv(g.xor(summary, owners[k])))
            else:
                owners[k] = summary
        probes = [g.wire[k] for k in reversed(labels)]
        exact = defaultdict(list)
        for q, w, r in self.raw:
            exact[self.group.get(r, r)].append(g.land(membership[q], g.matches(probes, w)))
        selectors = [
            any_of(
                g.all(
                    g.wire[name] if word >> j & 1 else g.inv(g.wire[name])
                    for j, name in enumerate(labels)
                    if mask >> j & 1
                )
                for mask, word in terms
            )
            for terms in self.terms
        ]
        wrong = []
        for c in [LEGAL, HIT, *self.groups]:
            k = self.slot.get(c, c)
            compact = any_of(g.land(owners[q], selectors[i]) for q, i in self.actions[k])
            wrong.append(g.xor(compact, any_of(exact[c])))
        root = g.land(g.all(agreement), any_of(wrong))
        return g.problem("Pending support, legal and delayed hit agree with raw layers", root)

    def stats(self):
        return {
            "delay": self.delay,
            "support_question": self.full_support,
            "kind": "support",
            "valid": "warm_and_possible",
            "layer_bits": (self.delay + 1) * len(self.plant.states),
            "live_bits": len(self.vertices),
            "future_classes": len(self.groups),
            "support_bits": self.bits,
            "startup_bits": self.count,
            "sticky_bits": 1,
            "state_bits": self.memory + 1,
            "predicates": len(self.terms),
            "patterns": sum(map(len, self.terms)),
            "coefficients": len(self.equations),
        }

    def rtl(self):
        code = [
            "// Synchronous clear must span a rising edge with the DUT reset.",
            f"// Immediately before edge t >= {self.delay}, report the event at t - {self.delay}.",
            "// Observe every active clock. An impossible prefix suppresses valid until reset.",
            *(f"// probe[{p['index']}] = {p['net']}" for p in self.pins),
            "module ww_monitor(",
            "    input wire clk, clear,",
            f"    input wire [{self.width - 1}:0] probe,",
            "    output wire valid, alarm,",
            "    output reg sticky",
            ");",
            f"    reg [{self.memory - 1}:0] ww_memory;",
        ]
        for i, terms in enumerate(self.terms):
            enabled = disj(
                f"((probe & {self.width}'d{mask}) == {self.width}'d{word})" if mask else "1'b1"
                for mask, word in terms
            )
            code.append(f"    wire read_{i} = {enabled};")

        def expr(r):
            return disj(f"(ww_memory[{s}] && read_{i})" for s, i in self.actions[r])

        for j in range(self.bits):
            code.append(f"    wire state_{j} = {expr(j)};")
        update = [f"state_{j}" for j in range(self.bits)]
        if self.count:
            d = f"{self.count}'d{self.delay}"
            code.extend(
                [
                    f"    wire [{self.count - 1}:0] age = ww_memory[{self.memory - 1}:{self.bits}];",
                    f"    wire ready = age == {d};",
                    f"    wire [{self.count - 1}:0] advance = age < {d} ? age + 1'b1 : {d};",
                ]
            )
            update.append("advance")
        else:
            code.append("    wire ready = 1'b1;")
        code.extend(
            [
                f"    wire legal = {expr(LEGAL)};",
                f"    wire hit = {expr(HIT)};",
                "    assign valid = !clear && ready && legal;",
                "    assign alarm = valid && hit;",
                "    always @(posedge clk) begin",
                f"        if (clear) ww_memory <= {self.memory}'d{self.initial};",
                f"        else ww_memory <= {vector(update)};",
                "        if (clear) sticky <= 0;",
                "        else if (alarm) sticky <= 1;",
                "    end",
                "endmodule",
                "",
            ]
        )
        return "\n".join(code)

    def miter(self):
        """Compare arbitrary raw support sets with the generated register update.

        A class bit is the OR of its member bits. Aliased classes must all
        agree with the shared register. The SAT input is free to represent
        any witness, including the one setting all members to that register.
        """
        g = len(self.groups)
        rows = {v: i for i, v in enumerate(self.vertices)}
        code = [
            "module ww_step(",
            "    input wire clk, clear,",
            f"    input wire [{self.width - 1}:0] probe,",
            f"    input wire [{len(rows) - 1}:0] raw,",
            "    output wire outputs_ok, state_ok",
            ");",
            f"    wire [{self.memory - 1}:0] memory;",
            "    wire valid, alarm, sticky;",
            "    ww_monitor dut(.clk(clk), .clear(clear), .probe(probe), .valid(valid),",
            "                   .alarm(alarm), .sticky(sticky), .ww_memory(memory));",
            f"    reg [{g - 1}:0] expected;",
            "    reg pending, latched;",
        ]
        incoming = defaultdict(list)
        for s, w, r in self.raw:
            match = f"probe == {self.width}'d{w}" if self.pins else "1'b1"
            incoming[self.group.get(r, r)].append(f"(raw[{rows[s]}] && ({match}))")
        next_bits = []
        before = []
        after = []
        resets = {self.group[x] for x in self.plant.initial if x in self.group}
        members = defaultdict(list)
        for q, c in self.group.items():
            members[c].append(f"raw[{rows[q]}]")
        for c in self.groups:
            m = f"memory[{self.slot[c]}]"
            before.append(f"({m} == ({disj(members[c])}))")
            after.append(f"({m} == expected[{c}])")
            code.append(f"    wire next_{c} = {disj(incoming[c])};")
            next_bits.append(f"next_{c}")
        code.append(f"    wire related = {' && '.join(before)};")
        if self.count:
            d = f"{self.count}'d{self.delay}"
            code.extend(
                [
                    f"    wire [{self.count - 1}:0] age = memory[{self.memory - 1}:{self.bits}];",
                    f"    wire ready = !(age < {d} || age > {d});",
                    f"    reg [{self.count - 1}:0] count;",
                    f"    always @(posedge clk) count <= clear ? 0 : (age >= {d} ? {d} : age + 1);",
                ]
            )
            after.append("(age == count)")
        else:
            code.append("    wire ready = 1'b1;")
        code.extend(
            [
                f"    wire supported = !clear && ready && ({disj(incoming[LEGAL])});",
                f"    wire event_bit = supported && ({disj(incoming[HIT])});",
                "    assign outputs_ok = !(clear || related) ||",
                "        ((valid == supported) && (alarm == event_bit));",
                "    always @(posedge clk) begin",
                "        pending <= clear || related;",
                f"        expected <= clear ? {g}'d{sum(1 << c for c in resets)} : {vector(next_bits)};",
                "        latched <= !clear && (sticky || event_bit);",
                "    end",
                f"    assign state_ok = !pending || ((sticky == latched) && {' && '.join(after)});",
                "endmodule",
                "",
            ]
        )
        return "\n".join(code)

    def vectors(self):
        """Include each chosen transition after a reset path and seek D more steps."""
        p = self.plant
        prefix = {s: [] for s in p.initial}
        todo = deque(prefix)
        while todo:
            s = todo.popleft()
            for j in p.out[s]:
                t = p.moves[j][3]
                if t not in prefix:
                    prefix[t] = [*prefix[s], j]
                    todo.append(t)
        # The longest available continuation may be shorter than D.
        # In that case no final decision is demanded for the target.
        ext = []
        for _ in range(self.delay):
            step = {}
            for j, (q, _, _, r, _) in enumerate(p.moves):
                if not ext or r in ext[-1]:
                    step.setdefault(q, j)
            ext.append(step)
        vectors = []
        for j, (s, _, _, r, _) in enumerate(p.moves):
            path = [*prefix[s], j]
            for step in reversed(ext):
                if r in step:
                    path.append(step[r])
                    r = p.moves[path[-1]][3]
            if len(vectors) + len(path) + 1 > MAX_SAMPLES:
                break
            vectors.append(None)
            for k, move in enumerate(path):
                valid = int(k >= self.delay)
                event = p.moves[path[k - self.delay]][2] if valid else 0
                vectors.append((self.symbols[move], valid, event))
        start = {self.symbols[j] for s in p.initial for j in p.out[s]}
        bad = 0
        while bad in start:
            bad += 1
        if bad < 1 << len(self.pins):
            vectors.extend([None, (bad, 0, 0), *[(min(start), 0, 0)] * (self.delay + 1)])
        return vectors

    def testbench(self):
        code = [
            "module ww_replay;",
            "    reg clk = 0, clear = 0, latched = 0;",
            f"    reg [{self.width - 1}:0] probe = 0;",
            "    wire valid, alarm, sticky;",
            "    ww_monitor dut(.*);",
            f"    task step(input reset, input [{self.width - 1}:0] word, input ready, input hit);",
            "        begin",
            "            clear = reset; probe = word; #1;",
            '            if (valid !== ready || alarm !== hit) $fatal(1, "Delayed decision");',
            '            if (!reset && sticky !== latched) $fatal(1, "Previous sticky");',
            "            latched = !reset && (latched || hit);",
            "            clk = 1; #1; clk = 0;",
            '            if (sticky !== latched) $fatal(1, "Sticky update");',
            f'            if (reset && dut.ww_memory !== {self.memory}\'d{self.initial}) $fatal(1, "Reset");',
            "        end",
            "    endtask",
            "    initial begin",
        ]
        for row in self.rules:
            if row is None:
                code.append("        step(1, 0, 0, 0);")
            else:
                word, valid, event = row
                code.append(f"        step(0, {self.width}'d{word}, {valid}, {event});")
        code.extend(
            [
                '        $display("WIREWITNESS STREAM PASS");',
                "        $finish;",
                "    end",
                "endmodule",
                "",
            ]
        )
        return "\n".join(code)

    def validate(self, project, files, timeout):
        result = super().validate(project, files, timeout)
        result["simulated_reset_edges"] = self.rules.count(None)
        result["simulated_samples"] = result.pop("simulated_rules") - result["simulated_reset_edges"]
        return result
