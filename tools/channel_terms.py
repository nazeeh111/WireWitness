"""Quote one simultaneous sample and a proof of its minimum message width.

Only fixed syntax and bounded natural labels enter AnTT. Each distinct
observed word has its own constructor, including multibit event words.
The complete set of legal samples is the finite type Row.
"""

from __future__ import annotations

from itertools import pairwise


def expect(condition, reason="Malformed channel certificate"):
    if not condition:
        raise ValueError(reason)


def word(value):
    expect(type(value) is int and 0 <= value < 1 << 64, "Expected a 64-bit unsigned word")
    return value


def table(value, columns):
    expect(isinstance(value, list))
    for row in value:
        expect(isinstance(row, list) and len(row) == columns)
        for item in row:
            word(item)
    return value


def nat(n):
    return "(suc " * n + "zero" + ")" * n


def bound(n):
    """Prove n ≤ m where m is determined by the expected type."""
    return "suc-le-suc (" * n + "zero-le" + ")" * n


def slot(n, tail="(inl _)"):
    """Index n in a disjoint union of singletons, or its remaining tail."""
    return "(inr " * n + tail + ")" * n


class Quotation:
    def __init__(self, model):
        expect(isinstance(model, dict) and model["format"] == "wirewitness.channel/1")
        self.source = []
        self.add = self.source.append
        self.claims = []
        self.rows = rows = table(model["rows"], 3)
        expect(1 <= len(rows) <= 512, "Direct quotation needs 1 to 512 legal rows")
        expect(all(a < b for a, b in pairwise(rows)), "Expected sorted unique rows")
        self.xs, self.ys, self.es = [sorted(set(col)) for col in zip(*rows)]
        expect(max(len(self.xs), len(self.ys), len(self.es)) <= 64, "At most 64 words per column")
        self.samples()

        width, clique, hidden = model["width"], model["clique"], model["hidden"]
        enc, dec = table(model["encoder"], 2), table(model["decoder"], 3)
        if hidden is not None:
            expect(width is None and not enc and not dec and clique == [])
            expect(isinstance(hidden, list) and len(hidden) == 2)
            a, b = map(word, hidden)
            expect(max(a, b) < len(rows), "Hidden row out of range")
            expect(rows[a][:2] == rows[b][:2] and rows[a][2] != rows[b][2], "No hidden conflict")
            self.impossible(a, b)
            return

        expect(word(width) <= 4, "Direct quotation supports at most four message bits")
        expect(sorted(x for x, _ in enc) == self.xs, "Expected one code per sender word")
        expect(all(code < 1 << width for _, code in enc), "Code outside the claimed width")
        encode = dict(enc)
        keys = {(encode[x], y) for x, y, _ in rows}
        expect(sorted((c, y) for c, y, _ in dec) == sorted(keys), "Missing or extra decoder cells")
        decode = {(c, y): e for c, y, e in dec}
        expect(all(decode[encode[x], y] == e for x, y, e in rows), "Incorrect channel output")
        expect(isinstance(clique, list) and len(clique) <= 1 << width)
        expect(all(word(x) in encode for x in clique) and len(set(clique)) == len(clique))
        if width:
            expect(len(clique) > 1 << (width - 1), "Clique too small to prove minimum width")
        self.program(width, encode, decode)
        if clique:
            self.lower(width, clique)

    def data(self, name, prefix, labels):
        self.add(f"\npub data {name} : Type 0 where")
        for k in labels:
            self.add(f"    {prefix}{k} : {name}")

    def samples(self):
        self.data("Sender", "x", self.xs)
        self.data("Receiver", "y", self.ys)
        self.data("Event", "e", self.es)
        self.data("Row", "r", range(len(self.rows)))
        self.add("\nabbrev pub sample : Row → Sender × Receiver × Event")
        for i, (x, y, e) in enumerate(self.rows):
            self.add(f"sample r{i} = (x{x}, y{y}, e{e})")
        self.add("""
abbrev pub sender : Row → Sender
sender r = (sample r).0

abbrev pub receiver : Row → Receiver
receiver r = (sample r).1

abbrev pub answer : Row → Event
answer r = (sample r).2
""")

    def edge(self, i, j):
        a, b = self.rows[i][2], self.rows[j][2]
        return (
            f"(r{i}, r{j}, refl, refl, refl, different Event.discrete_by_fields e{a} e{b} refl refl)"
        )

    def impossible(self, i, j):
        self.add("\npub no-channel : {M : Type 0} (f : Sender → M) (g : M → Receiver → Event) →")
        self.add("    Exact sender receiver answer f g → ⊥")
        self.add(f"no-channel = hidden sender receiver answer x{self.rows[i][0]} {self.edge(i, j)}")
        self.claims.append("no-channel")

    def program(self, width, encode, decode):
        self.add("abbrev pub width : ℕ")
        self.add(f"width = {nat(width)}")
        self.add("\nabbrev pub encode : Sender → Slots (capacity width)")
        for x in self.xs:
            self.add(f"encode x{x} = {slot(encode[x], '(inl tt)')}")
        self.add("\nabbrev pub decode : Slots (capacity width) → Receiver → Event")
        for c in range(1 << width):
            for y in self.ys:
                # Unobserved pairs are outside the theorem's domain.
                self.add(f"decode {slot(c)} y{y} = e{decode.get((c, y), self.es[0])}")
        self.add(f"decode {slot(1 << width, 'z')} y = absurd z")
        self.add("\npub exact-channel : Exact sender receiver answer encode decode")
        for i in range(len(self.rows)):
            self.add(f"exact-channel r{i} = refl")
        self.claims.append("exact-channel")

    def lower(self, width, clique):
        count = len(clique)
        by_x = {x: {} for x in clique}
        for i, (x, y, e) in enumerate(self.rows):
            if x in by_x:
                by_x[x][y] = (e, i)
        self.add("\nabbrev pub size : ℕ")
        self.add(f"size = {nat(count)}")
        self.add("\nabbrev pub vertex : Slots size → Sender")
        for i, x in enumerate(clique):
            self.add(f"vertex {slot(i)} = x{x}")
        self.add(f"vertex {slot(count, 'z')} = absurd z")
        self.add("\npairs : Clique sender receiver answer vertex")
        for i, a in enumerate(clique):
            for j, b in enumerate(clique):
                head = f"pairs {slot(i)} {slot(j)} ="
                if a == b:
                    self.add(head + " inl refl")
                    continue
                for y, (e, r) in by_x[a].items():
                    if y in by_x[b] and by_x[b][y][0] != e:
                        self.add(f"{head} inr {self.edge(r, by_x[b][y][1])}")
                        break
                else:
                    raise ValueError("Missing common receiver input with unequal events")
            self.add(f"pairs {slot(i)} {slot(count, 'z')} = absurd z")
        self.add(f"pairs {slot(count, 'z')} j = absurd z")
        self.add("""
pub message-bound : {M : Type 0} (f : Sender → M) (g : M → Receiver → Event) →
    Exact sender receiver answer f g → Injective (λ i. f (vertex i))
message-bound = clique-bound sender receiver answer vertex pairs
""")
        self.claims.append("message-bound")
        if width:
            self.add("pub no-narrower : (i : ℕ) → i < width →")
            self.add(
                "    (f : Sender → Slots (capacity i)) (g : Slots (capacity i) → Receiver → Event) →"
            )
            self.add("    Exact sender receiver answer f g → ⊥")
            self.add(f"no-narrower i h f g ok = no-smaller size {nat(width - 1)}")
            self.add(f"    ({bound((1 << (width - 1)) + 1)}) i h")
            self.add("    (λ j. f (vertex j)) (message-bound f g ok)")
            self.claims.append("no-narrower")
        for name, ty, n in [("unit", "Unit {0}", 1), ("bit", "Bool", 2)]:
            if count <= n:
                continue
            self.add(f"\npub no-{name} : (f : Sender → {ty}) (g : {ty} → Receiver → Event) →")
            self.add("    Exact sender receiver answer f g → ⊥")
            self.add(f"no-{name} f g ok = {name}-bound size ({bound(n + 1)})")
            self.add("    (λ j. f (vertex j)) (message-bound f g ok)")
            self.claims.append(f"no-{name}")
