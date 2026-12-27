"""Exact one-clock interface for a finite-state observer.

Project away the data plane by finding a closed set of live registers.
A move is (source, complete signal word, event, target, input witness).
The word includes the current values of every offered signal. Multiple
assignments with the same effect need just one row. Rattle checks both
existence of each row and coverage of every admissible assignment.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from . import reach
from .common import Limit, canonical
from .logic import FALSE, TRUE, bit
from .model_claim import ModelClaim
from .obligations import Network
from .rtl import guarded_read
from .solver import Oracle
from .spec import integer, require

MAX_MOVES = 4096
MAX_MENU = 128
MAX_SUPPORT = 512
MAX_HORIZON = 512


def last_sample(p):
    """Last possible sample index on a finite domain, or None if a cycle exists."""
    possible = set(p.initial)
    for t in range(len(p.states)):
        possible = {p.moves[j][3] for q in possible for j in p.out[q]}
        if not possible:
            return t - 1
    return None


def explicit_columns(p, chosen):
    """Only concrete columns can serve as a decoder alphabet.

    A representative stores zero in every projected-away position even
    though the actual wire can be either value on every edge.
    """
    require(
        isinstance(chosen, (list, tuple))
        and all(type(i) is int and 0 <= i < len(p.ports) for i in chosen)
        and len(set(chosen)) == len(chosen),
        "Invalid or repeated probe column",
    )
    require(
        all(not (p.independent >> i & 1) for i in chosen),
        "Cannot use a projected independent input as a concrete probe column",
    )


def pack_words(moves, chosen):
    return [sum((move[1] >> k & 1) << j for j, k in enumerate(chosen)) for move in moves]


def check_projection(p, chosen, symbols):
    """Check all moves before joining, coalescing or dropping duplicates."""
    explicit_columns(p, chosen)
    require(
        isinstance(symbols, (list, tuple))
        and all(type(x) is int for x in symbols)
        and list(symbols) == pack_words(p.moves, chosen),
        "Probe words disagree with the transition table",
    )


def live_registers(window):
    """Follow next-state dependencies until no new current state bit appears."""
    g = window.graph
    done = set()
    while True:
        current = {int(k[2:]) for k in g.names.values() if k.startswith("q:")}
        if len(current) > reach.MAX_BITS:
            raise Limit("Control cone exceeds the reachable-state bit limit")
        if done == current:
            return sorted(current)
        for q in sorted(current - done):
            guarded_read(window.circuit, q, 1)
        done = current


def independent_inputs(window, ports, after, inputs):
    """Find independent, unaliased input bits by structural support.

    A name alone is insufficient. Follow register updates to keep hidden
    influences on later observations. A drive may not affect a second tap,
    including one that is its complement or a different alias.
    """
    g = window.graph
    candidates = {ref: i for i, ref in enumerate(ports) if g.names.get(ref, "").startswith("in:0:")}
    counts = Counter(map(abs, ports))
    roots = [window.legal, window.event, *after, *(t for t in ports if t not in candidates)]
    support = set(g.cone(roots))
    order = {name: i for i, name in enumerate(inputs)}
    return {
        tap: order[g.names[ref]]
        for ref, tap in candidates.items()
        if counts[ref] == 1 and ref not in support
    }


def unpack(names, code):
    return {k: bool(code & (1 << i)) for i, k in enumerate(names)}


def reuse(project, path, kind, *, budget=None):
    """Recreate the common transition questions. Always recheck the returned proof prefix."""
    from .engine import read_files, read_record

    if kind == "allocation":
        from .allocation import ERASURE_FORMAT, FORMAT, MATRIX_FORMAT, MAX_FILES, PIPELINE_FORMAT

        source = read_files(path, project.binding, max_files=MAX_FILES)
    else:
        source = read_files(path, project.binding)
    record = read_record(source, f"{kind}.json")
    if kind == "allocation" and record.get("format") in (PIPELINE_FORMAT, ERASURE_FORMAT):
        from .pipeline_graph import Line

        require(isinstance(record.get("line"), dict) and budget is not None, "Missing pipeline graph")
        plant = Line(project, budget, record["line"])
    else:
        require(isinstance(record.get("plant"), dict), "Missing transition certificate")
        if kind == "allocation":
            require(record.get("format") in (FORMAT, MATRIX_FORMAT), "Expected an allocation bundle")
        else:
            version = 2 if "independent" in record["plant"] else 1
            require(
                version == 1 or kind == "horizon", "Unexpected symbolic rows in tracker certificate"
            )
            require(
                record.get("format") == f"wirewitness.{kind}/{version}", f"Expected a {kind} bundle"
            )
        plant = Plant(project, record=record["plant"])
    trees = read_record(source, "proof.json").get("trees")
    require(
        isinstance(trees, list) and len(trees) >= len(plant.problems),
        f"Missing transition proofs in the {kind} bundle",
    )
    return plant, record, trees


class Plant:
    """Build or reconstruct a certified transition table for a trusted circuit."""

    def __init__(
        self, project, *, budget=None, record=None, independent=False, auto_project=False, mask=None
    ):
        w, s = project.window, project.spec
        require(s.start == "reachable", "Tracking requires start=reachable and a declared reset")
        require(
            s.last == 0, "Tracking reads the current event at every edge. Set history and delay to 0."
        )
        require(
            not any(g.storage or g.max_age is not None for g in s.candidates),
            "Tracking prices live taps. Remove storage and max_age from the menu.",
        )
        if len(w.all_taps) > MAX_MENU:
            raise Limit(f"Tracking supports at most {MAX_MENU} distinct signal bits")
        require((record is None) != (budget is None), "Choose discovery or a transition certificate")
        require(
            type(independent) is bool and not (independent and record is not None),
            "Replay uses the saved projection",
        )
        if record is not None:
            fields = {"domain", "inputs", "moves"}
            if mask is not None:
                fields.add("normalization")
            require(
                isinstance(record, dict) and set(record) - {"independent"} == fields,
                "Invalid transition table",
            )
            require(isinstance(record["domain"], dict), "Missing reset domain")
        self.w = w
        self.registers = live_registers(w)
        self.domain = reach.Domain(
            w,
            None if record is None else record["domain"],
            budget,
            registers=self.registers,
            mask=mask,
        )
        self.states = self.domain.states
        self.initial = tuple(i for i, row in enumerate(self.domain.rows) if row["parent"] is None)
        # For a reset-synchronized observer the reset image itself must
        # be exact. Reachability alone only needed closure into the whole table.
        self.reset = reach.Transition(w, self.registers, True, mask=mask)
        self.problems = list(self.domain.problems)
        initial = self.reset.closure([self.states[i] for i in self.initial])
        initial.label = "Every reset successor is an initial observer state"
        self.problems.append(initial)
        self.before = [guarded_read(w.circuit, q, 0) for q in self.registers]
        self.after = [guarded_read(w.circuit, q, 1) for q in self.registers]
        if mask is not None:
            self.after = mask.project(w.graph, self.after)
        self.ports = [t.ref for t in w.all_taps]
        self.roots = [w.legal, w.event, *self.ports, *self.after]
        self.inputs = sorted(name for name in w.graph.names.values() if name.startswith("in:0:"))
        if len(self.inputs) > MAX_SUPPORT:
            raise Limit("Too many independent step inputs")
        self.state_names = [f"q:{q}" for q in self.registers]
        require(
            set(w.graph.names.values()) == set(self.inputs + self.state_names),
            "An input is outside the one-step model",
        )
        by_key = {t.key: i for i, t in enumerate(w.all_taps)}

        def encode(taps, signals):
            # A menu is a set. Carrying into the next column would silently
            # give the plan a wire absent from this purchase.
            mask = 0
            for t in taps:
                mask |= 1 << by_key[t.key]
            actual = {t.label for i, t in enumerate(w.all_taps) if mask >> i & 1}
            require(
                actual == {name for name, _ in w.circuit.expand(signals)},
                "Packed probe menu differs from the named signals",
            )
            return mask

        self.free = encode(w.observed, s.observed)
        self.groups = [encode(a.taps, s.candidates[a.group].signals) for a in w.actions]
        self.costs = [a.cost for a in w.actions]
        if record is not None and "independent" in record:
            integer(record["independent"], "independent input mask", 1, (1 << len(self.ports)) - 1)
            independent = True
        # Each reachable state outside the reset image needs a distinct
        # incoming control move. Any nonempty model needs at least one.
        # Jointly free pins multiply this lower bound, even for a terminal
        # design. Discovery can change representation. Replay never does.
        replacements = (
            independent_inputs(w, self.ports, self.after, self.inputs)
            if independent or record is None
            else {}
        )
        minimum = max(1, len(self.states) - len(self.initial)) << len(replacements)
        overflow = record is None and bool(replacements) and minimum > MAX_MOVES
        if overflow and not (auto_project or independent):
            raise Limit(
                f"Every nonempty explicit table needs at least {minimum:,} moves. "
                "Use horizon or scan with --independent for this bus."
            )
        self.replacements = replacements if independent or overflow else {}
        self.independent = sum(1 << tap for tap in self.replacements)
        self.input_mask = sum(1 << drive for drive in self.replacements.values())
        if self.independent:
            require(
                len(self.replacements) == len(set(self.replacements.values())),
                "Two payload taps share one input",
            )
            if record is not None:
                require(
                    record.get("independent") == self.independent,
                    "Changed independent observation bits",
                )
        self.moves = self.enumerate(budget) if record is None else record["moves"]
        self.record = {"domain": self.domain.record, "inputs": self.inputs, "moves": self.moves}
        if mask is not None:
            self.record["normalization"] = mask.record
        if self.independent:
            self.record["independent"] = self.independent
        if record is not None:
            require(
                canonical(record) == canonical(self.record),
                "Unexpected input order in transition table",
            )
        self.out = defaultdict(list)
        self.validate()

    def payload_info(self):
        return {
            "independent_inputs": [
                {"tap": k, "drive": j, "name": self.w.all_taps[k].label, "input": self.inputs[j]}
                for k, j in self.replacements.items()
            ],
            "concrete_moves": str(len(self.moves) << len(self.replacements)),
        }

    def mask(self, selection):
        mask = self.free
        for j in selection:
            mask |= self.groups[j]
        # The complete pin menu is still used for counterexamples and prices.
        # Detectors and positive proofs need only the retained projection.
        return mask & ~self.independent

    def check_pins(self, selected, pins):
        """Check the implemented bus directly against purchases, without bit masks."""
        available = {t.label for t in self.w.bought(selected)}
        removed = {t.label for i, t in enumerate(self.w.all_taps) if self.independent >> i & 1}
        require(
            all(pin["net"] not in removed for pin in pins),
            "Monitor reads a projected independent input",
        )
        require(
            all(pin["net"] in available for pin in pins),
            "Monitor uses a signal outside the purchased menu",
        )

    def enumerate(self, budget):
        g = self.w.graph
        rows = []
        index = {s: i for i, s in enumerate(self.states)}
        represented = [FALSE if j in self.replacements else ref for j, ref in enumerate(self.ports)]
        zero = [-self.ports[tap] for tap in self.replacements]
        with Oracle(g, budget) as sat:
            for i, s in enumerate(self.states):
                fresh = TRUE
                while sat.sat([self.w.legal, fresh, *reach.signed(self.before, s), *zero]):
                    if len(rows) >= MAX_MOVES:
                        raise Limit(f"More than {MAX_MOVES} distinct control transitions")
                    data = sat.model()
                    values = g.evaluate(data)
                    ports = reach.code(values, self.ports)
                    event = int(bit(values, self.w.event))
                    successor = reach.code(values, self.after)
                    require(successor in index, "Unlisted next state")
                    inputs = sum(int(data[k]) << j for j, k in enumerate(self.inputs))
                    rows.append([i, ports, event, index[successor], inputs])
                    found = [
                        *reach.signed(represented, ports),
                        *reach.signed([self.w.event], event),
                        *reach.signed(self.after, successor),
                    ]
                    fresh = g.land(fresh, -g.all(found))
        return sorted(rows)

    def circuit(self, i, stimulus=None):
        fixed = unpack(self.state_names, self.states[i])
        if stimulus is not None:
            fixed.update(unpack(self.inputs, stimulus))
        # Each witness fixes the control drive, leaving all independent
        # inputs free simultaneously. Keep those free bits last so that
        # coverage search splits the relevant inputs first.
        free = {self.inputs[j] for j in self.replacements.values()}
        order = self.w.graph.names.values()
        if free:
            order = sorted(order, key=free.__contains__)
        n = Network({key: 2 if key in free else int(fixed.get(key, 2)) for key in order})
        args = {k: n.wire[name] for k, name in self.w.graph.names.items()}
        outputs = n.lower(self.w.graph, self.roots, args)
        for k in self.replacements:
            outputs[2 + k] = 0
        return n, outputs[0], outputs[1:]

    def pin_claim(self, tap, drive):
        """A named physical bit follows exactly its assigned primary input."""
        g = self.w.graph
        n = Network(dict.fromkeys(g.names.values(), 2))
        args = {ref: n.wire[name] for ref, name in g.names.items()}
        (actual,) = n.lower(g, [self.ports[tap]], args)
        ref = n.wire[self.inputs[drive]]
        claim = n.problem(f"Observation {tap} equals independent input {drive}", n.xor(actual, ref))
        claim.advice = [1, ref, 0, 0]
        return claim

    def matches(self, n, refs, j):
        _, word, event, target, _ = self.moves[j]
        bits = event | (word << 1) | (self.states[target] << (len(self.ports) + 1))
        return reach.Transition.matches(n, refs, bits)

    def validate(self):
        require(
            isinstance(self.moves, list) and 0 < len(self.moves) <= MAX_MOVES,
            "No legal move after reset or invalid table length",
        )
        self.problems.extend(self.pin_claim(k, j) for k, j in self.replacements.items())
        last = []
        for j, row in enumerate(self.moves):
            require(isinstance(row, list) and len(row) == 5, "Malformed projected transition")
            for value, bound in zip(
                row,
                (len(self.states), 1 << len(self.ports), 2, len(self.states), 1 << len(self.inputs)),
                strict=True,
            ):
                integer(value, "transition field", 0, bound - 1)
            require(row[:4] > last, "Duplicate or unordered transition")
            last = row[:4]
            i, word, _, _, data = row
            require(
                not (word & self.independent or data & self.input_mask),
                "Nonzero payload in a representative move",
            )
            self.out[i].append(j)
            n, legal, refs = self.circuit(i, data)
            name = (
                "Realize all payloads for control move" if self.independent else "Realize control move"
            )
            self.problems.append(
                n.problem(f"{name} {j}", n.inv(n.land(legal, self.matches(n, refs, j))))
            )
        for i in range(len(self.states)):
            n, legal, refs = self.circuit(i)
            missed = n.all(n.inv(self.matches(n, refs, j)) for j in self.out[i])
            self.problems.append(
                n.problem(f"All legal moves from control state {i}", n.land(legal, missed))
            )

    def project(self, mask):
        """Return port positions and compact little-endian symbols for each row."""
        mask &= ~self.independent
        chosen = [k for k in range(len(self.ports)) if mask & (1 << k)]
        return chosen, pack_words(self.moves, chosen)

    def vector(self, edges, names, *, reachable=False):
        first = self.moves[edges[0]][0]
        if reachable:
            inputs = unpack(self.state_names, self.states[first])
        else:
            seeds = self.domain.rows[first]
            require(seeds["parent"] is None, "Collision must begin at reset")
            inputs = dict(seeds["model"])
        for t, edge in enumerate(edges):
            if t:
                inputs[f"continue:{t}"] = True
            inputs.update({f"{t}/{k}": v for k, v in unpack(self.inputs, self.moves[edge][4]).items()})
        return [0, 1, *(int(inputs.get(name, False)) for name in names)]

    def history_claim(self, pairs, payment=None):
        """Rebuild actual reset runs of different lengths in ONE observation model.

        A freely observed continuation bit marks every live step. After
        termination the event is held, taps are padded with zero and legality
        stops accumulating. No clock after the conflicting sample is needed.
        """
        trials = [pairs[j] for j, _, _ in payment.rows] if payment else [pairs[-1]]
        horizon = max(len(pair["bad"]) for pair in trials)
        if horizon > MAX_HORIZON:
            raise Limit(f"The longest required collision has more than {MAX_HORIZON} steps")
        names = list(self.reset.graph.names.values())
        for t in range(horizon):
            if t:
                names.append(f"continue:{t}")
            names.extend(f"{t}/{k}" for k in self.inputs)
        n = Network(dict.fromkeys(names, 2))
        mapping = {k: n.wire[key] for k, key in self.reset.graph.names.items()}
        state = n.lower(self.reset.graph, self.reset.after, mapping)
        active, legal, event = 1, 1, 0
        free = []
        rows = []
        for t in range(horizon):
            if t:
                active = n.land(active, n.wire[f"continue:{t}"])
                free.append(active)
            pins = dict(zip(self.state_names, state, strict=True))
            pins.update({key: n.wire[f"{t}/{key}"] for key in self.inputs})
            mapping = {k: pins[key] for k, key in self.w.graph.names.items()}
            allowed, current, *values = n.lower(self.w.graph, self.roots, mapping)
            state = values[len(self.ports) :]
            legal = n.land(legal, n.nand(active, n.inv(allowed)))
            event = n.nand(n.nand(active, current), n.nand(n.inv(active), event))
            rows.append([n.land(active, p) for p in values[: len(self.ports)]])

        def words(mask):
            ports = [p for row in rows for k, p in enumerate(row) if mask & (1 << k)]
            if len(ports) > 32768:
                raise Limit("Observation history exceeds the native port limit")
            return ports

        groups = [] if payment is None else [words(bits) for bits in self.groups]
        free += words(self.free if payment else (1 << len(self.ports)) - 1)
        if len(free) > 32768:
            raise Limit("Free word exceeds the native port limit")
        vectors = [(self.vector(p["bad"], names), self.vector(p["clear"], names)) for p in trials]
        return ModelClaim(n.inputs, n.gates, legal, event, free, groups, vectors, payment)
