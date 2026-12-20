"""Bind a finite message alphabet to the legal samples of an RTL project."""

from __future__ import annotations

from . import channel_lut, proposal, reach
from .channel_graph import MAX_ROWS
from .channel_support import projected_encoder
from .common import Error, Limit
from .logic import TRUE, Graph, bit
from .model_claim import ModelClaim
from .obligations import Network
from .optimum import Optimum
from .packing import Payment
from .plant import live_registers
from .solver import Oracle
from .spec import integer, require


def lookup(n, pins, table, width):
    """Sum all cared minterms. Unlisted words default to zero in this model."""
    terms = [(n.matches(pins, x), code) for x, code in table]
    return [
        n.inv(n.all(n.inv(test) for test, code in terms if code >> i & 1))
        for i in reversed(range(width))
    ]


class Relation:
    """Certify either two contradictory samples or a complete legal table."""

    def __init__(self, w, signals, *, budget=None, record=None):
        self.w = w
        self.refs = signals
        self.roots = [ref for group in signals for ref in group]
        self.problems = []
        require((record is None) != (budget is None), "Supply discovery or a channel certificate")
        self.domain = None
        if w.spec.start == "reachable":
            registers = live_registers(w)
            data = None if record is None else record.get("domain")
            require(record is None or isinstance(data, dict), "Missing reachability domain")
            w.domain = reach.Domain(w, data, budget, registers=registers)
            self.domain = w.domain.record
            self.problems.extend(w.domain.problems)
            w.legal = w.graph.land(w.legal, w.domain.member)
        g = w.graph
        cone = g.cone([w.legal, *self.roots])
        self.inputs = {i: g.names[i] for i in cone if i in g.names}
        self.size = len(self.inputs)
        if self.size > 512:
            raise Limit("Channel support exceeds 512 inputs. Narrow the RTL cone.")
        if record is None:
            found = self.discover(budget)
            if not found:
                raise Error("No legal samples found. Check the reset and assumptions.")
            self.rows = [list(t) for t in sorted(found)]
            self.words = [found[t] for t in sorted(found)]
        else:
            self.rows = record["rows"]
            self.words = record["witnesses"]
        self.bind(cone, hidden=None if record is None else record["hidden"] is not None)

    def opposed(self, budget):
        """Try two independent runs before enumerating a potentially large relation."""
        pair = Graph(2 * budget.max_nodes + 100000)
        terms = [self.w.legal, *self.roots]
        a = pair.import_from(self.w.graph, terms, {}, "A/")
        b = pair.import_from(self.w.graph, terms, {}, "B/")
        differing = [pair.xor(left, right) for left, right in zip(a[1:], b[1:], strict=True)]
        split = len(self.refs[0]) + len(self.refs[1])
        with Oracle(pair, budget) as sat:
            if not sat.sat([a[0], b[0], -pair.any(differing[:split]), pair.any(differing[split:])]):
                return None
            bits = sat.model()
        samples = {}
        for prefix in ("A/", "B/"):
            values = {k: bits.get(prefix + k, False) for k in self.w.graph.names.values()}
            slots = self.w.graph.evaluate(values)
            require(bit(slots, self.w.legal), "Channel proposal violates the legal endpoint")
            row = tuple(reach.code(slots, reversed(r)) for r in self.refs)
            samples[row] = sum(int(values[k]) << i for i, k in enumerate(self.inputs.values()))
        require(
            len(samples) == 2 and len({row[:2] for row in samples}) == 1,
            "Invalid hidden pair proposal",
        )
        return samples

    def discover(self, budget):
        w = self.w
        g = w.graph
        found = {}
        first = {}

        def add(values, word):
            row = tuple(reach.code(values, reversed(r)) for r in self.refs)
            found.setdefault(row, word)
            other = first.setdefault(row[:2], row)
            if other != row:
                return {other: found[other], row: word}
            if len(found) > MAX_ROWS:
                raise Limit(f"More than {MAX_ROWS} projected rows. Narrow the requested interface.")

        if self.size <= 10:
            # On small cones simply propose every projected row directly.
            values = dict.fromkeys(g.names.values(), False)
            for word in range(1 << self.size):
                if word % 32 == 0:
                    budget.remaining()
                for k, key in enumerate(self.inputs.values()):
                    values[key] = bool(word >> k & 1)
                slots = g.evaluate(values)
                if bit(slots, w.legal) and (hidden := add(slots, word)):
                    return hidden
        else:
            if hidden := self.opposed(budget):
                return hidden
            with Oracle(g, budget) as solver:
                fresh = TRUE
                while solver.sat([w.legal, fresh]):
                    inputs = solver.model()
                    slots = g.evaluate(inputs)
                    word = sum(int(inputs[name]) << i for i, name in enumerate(self.inputs.values()))
                    if hidden := add(slots, word):
                        return hidden
                    fixed = reach.signed(self.roots, reach.code(slots, self.roots))
                    fresh = g.land(fresh, -g.all(fixed))
        return found

    def network(self, word=None):
        seeds = {
            key: 2 if word is None else (word >> k) & 1 for k, key in enumerate(self.inputs.values())
        }
        n = Network(seeds)
        outputs = n.lower(
            self.w.graph,
            [self.w.legal, *self.roots],
            {i: n.wire[key] for i, key in self.inputs.items()},
        )
        return n, outputs[0], outputs[1:]

    def bind(self, cone, *, hidden):
        require(
            isinstance(self.rows, list)
            and 0 < len(self.rows) <= MAX_ROWS
            and isinstance(self.words, list)
            and len(self.words) == len(self.rows),
            "Expected a nonempty table with one witness per row",
        )
        if len(cone) * len(self.rows) > 1_000_000:
            raise Limit("Projected witnesses exceed the circuit work limit. No channel verdict.")
        full, legal, ports = self.network()
        covered = []
        previous = None
        for j, (row, word) in enumerate(zip(self.rows, self.words, strict=True)):
            require(isinstance(row, list) and len(row) == 3, "Malformed projected sample")
            value = 0
            for field, group in zip(row, self.refs, strict=True):
                integer(field, "projected word", 0, (1 << len(group)) - 1)
                value = (value << len(group)) | field
            integer(word, "concrete input vector", 0, (1 << self.size) - 1)
            require(previous is None or previous < row, "Rows must be strictly increasing")
            previous = row
            n, allowed, outputs = self.network(word)
            self.problems.append(
                n.problem(f"Realize channel row {j}", n.nand(allowed, n.matches(outputs, value)))
            )
            covered.append(full.matches(ports, value))
        # A conflicting pair is decisive by itself. Coverage is essential
        # for every feasible proposal, even when the table has only two rows.
        pair = len(self.rows) == 2 and self.rows[0][:2] == self.rows[1][:2]
        if hidden or (hidden is None and pair):
            require(pair, "Hidden channel evidence must consist of a single opposed pair")
            return
        missed = full.all(full.inv(c) for c in covered)
        self.problems.append(full.problem("No legal row omitted", full.land(legal, missed)))

    def evidence(self):
        return {
            "domain": self.domain,
            "inputs": list(self.inputs.values()),
            "witnesses": self.words,
            "rows": self.rows,
        }

    def channel_claims(self, record):
        """A receiver has access to the code and side inputs only.

        Optimum with an empty priced menu supplies the exactness theorem
        on every legal source input. Width has separate lower bounds.
        """
        n, legal, ports = self.network()
        nx, ny, ne = map(len, self.refs)
        x, y, events = ports[:nx], ports[nx : nx + ny], ports[nx + ny :]
        if record["hidden"] is not None:
            i, j = record["hidden"]
            left, right = self.rows[i][2], self.rows[j][2]
            event = ne - (left ^ right).bit_length()

            def trial(k):
                return [0, 1, *((self.words[k] >> bit) & 1 for bit in range(self.size))]

            pair = (trial(i), trial(j)) if left > right else (trial(j), trial(i))
            return [ModelClaim(n.inputs, n.gates, legal, events[event], x + y, [], [pair], None)]
        blocks = record.get("lut4")
        if blocks:
            code = channel_lut.lower(n, x, blocks["sender"])
        else:
            encoder = record["encoder"]
            if "support" in record:
                x = [x[i] for i in record["support"]["pins"]]
                encoder = projected_encoder(record)
            code = lookup(n, x, encoder, record["width"])
        observed = code + y
        receive = Network({f"rx:{k}": 2 for k in range(len(observed))})
        pins = list(range(2, 2 + len(observed)))
        if blocks:
            roots = channel_lut.lower(receive, pins, blocks["receiver"])
        else:
            dec = [((c << ny) | side, e) for c, side, e in record["decoder"]]
            roots = lookup(receive, pins, dec, ne)
        claims = []
        for event, root in zip(events, roots, strict=True):
            model = ModelClaim(n.inputs, n.gates, legal, event, observed, [], [], Payment([], 0, []))
            network = proposal.combined(model, [], receive.gates, root)
            order = proposal.priority(network)
            claims.append(Optimum(model, [], receive.gates, root, order))
        return claims
