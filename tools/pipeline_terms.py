"""Quote a reconstructed pipeline, including capacities between powers of two.

Use after native replay. Only bounded numerals, bits and fixed vocabulary enter
the terms. RTL lowering and pin ownership remain trusted. These bounds apply to
the proof quotation only, independently of the pipeline compiler's limits.
Use 1–24 stages, at most 16 drive bits, 48 NANDs and 32 pin occurrences
over at most eight actions. Cap total price at 128, delay and prior history
at 24 each and source at 120,000 bytes.
"""

from __future__ import annotations

from pathlib import Path

from residual_terms import by_state, cardinal, named, number, tape
from scan_terms import bit, expect

from wirewitness.allocation import PIPELINE_FORMAT
from wirewitness.pipeline import Pipeline, menu

TEMPLATE = Path(__file__).resolve().parents[1] / "theory/grouped/Quote.antt"


def _bounds(result):
    """Reject large inputs before expanding groups, unary terms or plan proofs."""
    expect(isinstance(result, Pipeline), "Expected a reconstructed pipeline")
    expect(result.record.get("format") == PIPELINE_FORMAT, "This quotation requires intact taps")
    line = result.plant
    model, w = line.model, line.w
    n, m = len(model["registers"]), len(model["inputs"])
    # A total stage map into Slots n has no witness at n = 0.
    expect(1 <= n <= 24, "Pipeline quotation requires 1 to 24 actual stages")
    expect(m <= 16 and len(model["gates"]) <= 48, "Pipeline quotation allows 16 inputs and 48 NANDs")
    expect(
        all(type(x) is int and 0 <= x <= 24 for x in (result.time.delay, result.time.prior)),
        "Pipeline quotation allows delay and history up to 24 each",
    )
    expect(
        len(w.actions) <= 8 and len(result.points) <= len(w.actions) + 1,
        "Pipeline quotation allows up to eight actions",
    )
    expect(
        len(w.all_taps) <= 32 and len(w.observed) + sum(len(x.taps) for x in w.actions) <= 32,
        "Pipeline quotation allows at most 32 pin occurrences including overlaps",
    )
    costs = [x.cost for x in w.actions]
    expect(
        all(type(c) is int and 0 <= c <= 128 for c in costs) and sum(costs) <= 128,
        "Pipeline quotation requires total action price at most 128",
    )
    expect(
        n == line.depth == len(model["next"]) == len(model["reset"])
        and len(model["drive"]) == 2
        and all(len(x) == m for x in model["drive"])
        and len(model["ports"]) == len(model["ages"]) == len(w.all_taps),
        "Inconsistent pipeline dimensions",
    )
    result._check()
    return costs


def _graph(model):
    n, m = len(model["registers"]), len(model["inputs"])
    gates = []
    end = 2 + n + m
    for x, y in model["gates"]:
        gates.append(f"({number(x, end)}, {number(y, end)})")
        end += 1
    for root in [*model["ports"], *model["next"], model["legal"], model["target"]]:
        number(root, end)
    # The final stage is an arbitrary total extension beyond the used prefix.
    stage = [f"stage {cardinal(i)} = {named(i)}" for i in range(n - 1)]
    stage.append(f"stage {cardinal(n - 1).replace('zero', 'j')} = {named(n - 1)}")
    links = [f"linked {cardinal(i)} ok = refl" for i in range(n)]
    impossible = "(le_of_suc-le-suc " * n + "ok" + ")" * n
    links.append(
        f"linked {cardinal(n).replace('zero', 'j')} ok = absurd (not-suc-le-zero {impossible})"
    )
    return {
        "registers": n,
        "inputs": m,
        "gates": "[" + ", ".join(gates) + "]",
        "reset": tape(map(bit, model["reset"])),
        "next": tape(model["next"]),
        "legal": model["legal"],
        "target": model["target"],
        "low": tape(map(bit, model["drive"][0])),
        "high": tape(map(bit, model["drive"][1])),
        "stages": "\n".join(stage),
        "links": "\n".join(links),
    }


def _le(x, y):
    expect(0 <= x <= y, "Invalid pipeline interval")
    return f"(le-add_right {x} {y - x})"


def _owner(i):
    return "none" if i is None else f"(some {named(i)})"


def _tables(model, costs, slots):
    n = len(model["registers"])
    ages = [number(model["ages"][i], n + 1) for i, _ in slots]
    return "\n\n".join(
        [
            by_state("pin", "Slots p → Wire", [model["ports"][i] for i, _ in slots]),
            by_state("age", "Slots p → ℕ", ages),
            by_state("owner", "Slots p → G.Owner a", [_owner(i) for _, i in slots]),
            by_state("fee", "Slots a → ℕ", costs),
            by_state("fits", "(i : Slots p) → age i ≤ n", [_le(x, n) for x in ages], True),
            by_state(
                "ordered",
                "(i : Slots p) → pin i ≡ source n m circuit stage (age i)",
                ["refl"] * len(slots),
                True,
            ),
        ]
    )


