"""Quote a projected finite scan and its reported answers into AnTT terms."""

from __future__ import annotations

from pathlib import Path

MAX_STATES = 16
MAX_EDGES = 64
MAX_BITS = 128
MAX_SAMPLES = 32
MAX_VOLUME = 150_000

THEORY = Path(__file__).resolve().parents[1] / "theory/hindsight"


def expect(ok, why):
    if not ok:
        raise ValueError(why)


def bounded(value, limit):
    return type(value) is int and 0 <= value < limit


def bit(value):
    expect(bounded(value, 2), "Invalid bit")
    return "true" if value else "false"


def number(n):
    expect(bounded(n, MAX_BITS * MAX_SAMPLES + 1), "Index out of bounds")
    # Keep the parse tree shallow for the count of decisive readings.
    if n > MAX_BITS:
        return f"(offset {number(n // 2)} {number(n - n // 2)})"
    return "(suc " * n + "zero" + ")" * n


def seq(atoms):
    return "(" + "".join(f"{atom} ∷ " for atom in atoms) + "[])"


def word(w, width):
    expect(bounded(w, 1 << width), "Invalid tap word")
    return seq(bit((w >> j) & 1) for j in range(width))


def vector(items):
    return "values " + " ".join(items)


def control(size):
    """One constructor per state, including non-powers of two. The checker
    verifies an index round trip and an exhaustive extensionality proof."""
    expect(bounded(size, MAX_STATES + 1) and size > 0, "Unsupported number of states")
    states = [f"q{i}" for i in range(size)]
    args = " ".join(f"x{i}" for i in range(size))
    names = " ".join(states)
    cases = "\n".join(f"values {args} {q} = x{i}" for i, q in enumerate(states))
    trips = "\n".join(f"round-trip {q} = refl" for q in states)
    points = " × ".join(f"(u {q} ≡ v {q})" for q in states)
    proofs = "\n".join(f"    point h {q} = h.{i}" for i, q in enumerate(states))
    return f"""pub data Control : Type 0 where
    {names} : Control

abbrev values : {{A : Type 0}} → {"A → " * size}Control → A
{cases}

abbrev index-of : Control → ℕ
index-of = {vector(map(number, range(size)))}

abbrev state-at : ℕ → Control
state-at zero = q0
state-at (suc n) = {vector(states[1:] + states[-1:])} (state-at n)

round-trip : (s : Control) → state-at (index-of s) ≡ s
{trips}

mod _ {{A : Type 0}} (u v : Control → A) where
    abbrev Points : Type 0
    Points = {points} × Unit {{0}}

    point : Points → (q : Control) → u q ≡ v q
{proofs}

    by-points : Points → u ≡ v
    by-points h = λ i q. point h q i"""


def vectors(size, moves, initial, samples):
    """Propose finite vectors for local equations checked at each state."""
    matches = [[(s, b, d) for s, w, b, d, _ in moves if w & mask == value] for mask, value in samples]
    n = len(samples)
    front = [[initial >> s & 1 for s in range(size)]]
    for rows in matches:
        image = [0] * size
        for s, _, d in rows:
            image[d] |= front[-1][s]
        front.append(image)
    ranks = [[0] * size for _ in range(n + 1)]
    ends = [[0, 0] for _ in range(n)]
    for i in reversed(range(n)):
        for s, b, d in matches[i]:
            h = 1 + ranks[i + 1][d]
            ranks[i][s] = max(ranks[i][s], h)
            if front[i][s]:
                ends[i][b] = max(ends[i][b], h)
    return front, ranks, ends


def verdict(label, delay):
    if label in ("clear", "failure"):
        return f"(certain {bit(int(label == 'failure'))} {number(delay)})"
    return {"ambiguous": "ambiguous", "inconsistent": "contradiction"}[label]


