"""Reify a small total detector, encoder, Mealy DAG and classification tree.

Only fixed vocabulary and bounded numeric projections enter the proof.
The serializer does not evaluate any certificate or synthesize a machine.
"""

from __future__ import annotations

from itertools import product
from pathlib import Path

from scan_terms import bit, expect, natural

BASE = Path(__file__).resolve().parents[1] / "theory/residual"
CLAIMS = [
    "footprint",
    "shift-checked",
    "bank-reached",
    "one-step",
    "accepted",
    "covered",
    "tested",
    "tree-size",
    "quotient",
    "exact",
    "clocks",
    "unchanged",
    "arrivals",
    "information",
    "separation",
    "state-minimum",
    "bank-iff",
    "width",
    "optimum",
]


def number(n, limit):
    expect(type(n) is int and 0 <= n < limit, "Index outside the quotation domain")
    return n


def cardinal(n):
    number(n, 33)
    return "(suc " * n + "zero" + ")" * n


def le(n):
    return "(suc-le-suc " * n + "zero-le" + ")" * n


def tape(items, term="tt"):
    for v in reversed(list(items)):
        term = f"({v}, {term})"
    return term


def word(n, width):
    number(n, 1 << width)
    return tape(bit((n >> j) & 1) for j in range(width))


def at(q, j):
    return q + ".1" * j + ".0"


def named(i, p="tt"):
    return "(inr " * i + "(inl " + p + ")" + ")" * i


def by_state(name, ty, values, public=False):
    head = f"{'pub ' if public else 'abbrev '}{name} : {ty}"
    k = len(values)
    end = "(inr " * k + "p" + ")" * k
    return "\n".join(
        [
            head,
            *[f"{name} {named(i, 'p')} = {term}" for i, term in enumerate(values)],
            f"{name} {end} = absurd p",
        ]
    )


def dimensions(monitor):
    pins = monitor["pins"]
    expect(isinstance(pins, list) and 1 <= len(pins) <= 5, "Expected one to five probe pins")
    n = len(pins)
    h = max(number(p["oldest"], 6) for p in pins)
    k = number(monitor["data_states"], 9)
    w = number(monitor["data_bits"], 4)
    cells = number(monitor["history_bits"], 6)
    prior = number(monitor.get("previous_samples", 0), 9)
    fill = number(monitor["delay"], 9) + prior
    expect(
        k >= 2 and w >= 1 and cells + n <= 6 and 1 <= h <= fill <= 8,
        "Expected a small residual certificate with at most six old and current bits",
    )
    expect(
        monitor["kind"] == "window" and monitor["valid"] == "warm", "Expected a warm window monitor"
    )
    expect(
        number(monitor["startup_bits"], 5) == fill.bit_length()
        and number(monitor["sticky_bits"], 2) == 1
        and number(monitor["state_bits"], 9) == w + fill.bit_length() + 1,
        "Inconsistent register counts",
    )
    layout = []
    signals = {}
    for j, pin in enumerate(pins):
        expect(number(pin["index"], n) == j and isinstance(pin["net"], str), "Unordered probe map")
        for a in range(number(pin["oldest"], h + 1) + 1):
            key = pin["net"] + "@" + str(a)
            expect(key not in signals, "Duplicate window input")
            signals[key] = at("b", len(layout)) if a else at("x", j)
            if a:
                layout.append((a - 1) * n + j)
    expect(cells == len(layout), "Shift bank width does not match the probe map")
    sizes = {"pins": n, "h": h, "fill": fill, "cells": cells, "smaller": w - 1, "count": k}
    lines = [f"abbrev pub {name} : ℕ\n{name} = {natural(value)}" for name, value in sizes.items()]
    lines.extend(
        [
            f"enough : h ≤ fill\nenough = {le(h)}",
            f"abbrev fits : count ≤ capacity (suc smaller)\nfits = {le(k)}",
            f"gap : capacity smaller < count\ngap = {le((1 << (w - 1)) + 1)}",
            "pub footprint : (capacity cells ≡ "
            + cardinal(1 << cells)
            + ") × (count ≤ capacity (suc smaller)) × (capacity smaller < count)\nfootprint = (refl, fits, gap)",
        ]
    )
    return sizes, "\n\n".join(lines), signals, layout


