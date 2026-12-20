"""Generate constructive AnTT terms for a small projected transition table.

Only decimal indices, fixed identifiers and punctuation enter the source.
A drive selects a local outgoing edge. Absent edges are disabled, so
quantification ranges over exactly the listed observations and successors.
"""

from __future__ import annotations

from collections import deque


def expect(ok, error="Malformed projected observation model"):
    if not ok:
        raise ValueError(error)


def index(x, size):
    expect(type(x) is int and 0 <= x < size)
    return x


def boolean(value):
    return "true" if index(value, 2) else "false"


def listed(k):
    return "inr (" * k + "inl refl" + ")" * k


def sequence(xs):
    return "[" + ", ".join(xs) + "]"


def each(proofs, last="tt"):
    result = last
    for item in reversed(proofs):
        result = f"({item}, {result})"
    return result


def data(name, prefix, values):
    return [f"pub data {name} : Type 0 where", *(f"    {prefix}{k} : {name}" for k in values)]


class Quotation:
    def __init__(self, model):
        expect(model["format"] == "wirewitness.track/1")
        self.source = []
        self.add = self.source.append
        self.claims = []
        plant, plan, menu = model["plant"], model["plan"], model["menu"]
        entries = plant["domain"]["rows"]
        self.initial = [k for k, row in enumerate(entries) if row["parent"] is None]
        expect(self.initial and len(entries) <= 24, "Use a table with at most 24 control states")
        self.states = range(len(entries))
        self.edges = plant["moves"]
        expect(1 <= len(self.edges) <= 512, "Use at most 512 projected moves")
        self.out = [[] for _ in entries]
        self.drives = {}
        width = len(menu["signals"])
        expect(width <= 32, "Use at most 32 signals in the full menu")
        for edge, (s, word, event, target, _) in enumerate(self.edges):
            row = self.out[index(s, len(entries))]
            self.drives[edge] = len(row)
            row.append(edge)
            index(word, 1 << width)
            index(target, len(entries))
            index(event, 2)
        self.controls = range(max(len(self.initial), max(map(len, self.out))))
        expect(len(self.controls) <= 32, "At most 32 outgoing moves per state for direct AnTT")
        free = index(menu["free"], 1 << width)
        mask = free
        indexes = plan["selected"] if plan["selected"] is not None else range(len(menu["groups"]))
        for j in indexes:
            mask |= index(menu["groups"][index(j, len(menu["groups"]))], 1 << width)
        self.alphabet = 1 << mask.bit_count()
        self.signals = []
        self.free = []
        for flag, words in [(mask, self.signals), (free, self.free)]:
            pins = [k for k in range(width) if flag & (1 << k)]
            for _, word, *_ in self.edges:
                words.append(sum(((word >> k) & 1) << i for i, k in enumerate(pins)))
        self.letters = sorted({0, *self.signals, *self.free})
        expect(len(self.letters) <= 64, "Use at most 64 observation classes")
        self.prefix = {k: [] for k in self.initial}
        queue = deque(self.initial)
        while queue:
            q = queue.popleft()
            for e in self.out[q]:
                target = self.edges[e][3]
                if target not in self.prefix:
                    self.prefix[target] = [*self.prefix[q], e]
                    queue.append(target)
        expect(len(self.prefix) == len(entries), "Isolated state")
        # Two unrelated edges can share the same local drive number.
        # Check global continuity before erasing their source indices.
        for pair in plan["pairs"]:
            expect(len(pair["bad"]) == len(pair["clear"]), "Unequal prefix lengths")
            for side in ("bad", "clear"):
                self.connect(pair[side], self.initial)
        self.system()
        if plan["selected"] is None:
            self.collision("visible", "full-history-impossible", plan["pairs"][-1])
        else:
            self.program(model["machine"])
            if plan["pairs"]:
                self.collision("unpaid", "free-history-impossible", plan["pairs"][0])
            proof = model["lookback"]
            if proof["history"] is None:
                self.pump(proof)
            else:
                self.finite(proof)
            self.distinct(proof)

    def system(self):
        for d in [
            data("Control", "s", self.states),
            data("Drive", "u", self.controls),
            data("Reading", "r", self.letters),
        ]:
            self.source.extend(["", *d])
        self.add("\nabbrev pub boot : Control → Drive → Control")
        for j in self.controls:
            self.add(f"boot q u{j} = s{self.initial[j % len(self.initial)]}")
        for name, ty in [
            ("tick", "Control"),
            ("admit", "Bool"),
            ("flag", "Bool"),
            ("visible", "Reading"),
            ("unpaid", "Reading"),
        ]:
            self.add(f"\nabbrev pub {name} : Control → Drive → {ty}")
            for i in self.states:
                for j in self.controls:
                    result = {
                        "tick": "s0",
                        "admit": "false",
                        "flag": "false",
                        "visible": "r0",
                        "unpaid": "r0",
                    }
                    if j < len(self.out[i]):
                        e = self.out[i][j]
                        _, _, y, z, _ = self.edges[e]
                        result = {
                            "tick": f"s{z}",
                            "admit": "true",
                            "flag": boolean(y),
                            "visible": f"r{self.signals[e]}",
                            "unpaid": f"r{self.free[e]}",
                        }
                    self.add(f"{name} s{i} u{j} = {result[name]}")

    def program(self, machine):
        support, table = machine["support"], machine["table"]
        expect(1 <= len(table) == len(support) <= 24, "Use at most 24 memory states")
        self.source.extend(["", *data("Code", "m", range(len(table)))])
        for name, ty in [("report", "Bool"), ("advance-code", "Code")]:
            self.add(f"\nabbrev pub {name} : Code → Reading → {ty}")
            for m, row in enumerate(table):
                rules = {index(x, self.alphabet): (y, z) for x, y, z in row}
                expect(len(row) == len(rules) and set(rules) <= set(self.letters))
                for word in self.letters:
                    y, z = rules.get(word, (0, 0))
                    rhs = boolean(y) if name == "report" else f"m{index(z, len(table))}"
                    self.add(f"{name} m{m} r{word} = {rhs}")
        self.add("""
abbrev pub machine : Mealy Code Reading
machine = record { initial = m0; output = report; update = advance-code }
""")
        pairs = [(index(i, len(self.states)), m) for m, states in enumerate(support) for i in states]
        expect(1 <= len(pairs) <= 64, "Use a simulation relation with at most 64 pairs")
        self.add("abbrev pub rows : List (Control × Code)")
        self.add("rows = " + sequence(f"(s{i}, m{m})" for i, m in pairs))
        self.add("\nabbrev related : Control × Code → Type 0")
        self.add("related pair = Listed pair rows")
        self.add("\ninitial-row : (q : Control) (a : Drive) → related (boot q a, m0)")
        for j in self.controls:
            row = pairs.index((self.initial[j % len(self.initial)], 0))
            self.add(f"initial-row q u{j} = {listed(row)}")
        for number, (i, m) in enumerate(pairs):
            self.add(
                f"\nmove{number} : CorrectMove boot tick admit visible flag machine related (s{i}, m{m})"
            )
            rules = {x: z for x, _, z in table[m]}
            for j in self.controls:
                if j >= len(self.out[i]):
                    result = "absurd (true≢false (sym ok))"
                else:
                    e = self.out[i][j]
                    row = pairs.index((self.edges[e][3], rules[self.signals[e]]))
                    result = f"(refl, {listed(row)})"
                self.add(f"move{number} u{j} ok = {result}")
        answers = each([f"move{k}" for k in range(len(pairs))])
        self.add("\npub exact-monitor : StreamExact boot tick admit visible flag (decide machine)")
        self.add("exact-monitor = stream-sound boot tick admit visible flag machine related")
        self.add(
            f"    (simulation-table boot tick admit visible flag machine rows initial-row {answers})"
        )
        self.claims.append("exact-monitor")

    def connect(self, edges, starts):
        expect(isinstance(edges, list) and bool(edges), "Missing clock sequence")
        state = self.edges[index(edges[0], len(self.edges))][0]
        expect(state in starts, "Unexpected start of clock sequence")
        for e in edges:
            row = self.edges[index(e, len(self.edges))]
            expect(row[0] == state, "Disconnected transition sequence")
            state = row[3]
        return state

    def head(self, q):
        return self.initial.index(q)

    def path(self, end, edges):
        """An enabled prefix and its evidence, newest clock syntactically outermost."""
        expect(len(edges) <= 96, "Prefix too long for direct reduction")
        start = self.edges[edges[0]][0] if edges else end
        prefix = f"(reset-edge s0 u{self.head(start)})"
        proof = "tt"
        for e in edges:
            prefix = f"(clock-edge {prefix} u{self.drives[e]})"
            proof = f"({proof}, refl)"
        return prefix, proof

    def reach(self, i):
        prefix, enabled = self.path(i, self.prefix[i])
        return f"({prefix}, {enabled}, refl)"

    def sample(self, edges):
        expect(0 < len(edges) <= 96)
        for e in edges:
            index(e, len(self.edges))
        end = self.edges[edges[-1]][0]
        prefix, enabled = self.path(end, edges[:-1])
        return f"({prefix}, {enabled}, u{self.drives[edges[-1]]}, refl)"

    def collision(self, view, name, pair):
        model = f"boot tick admit {view} flag"
        self.add(f"\npub {name} : (f : List Reading → Bool) → StreamExact {model} f → ⊥")
        self.add(f"{name} = history-conflict {model}")
        self.add("    " + self.sample(pair["bad"]))
        self.add("    " + self.sample(pair["clear"]) + " refl refl refl")
        self.claims.append(name)

    def pump(self, proof):
        cycle, final = proof["repeat"], proof["exit"]
        expect(1 <= len(cycle) <= 64 and 1 <= len(final) <= 64)
        for x, y in cycle + final:
            index(x, len(self.edges))
            index(y, len(self.edges))
        if not self.edges[final[-1][0]][2]:
            cycle, final = ([(y, x) for x, y in rows] for rows in (cycle, final))

        def drive(pair):
            x, y = pair
            return f"(u{self.drives[x]}, u{self.drives[y]})"

        def walk(steps):
            return each(["(refl, refl, refl)"] * len(steps), "(refl, refl)")

        a, b = (self.edges[k][0] for k in cycle[0])
        for side, start in enumerate((a, b)):
            end = self.connect([e[side] for e in cycle], (start,))
            expect(start == end, "Unclosed cycle")
            self.connect([e[side] for e in final], (start,))
        x, y = final[-1]
        self.add("\npub no-finite-window : (k : ℕ) (f : List Reading → Bool) →")
        self.add("    Lookback boot tick admit visible flag k f → ⊥")
        self.add("no-finite-window = no-lookback boot tick admit visible flag")
        self.add(f"    s{a} s{b} {self.reach(a)} {self.reach(b)}")
        self.add(
            f"    {drive(cycle[0])} {sequence(map(drive, cycle[1:]))} {sequence(map(drive, final[:-1]))}"
        )
        self.add(f"    s{self.edges[x][0]} s{self.edges[y][0]} u{self.drives[x]} u{self.drives[y]}")
        self.add(f"    {walk(cycle)} {walk(final[:-1])} (refl, refl, refl) refl refl")
        self.claims.append("no-finite-window")

    def finite(self, proof):
        """Check the bound at every legal matched move and rule out all shorter windows."""
        rows = len(self.states) * len(self.controls)
        expect(rows <= 32, "Direct finite quotation supports at most 32 state/drive combinations")
        k = index(proof["history"], min(64, len(self.states) ** 2) + 1)
        exit_path = proof["exit"]
        expect(proof["repeat"] == [] and isinstance(exit_path, list) and len(exit_path) == k)
        levels = {}
        for i, j, _, _, level in proof["distinguishable"]:
            key = index(i, len(self.states)), index(j, len(self.states))
            expect(i != j and key not in levels and index(level, k + 1) > 0)
            levels[key] = level

        def nat(n):
            return "(suc " * n + "zero" + ")" * n

        def bound(n):
            return "Nat.suc-le-suc (" * n + "Nat.zero-le" + ")" * n

        def step(i, j, u, v):
            if u >= len(self.out[i]):
                return "absurd (true≢false (sym e.0))"
            if v >= len(self.out[j]):
                return "absurd (true≢false (sym e.1))"
            x, y = self.out[i][u], self.out[j][v]
            if self.signals[x] != self.signals[y]:
                return f"absurd (true≢false (ap (same-letter r{self.signals[x]}) e.2))"
            target = self.edges[x][3], self.edges[y][3]
            d = levels.get((i, j), 0)
            equal = f"λ z. absurd (Nat.suc-ne-zero {nat(d - 1)} z)" if d else "λ _. refl"
            return f"({bound(levels.get(target, 0))}, {equal})"

        system = "boot tick admit visible flag"
        self.add("\nabbrev pub depth : ℕ")
        self.add(f"depth = {nat(k)}")
        self.add("\nabbrev same-letter : Reading → Reading → Bool")
        self.add("same-letter x y = ite (Reading.discrete_by_fields x y) true false")
        self.add("\nabbrev pub level : Control → Control → ℕ")
        for i in self.states:
            for j in self.states:
                self.add(f"level s{i} s{j} = {nat(levels.get((i, j), 0))}")
        for i in self.states:
            for j in self.states:
                name = f"matched-{i}-{j}"
                self.add(f"\n{name} : RankMoves {system} level s{i} s{j}")
                for u in self.controls:
                    for v in self.controls:
                        self.add(f"{name} u{u} u{v} e = {step(i, j, u, v)}")
        self.add(f"\nlevels : Ranked {system} depth level")
        for i in self.states:
            for j in self.states:
                head = f"levels s{i} s{j} p q ="
                self.add(f"{head} ({bound(levels.get((i, j), 0))}, matched-{i}-{j})")
        self.add(f"\npub window-determined : WindowUniform {system} depth")
        self.add(f"window-determined = rank-uniform {system} depth level levels")
        self.claims.append("window-determined")

        self.add("\nabbrev controls : List Control")
        self.add("controls = [ " + ", ".join(f"s{i}" for i in self.states) + " ]")
        self.add("\nabbrev drives : List Drive")
        self.add("drives = [ " + ", ".join(f"u{u}" for u in self.controls) + " ]")
        self.add("\nabbrev all-drives : (u : Drive) → Listed u drives")
        for u in self.controls:
            self.add(f"all-drives u{u} = {listed(u)}")
        self.add("\nabbrev all-controls : (s : Control) →")
        self.add("    (Listed s controls → Reachable boot tick admit s) ×")
        self.add("    (Reachable boot tick admit s → Listed s controls)")
        for i in self.states:
            self.add(f"all-controls s{i} = ((λ _. {self.reach(i)}), λ _. {listed(i)})")
        args = f"{system} controls drives all-controls all-drives Reading.discrete_by_fields"
        self.add("\nabbrev pub alarm : List Reading → Bool")
        self.add(f"alarm = window-alarm {args}")
        self.add(f"\npub finite-window : Lookback {system} depth alarm")
        self.add(f"finite-window = finite-lookback {args} depth window-determined")
        self.claims.append("finite-window")

        if not k:
            return
        expect(all(isinstance(e, list) and len(e) == 2 for e in exit_path))
        for side in (0, 1):
            self.connect([e[side] for e in exit_path], self.states)
        if not self.edges[exit_path[-1][0]][2]:
            exit_path = [(y, x) for x, y in exit_path]
        a, b = (self.edges[e][0] for e in exit_path[0])
        x, y = exit_path[-1]
        steps = sequence(f"(u{self.drives[i]}, u{self.drives[j]})" for i, j in exit_path[:-1])
        walk = each(["(refl, refl, refl)"] * (k - 1), "(refl, refl)")
        self.add("\npub no-shorter-window : (n : ℕ) → n < depth → (f : List Reading → Bool) →")
        self.add(f"    Lookback {system} n f → ⊥")
        self.add(f"no-shorter-window = short-window-impossible {system}")
        self.add(f"    s{a} s{b} {self.reach(a)} {self.reach(b)} {steps}")
        self.add(f"    s{self.edges[x][0]} s{self.edges[y][0]} u{self.drives[x]} u{self.drives[y]}")
        self.add(f"    {walk} (refl, refl, refl) refl refl")
        self.claims.append("no-shorter-window")

    def distinct(self, proof):
        """An injection from the displayed clique into any exact observer's memory."""
        clique = proof["clique"]
        expect(
            1 <= len(clique) <= 12 and len(set(clique)) == len(clique),
            "Direct quotation supports a clique of at most 12 states",
        )
        for k in clique:
            index(k, len(self.states))
        reasons = {(i, j): (x, y) for i, j, x, y, _ in proof["distinguishable"]}
        self.source.extend(["", *data("Distinction", "p", clique)])
        self.add("\nabbrev pub embed : {M : Type 0} → Mealy M Reading → Distinction → M")
        for i in clique:
            prefix, _ = self.path(i, self.prefix[i])
            self.add(f"embed d p{i} = memory d (history boot tick admit visible flag {prefix})")
        self.add("""
pub memory-bound : {M : Type 0} (d : Mealy M Reading) →
    StreamExact boot tick admit visible flag (decide d) →
    (a b : Distinction) → embed d a ≡ embed d b → a ≡ b""")
        for i in clique:
            for j in clique:
                head = f"memory-bound d exact p{i} p{j} eq ="
                if i == j:
                    self.add(head + " refl")
                    continue
                p, q = list(self.prefix[i]), list(self.prefix[j])
                a, b = i, j
                term = "m"
                for _ in range(64):
                    x, y = reasons[a, b]
                    left, right = (
                        self.edges[index(x, len(self.edges))],
                        self.edges[index(y, len(self.edges))],
                    )
                    expect(left[0] == a and right[0] == b and self.signals[x] == self.signals[y])
                    p.append(x)
                    q.append(y)
                    if left[2] != right[2]:
                        break
                    term = f"(d.update {term} r{self.signals[x]})"
                    a, b = left[3], right[3]
                else:
                    raise ValueError("Missing finite separating continuation")
                path = "eq"
                if not left[2]:
                    path = "(sym eq)"
                    p, q = q, p
                self.add(head)
                self.add(f"    absurd (true≢false (sym (exact {self.sample(p)}) ∙")
                self.add(f"        ap (λ m. d.output {term} r{self.signals[x]}) {path} ∙")
                self.add(f"        exact {self.sample(q)}))")
        self.claims.append("memory-bound")