def terms(size, width, moves, initial, samples, answers, conflict, focus, detail):
    parts = [
        control(size),
        *((THEORY / name).read_text() for name in ("State.antt", "Steps.antt", "Claims.antt")),
    ]

    def define(key, typ, body, public=False):
        parts.append(f"abbrev {'pub ' if public else ''}{key} : {typ}\n{key} = {body}")

    for i, (s, w, b, d, _) in enumerate(moves):
        define(f"edge-{i}", "Row Control Bus", f"(q{s}, {word(w, width)}, {bit(b)}, q{d})")
    define("edges", "Seq (Row Control Bus)", seq(f"edge-{i}" for i in range(len(moves))), True)
    n = len(samples)
    front, ranks, guesses = vectors(size, moves, initial, samples)
    define("entry", "Mask Control", vector(map(bit, front[0])), True)
    for i in range(n + 1):
        define(f"m{i}", "Mask Control", "entry" if i == 0 else vector(map(bit, front[i])))
        define(f"k{i}", "Control → ℕ", "empty-rank" if i == n else vector(map(number, ranks[i])))
    for i, ((mask, value), row) in enumerate(zip(samples, answers, strict=True)):
        define(f"w{i}", "Sample", f"({word(mask, width)}, {word(value, width)})")
        now = verdict(row["online"], 0)
        last = verdict(row["verdict"], row["delay"])
        a, b = guesses[i] if conflict is not None else (row["clear_end"] - i, row["failure_end"] - i)
        define(f"a{i}", "Answer", f"({now}, {last}, {number(a)}, {number(b)})")
    for i in reversed(range(n + 1)):
        define(f"xs{i}", "Seq Sample", "[]" if i == n else f"w{i} ∷ xs{i + 1}")
        define(f"ys{i}", "Seq Answer", "[]" if i == n else f"a{i} ∷ ys{i + 1}")
    define("samples", "Seq Sample", "xs0", True)
    define("answers", "Seq Answer", "ys0", True)

    def stamp(i):
        return "blank" if i is None else f"at-clock {number(i)}"

    dates = [
        f"({number(r['sample'])}, {stamp(r['decided_at'])}, {stamp(r['clear_end'])}, {stamp(r['failure_end'])})"
        for r in answers
    ]
    define("dates", "Seq Dates", seq(dates), True)
    proof = "(" + ("refl, " * size) + "tt)"
    for i in reversed(range(n + 1)):
        typ = f"frame-{i} : Checked edges entry m{i} xs{i} k{i} ys{i}"
        if i == n:
            body = f"finish edges entry m{n}"
        else:
            body = f"""link edges entry m{i} m{i + 1} w{i} xs{i + 1} k{i} k{i + 1} a{i} ys{i + 1}
    {proof} {proof} refl refl refl refl frame-{i + 1}"""
        parts.append(f"{typ}\nframe-{i} = {body}")
    length = number(n if conflict is None else conflict)
    left = seq(f"w{i}" for i in reversed(range(focus)))
    target = answers[focus]
    chosen = verdict(target["verdict"], target["delay"])
    parts.append(f"""pub checked-timeline :
    Timeline edges entry samples answers × (absolute zero answers ≡ dates)
checked-timeline = (certify edges entry samples k0 answers frame-0, refl)

pub checked-prefix : Boundary edges entry w0 xs1 {length}
checked-prefix = boundary edges entry w0 xs1 a0 ys1 {length} checked-timeline.0 refl

pub checked-focus : Valid
    (possible edges masked entry {left} w{focus} xs{focus + 1})
    (size xs{focus + 1}) {chosen}
checked-focus = checked-timeline.0.0{".1" * focus}.0""")
    claims = ["checked-timeline", "checked-prefix", "checked-focus"]
    if detail:
        parts.append(opposition(focus, f"xs{focus + 1}", detail, target))
        claims.append("checked-opposition")
        parts.append(advice(size, width, moves, initial, samples, focus, detail))
        claims.extend(["checked-advice", "checked-display"])
    return "\n\n".join(parts) + "\n", claims


def opposition(focus, after, detail, row):
    before = seq(f"w{i}" for i in reversed(range(focus)))
    k = detail["end"] - focus - 1

    def cite(ids):
        def item(i):
            return f"edge-{i}, (member-at edges {number(i)} edge-{i} refl, refl), refl"

        l = list(reversed(ids[:focus]))
        r = ids[focus + 1 :]
        a = ids[focus]

        def segment(arcs, base):
            proof, bind = base, "tt"
            for i in reversed(arcs):
                proof = f"({item(i)}, {proof})"
                bind = f"(refl, {bind})"
            return proof, bind

        past, first = segment(l, "refl")
        future, last = segment(r, "tt")
        claim = f"({seq(map(number, l))}, {number(a)}, {seq(map(number, r))})"
        proof = f"(({item(a)}, {past}, {future}),\n       {first}, refl, {last})"
        return claim, proof

    left, z = cite(detail["clear"])
    right, o = cite(detail["failure"])
    bound = "(suc-le-suc " * k + "zero-le" + ")" * k
    if row["verdict"] == "ambiguous":
        latest = "λ d later fits both. absurd (not-le_of_lt later fits)"
    else:
        winner = bit(int(row["verdict"] == "failure"))
        latest = f"""λ d later fits. clash (possible edges masked entry {before} w{focus} {after})
        d {winner} (checked-focus.2 d later fits)"""
    return f"""pub checked-opposition : Opposition edges entry
    {before} w{focus} {after} {number(k)}
    {left}
    {right}
checked-opposition =
    ({bound},
     {z},
     {o},
     {latest})"""