def bank(n, h, layout):
    entries = {s: at("b", j) for j, s in enumerate(layout)}
    extract = tape(at(at("u", s // n), s % n) for s in layout)
    expand = tape(tape(entries.get(a * n + j, "false") for j in range(n)) for a in range(h))
    shift = tape(at("x", s) if s < n else entries[s - n] for s in layout)
    return f"""abbrev pub extract : Tape Word h → Bank
extract u = {extract}
abbrev expand : Bank → Tape Word h
expand b = {expand}
abbrev pub shift : Bank → Word → Bank
shift b x = {shift}"""


def graph(detector, signals):
    nodes = detector["nodes"]
    expect(isinstance(nodes, list) and len(nodes) <= 40, "Oversized detector")
    terms = {1: "true"}
    lines = ["abbrev pub raw : Bank → Word → Bool", "raw b x ="]

    def ref(i):
        expect(type(i) is int and abs(i) in terms, "Invalid detector edge")
        return terms[i] if i > 0 else "(not " + terms[-i] + ")"

    for j, g in enumerate(nodes, 2):
        if isinstance(g, str):
            expect(g in signals, "Unknown detector pin or age")
            terms[j] = signals[g]
        else:
            expect(isinstance(g, list) and len(g) == 2, "Invalid AND node")
            lines.append(f"    let a-{j} = {ref(g[0])} && {ref(g[1])} in")
            terms[j] = f"a-{j}"
    lines.append("    " + ref(detector["root"]))
    return "\n".join(lines)


def dag(rows, roots, slots, leaves, prefix, arg, ty):
    expect(isinstance(rows, list) and len(rows) <= 40, "Oversized decision DAG")
    terms = []

    def ref(i):
        expect(type(i) is int and -len(leaves) <= i < len(terms), "Invalid decision edge")
        return leaves[~i] if i < 0 else f"({prefix}-{i} {arg})"

    for j, (slot, low, high) in enumerate(rows):
        expect(type(slot) is int and slot in slots, "Invalid probe slot")
        terms.append(
            f"abbrev {prefix}-{j} : {ty}\n"
            f"{prefix}-{j} {arg} = cond {slots[slot]} {ref(high)} {ref(low)}"
        )
    return "\n".join(terms), [ref(i) for i in roots]


def machine(record, layout, n, k):
    enc, steps, roots = record["encoder"], record["step"], record["roots"]
    expect(isinstance(roots, list) and len(roots) == k, "Expected a root per code")
    zero = named(number(record["initial"], k))
    e, (code,) = dag(
        enc,
        [len(enc) - 1],
        {v: at("b", j) for j, v in enumerate(layout)},
        [named(i) for i in range(k)],
        "old",
        "b",
        "Bank → Code",
    )
    s, values = dag(
        steps,
        roots,
        {j: at("x", j) for j in range(n)},
        [f"({bit(i & 1)}, {named(i >> 1)})" for i in range(2 * k)],
        "node",
        "x",
        "Word → Bool × Code",
    )
    move = by_state("move", "Code → Word → Bool × Code", ["λ x. " + v for v in values])
    return f"""{e}
abbrev pub encode : Bank → Code
encode b = {code}

{s}
{move}

abbrev pub machine : Mealy Code Word
machine = record {{
    initial = {zero};
    output = λ q x. (move q x).0;
    update = λ q x. (move q x).1
}}"""


def examples(record, n, h, k):
    reps = record["representatives"]
    expect(
        isinstance(reps, list)
        and len(reps) == k
        and all(isinstance(r, list) and len(r) == h for r in reps),
        "Wrong representative count or length",
    )
    tapes = [tape(word(v, n) for v in reversed(r)) for r in reps]
    rep = by_state("rep", "Code → Tape Word h", tapes)
    hit = by_state("covered", "(i : Code) → code (rep i) ≡ i", ["refl"] * k, True)

    tests = record["tests"]
    expect(isinstance(tests, list) and len(tests) == k - 1, "Expected k−1 internal nodes")
    terms = []

    def branch(i):
        expect(type(i) is int and -k <= i < len(terms), "Invalid classification branch")
        return f"(leaf {named(~i)})" if i < 0 else f"ask-{i}"

    for j, (xs, left, right) in enumerate(tests):
        expect(isinstance(xs, list) and 1 <= len(xs) <= h, "Query length outside the residual horizon")
        prefix = "".join(word(v, n) + " ∷ " for v in reversed(xs[:-1])) + "[]"
        q = f"({prefix}, {le(len(xs))}, {word(xs[-1], n)})"
        terms.append(
            f"abbrev ask-{j} : Tree Code (Test Word h)\n"
            f"ask-{j} = ask {q} {branch(left)} {branch(right)}"
        )
    terms.append(f"abbrev pub tree : Tree Code (Test Word h)\ntree = ask-{k - 2}")
    terms.append(
        by_state("tested", "(i : Code) → classify tree (test machine h i) ≡ i", ["refl"] * k, True)
    )
    return rep + "\n\n" + hit, "\n".join(terms)


def cases(cells, pins):
    return "\n".join(
        f"one-step {tape(values[:cells], '_')} {tape(values[cells:], '_')} = (refl, refl)"
        for values in product(("false", "true"), repeat=cells + pins)
    )


def render(monitor, detector, record, rtl=None, shift=None):
    expect(
        set(record) == {"initial", "roots", "encoder", "step", "representatives", "tests"},
        "Wrong memory schema",
    )
    sizes, terms, signals, layout = dimensions(monitor)
    n, h, k = sizes["pins"], sizes["h"], sizes["count"]
    reps, tests = examples(record, n, h, k)
    source = (BASE / "Quote.antt").read_text()
    for label, body in {
        "sizes": terms,
        "bank": bank(n, h, layout),
        "graph": graph(detector, signals),
        "machine": machine(record, layout, n, k),
        "steps": cases(len(layout), n),
        "representatives": reps,
        "tests": tests,
    }.items():
        tag = "-- @" + label
        expect(source.count(tag) == 1, "Missing or duplicate proof slot")
        source = source.replace(tag, body)
    if rtl is None:
        expect(shift is None, "Cannot compare a missing implementation")
        return source.replace("-- @rtl-use", ""), CLAIMS
    import residual_rtl_terms as hardware

    text = source.replace("-- @rtl-use", hardware.USE) + "\n" + hardware.extension(rtl, monitor, sizes)
    claims = [*CLAIMS, *hardware.CLAIMS]
    if shift is None:
        return text, claims
    return text + "\n" + hardware.legacy(shift, rtl, monitor), [*claims, *hardware.SHIFT_CLAIMS]