def _stale(model, costs, slots, delay, ceiling):
    """Any affordable occurrence is too late, even at unlimited capacity."""
    cases = []
    for i, owner in slots:
        age = model["ages"][i]
        price = 0 if owner is None else costs[owner]
        if age > delay:
            cases.append(f"λ cheap. {_le(delay + 1, age)}")
        else:
            cases.append(f"λ cheap. absurd (not-le_of_lt {_le(ceiling + 1, price)} cheap)")
    return by_state(
        "stale",
        f"(i : Slots p) → G.ask n m p a circuit menu i ≤ {ceiling} → d < age i",
        cases,
        True,
    )


def _claims(result, slots, costs):
    model = result.plant.model
    points = result.points
    d = result.time.delay
    names = ["forced", "linked", "fits", "ordered"]
    terms = []

    def claim(name, text):
        names.append(name)
        terms.append(text.strip())

    for i, pt in enumerate(points):
        expect(len(pt.offers) <= 1, "Expected one pipeline action or a free tap")
        (pin,) = pt.tail.chosen
        owner = pt.offers[0] if pt.offers else None
        index = named(slots.index((pin, owner)))
        r, price, key = pt.bits, pt.cost, pt.name
        expect(
            model["ages"][pin] + r == d
            and pt.states == 1 << r
            and price == (0 if owner is None else costs[owner]),
            "Tap, delay or price does not match its pipeline plan",
        )
        w = points[i + 1].bits - 1 if i + 1 < len(points) else d
        ceiling = points[i - 1].cost - 1 if i else sum(costs)
        claim(
            f"row-{key}",
            f"""
pub row-{key} : G.Row n m p a circuit menu d h {r} {w} {price} {ceiling}
row-{key} = G.frontier n m p a circuit menu checked {index}
    {r} h {w} {ceiling} {_le(r, w)} {_le(price, ceiling)} refl refl""",
        )
        # Bind the action and the physical occurrence, even when two
        # groups share a wire or have equal prices.
        claim(
            f"chosen-{key}",
            f"""
abbrev buy-{key} : Plan a
buy-{key} = G.just a {_owner(owner)}
pub chosen-{key} : (owner {index} ≡ {_owner(owner)}) × (pin {index} ≡ {model["ports"][pin]}) ×
    (price a fee buy-{key} ≡ {price}) × works buy-{key} (capacity {r})
chosen-{key} = (refl, refl, refl, G.construct n m p a circuit menu checked {index} {r} h)""",
        )

    if not points or points[-1].cost:
        ceiling = points[-1].cost - 1 if points else sum(costs)
        claim("stale", _stale(model, costs, slots, d, ceiling))
        if not points:
            claim(
                "all-too-late",
                f"""
pub all-too-late : (buy : Plan a) (u : ℕ) → works buy u → ⊥
all-too-late buy = G.late n m p a circuit menu checked d h {ceiling}
    stale buy (bill a fee buy)""",
            )
            return "\n\n".join(terms), names

    first = points[0]
    claim(
        "minimum",
        f"""
pub minimum : (buy : Plan a) (u : ℕ) → works buy u → capacity {first.bits} ≤ u
minimum buy u ok = (row-{first.name}.3 buy u ok).1 (bill a fee buy)""",
    )
    if first.bits > 0:
        claim(
            "no-tap",
            f"""
pub no-tap : (buy : Plan a) (u : ℕ) → u ≤ capacity {first.bits - 1} → works buy u → ⊥
no-tap = G.no-tap n m p a circuit menu checked d h {first.bits - 1} refl""",
        )

    # A cheaper purchase needs the next row's full state count. This
    # covers capacities between powers of two, including the final gap.
    for i, pt in enumerate(points):
        name = f"price-{pt.name}"
        limit = ""
        if i + 1 < len(points):
            nxt = points[i + 1]
            limit = f"u < capacity {nxt.bits} → "
            rhs = (
                f"λ small. lt_of_not-le (λ cheap. not-le_of_lt small "
                f"((row-{nxt.name}.3 buy u ok).1 cheap))"
            )
        elif pt.cost:
            rhs = (
                f"lt_of_not-le (λ cheap. G.late n m p a circuit menu "
                f"checked d h {pt.cost - 1} stale buy cheap u ok)"
            )
        else:
            rhs = "zero-le"
        claim(
            name,
            f"""
pub {name} : (buy : Plan a) (u : ℕ) → works buy u → {limit}{pt.cost} ≤ price a fee buy
{name} buy u ok = {rhs}""",
        )
    return "\n\n".join(terms), names


def emit(result: Pipeline) -> tuple[str, list[str]]:
    """Return source and unqualified public claim names for a replayed result."""
    costs = _bounds(result)
    free, groups = menu(result.plant.w)
    slots = [(j, None) for j in free] + [(j, i) for i, group in enumerate(groups) for j in group]
    model = result.plant.model
    fields = {
        **_graph(model),
        "occurrences": len(slots),
        "actions": len(costs),
        "delay": result.time.delay,
        "history": result.time.prior,
        "tables": _tables(model, costs, slots),
    }
    fields["claims"], names = _claims(result, slots, costs)
    text = TEMPLATE.read_text(encoding="utf-8")
    for key, value in fields.items():
        marker = f"@{key}@"
        expect(text.count(marker) == 1, f"Missing or duplicate pipeline field {key}")
        text = text.replace(marker, str(value))
    expect("@" not in text and len(text.encode()) <= 120000, "Incomplete or oversized pipeline terms")
    return text, names