def conditioned(size, moves, initial, samples, target, event):
    """One forward/backward pass conditioning the chosen event."""
    rows = [
        [(s, w, d) for s, w, b, d, _ in moves if w & mask == v and (i != target or b == event)]
        for i, (mask, v) in enumerate(samples)
    ]
    n = len(rows)
    front = [initial]
    for layer in rows:
        states = 0
        for s, _, d in layer:
            if (front[-1] >> s) & 1:
                states |= 1 << d
        front.append(states)
    back = [0] * n + [(1 << size) - 1]
    symbols = [set() for _ in rows]
    for i in reversed(range(n)):
        for s, w, d in rows[i]:
            if back[i + 1] >> d & 1:
                back[i] |= 1 << s
                if front[i] >> s & 1:
                    symbols[i].add(w)
    return front, back, symbols


def advice(size, width, moves, initial, samples, target, detail):
    end = detail["end"]
    trace = samples[:end]
    forward, back, words = zip(
        *(conditioned(size, moves, initial, trace, target, b) for b in [0, 1]), strict=True
    )
    options = [[None] * width for _ in trace]
    # For traces with more than the displayed 32 suggestions, propose a
    # full matrix and bind the exposed prefix to the reported suggestions.
    if detail["single_reads"] > 32:
        for i, (mask, _) in enumerate(trace):
            for j in range(width):
                if mask >> j & 1:
                    continue
                lo, hi = ({w >> j & 1 for w in words[b][i]} for b in (0, 1))
                if lo and hi and not lo & hi:
                    options[i][j] = next(iter(hi))
        first = sorted(
            ((i, j) for i, row in enumerate(options) for j, d in enumerate(row) if d is not None),
            key=lambda p: (abs(p[0] - target), p),
        )[:32]
        expect(
            first == [(x["sample"], x["pin"]) for x in detail["nearest"]], "Wrong displayed readings"
        )
    for row in detail["nearest"]:
        options[row["sample"]][row["pin"]] = row["failure_if"]

    out = [(THEORY / "Advice.antt").read_text()]

    def define(key, typ, body):
        out.append(f"abbrev {key} : {typ}\n{key} = {body}")

    def masks(pair, i):
        def mask(states):
            return vector(bit(states >> j & 1) for j in range(size))

        return f"sides ({mask(pair[0][i])}) ({mask(pair[1][i])})"

    for i in range(end + 1):
        define(f"f{i}", "Side", "(λ b. entry)" if i == 0 else masks(forward, i))
        define(f"b{i}", "Side", "unrestricted" if i == end else masks(back, i))
    define(f"slots{end}", "Slots", "[]")
    define(f"plan{end}", "Plan", "[]")
    proof = "(" + "refl, " * size + "tt)"
    pair = f"({proof}, {proof})"
    for i in reversed(range(end + 1)):
        typ = f"cut-{i} : Agreed edges entry f{i} slots{i} b{i} plan{i}"
        if i == end:
            term = f"terminal edges entry f{i}"
        else:
            define(f"slot{i}", "Slot Sample", ("target" if i == target else "plain") + f" w{i}")
            choices = ["omit" if p is None else f"request {bit(p)}" for p in options[i]]
            define(f"picks{i}", "Seq Decision", seq(choices))
            define(f"slots{i}", "Slots", f"slot{i} ∷ slots{i + 1}")
            define(f"plan{i}", "Plan", f"picks{i} ∷ plan{i + 1}")
            term = f"""extend edges entry f{i} f{i + 1} slot{i} slots{i + 1} b{i} b{i + 1} picks{i} plan{i + 1}
    {pair} {pair} refl cut-{i + 1}"""
        out.append(typ + f"\ncut-{i} = " + term)
    before = seq(f"w{i}" for i in reversed(range(target)))
    after = f"(take {number(end - target - 1)} xs{target + 1})"
    out.append(f"""pub checked-advice :
    (requests plan0 ≡ {number(detail["single_reads"])}) ×
    Advice edges entry [] (marked {before} w{target} {after}) plan0
checked-advice = (refl, cut-0.1 [] refl)""")
    shown = seq(
        f"({number(x['sample'])}, {number(x['pin'])}, {bit(x['failure_if'])})"
        for x in detail["nearest"]
    )
    out.append((THEORY / "Display.antt").read_text())
    out.append(f"""abbrev pub displayed : Seq Suggestion
displayed = {shown}

pub checked-display : Advice edges entry [] (marked {before} w{target} {after}) plan0 ×
    (nearest plan0 (size {{A = Sample}} {before}) {number(32)} ≡ displayed)
checked-display = (checked-advice.1, refl)""")
    return "\n\n".join(out)
