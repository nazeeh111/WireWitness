"""Reify a small event-wise erasure frontier from a freshly replayed Pipeline.

The existing one-step NAND quotation checks steering, register links and
ordered ports. The new terms compute age sets from physical ownership and
feed the original sparse labels to Bellman acceptance. masked_terms then
adds the hardware equations read from the monitor files.

Limits for quotation only: one or two erasures, one to eight stages, at
most eight drive bits, 24 NANDs, four paid groups, ten physical occurrences,
total price 64 and delay and history eight each. At most four plans and
24 sparse labels across all plans, eight per layer, 100,000 source bytes.
"""

from __future__ import annotations

from pathlib import Path

from pipeline_terms import TEMPLATE as LINE
from pipeline_terms import _graph, _le, _tables
from residual_terms import cardinal, named, number, word
from scan_terms import bit, expect

from wirewitness.allocation import ERASURE_FORMAT
from wirewitness.pipeline import Pipeline, menu

TEMPLATE = Path(__file__).resolve().parents[1] / "theory/bellman/Quote.antt"


def _bounds(result):
    expect(
        isinstance(result, Pipeline)
        and isinstance(result.record, dict)
        and result.record.get("format") == ERASURE_FORMAT,
        "Expected an event-wise erasure pipeline",
    )
    obj = result.record
    expect("order" not in obj, "Use input-order price tables for small erasure quotations")
    e, d, h = obj["erasures"], result.time.delay, result.time.prior
    expect(
        type(e) is int and 1 <= e <= 2 and all(type(v) is int and 0 <= v <= 8 for v in (d, h)),
        "Use one or two erasures, delay and extra history at most eight",
    )
    line = result.plant
    w, model = line.w, line.model
    n, m = len(model["registers"]), len(model["inputs"])
    expect(
        1 <= n <= 8 and m <= 8 and len(model["gates"]) <= 24,
        "Use one to eight stages, at most eight drives and 24 NANDs",
    )
    expect(
        len(w.actions) <= 4
        and len(w.all_taps) <= 10
        and len(w.observed) + sum(len(x.taps) for x in w.actions) <= 10,
        "Use at most four actions and ten physical pin occurrences",
    )
    costs = [g.cost for g in w.actions]
    expect(
        all(type(v) is int and 1 <= v <= 64 for v in costs) and sum(costs) <= 64,
        "Action prices must sum to at most 64",
    )
    expect(
        line.depth == n == len(model["next"]) == len(model["reset"])
        and len(model["drive"]) == 2
        and all(len(r) == m for r in model["drive"])
        and len(w.all_taps) == len(model["ages"]) == len(model["ports"]),
        "Invalid erasure pipeline dimensions",
    )
    rows = obj["plans"]
    expect(len(rows) == len(result.points) <= 4, "Use at most four erasure plans")
    total = 0
    for point, row in zip(result.points, rows, strict=True):
        labels = row["labels"]
        expect(
            isinstance(labels, list) and len(labels) == (len(costs) if point.cost else 0),
            "Missing or unexpected sparse layers",
        )
        for entries in labels:
            expect(
                isinstance(entries, list) and len(entries) <= 8, "Too many entries in a sparse layer"
            )
            total += len(entries)
    expect(total <= 24, "Use at most 24 sparse labels across the frontier")
    result._check()
    return costs


def _model(result, costs, slots):
    graph = result.plant.model
    text = LINE.read_text(encoding="utf-8")
    expect(
        text.count("abbrev n : ℕ") == 1 and text.count("abbrev pub works :") == 1,
        "Unknown shared pipeline template",
    )
    text = text[text.index("abbrev n : ℕ") : text.index("abbrev pub works :")]
    return _fill(
        text,
        {
            **_graph(graph),
            "occurrences": len(slots),
            "actions": len(costs),
            "delay": result.time.delay,
            "history": result.time.prior,
            "tables": _tables(graph, costs, slots),
        },
    )


def _fill(text, fields):
    for key, v in fields.items():
        tok = "@" + key + "@"
        expect(text.count(tok) == 1, f"Missing or duplicate quotation field {key}")
        text = text.replace(tok, str(v))
    expect(
        "@" not in text and len(text.encode()) <= 100000, "Incomplete or oversized erasure quotation"
    )
    return text


def _table(rows, d, e, cost):
    """The residual tape starts at age zero, including ages below the clipping window."""
    if not rows:
        return "[]"
    layers = []
    for layer in rows:
        entries = []
        for row in layer:
            expect(isinstance(row, list) and len(row) == 3, "Malformed sparse row")
            count, mask, paid = row
            entries.append(f"(({number(count, e + 1)}, {word(mask, d + 1)}), {number(paid, cost)})")
        layers.append("[" + ", ".join(entries) + "]")
    # Separate the outer brackets. AnTT can tokenize adjacent brackets as one name.
    return "[ " + ",\n    ".join(layers) + " ]"


def _plan(name, count, selected):
    lines = [f"abbrev pub {name} : F.Plan"]
    for i in range(count):
        lines.append(f"{name} {cardinal(i)} = {bit(int(i in selected))}")
    lines.append(f"{name} {cardinal(count).replace('zero', 'j')} = false")
    return "\n".join(lines)


def _claims(result, slots, costs):
    terms = []
    names = [
        "forced",
        "linked",
        "fits",
        "ordered",
        "exhaustive",
        "charge",
        "channels",
        "complete",
        "bounded",
        "physical",
    ]
    e = result.record["erasures"]
    d = result.time.delay
    model = result.plant.model
    points = result.points

    def claim(name, text):
        terms.append(text.strip())
        names.append(name)

    if not points:
        seen = len({j for j in model["ages"] if j <= d})
        claim(
            "impossible",
            f"""
pub impossible : (buy : F.Plan) (u : ℕ) → can buy u → ⊥
impossible = M.impossible plant target held n moves d h loss driver
    groups (bag zero) bounded {_le(seen, e)}""",
        )
        return "\n\n".join(terms), names

    r = points[0].bits
    expect(1 <= r <= d, "Erasure plans need a positive data width")
    claim(
        "minimum",
        f"""
pub minimum : (buy : F.Plan) (u : ℕ) → can buy u → capacity {r} ≤ u
minimum = M.floor plant target held n moves d h loss driver
    groups (bag zero) bounded {r - 1} (le_refl loss)""",
    )
    for i, (pt, row) in enumerate(zip(points, result.record["plans"], strict=True)):
        r, c = pt.bits, pt.cost
        k = d - r
        w = points[i + 1].bits - 1 if i + 1 < len(points) else d
        expect(
            0 <= r <= w <= d
            and pt.states == 1 << r
            and len(pt.tail.chosen) == e + 1
            and row["pins"] == list(pt.tail.chosen)
            and row["selected"] == list(pt.offers)
            and row["bits"] == r
            and pt.tail.ages == tuple(model["ages"][pin] for pin in pt.tail.chosen)
            and pt.tail.ages[0] == k
            and c == sum(costs[j] for j in pt.offers),
            "Invalid erasure plan or band",
        )
        key = f"b{r}"
        buy = f"buy-{key}"
        terms.append(_plan(buy, len(costs), pt.offers))
        claim(
            f"price-{key}",
            f"""
pub price-{key} : F.quote groups zero {buy} ≡ {c}
price-{key} = refl""",
        )
        prev_age = prev_idx = None
        for j, pin in enumerate(pt.tail.chosen):
            age = model["ages"][pin]
            at = next(
                (
                    slot
                    for slot, (wire, g) in enumerate(slots)
                    if pin == wire and (g is None or g in pt.offers)
                ),
                None,
            )
            expect(at is not None, "The selected lane has no enabled pin occurrence")
            idx = named(at)
            name = f"lane-{key}-{j}"
            first = f"age {idx} + {r} ≡ d" if not j else f"age {prev_idx} < age {idx}"
            before = "refl" if not j else _le(prev_age + 1, age)
            prev_age, prev_idx = age, idx
            claim(
                name,
                f"""
pub {name} : (age {idx} ≡ {age}) × (pin {idx} ≡ {model["ports"][pin]}) ×
    (G.mask n m p a circuit menu (λ v. {buy} (ordinal a v)) {idx} ≡ true) ×
    (selected {buy} {age} ≡ true) × ({first}) × (age {idx} ≤ d)
{name} = (refl, refl, refl, refl, {before}, {_le(age, d)})""",
            )
        claim(
            f"exact-{key}",
            f"""
pub exact-{key} : works {buy} (capacity {r}) ×
    ((u : ℕ) → works {buy} u → capacity {r} ≤ u)
exact-{key} = E.exact plant target driver held n (selected {buy}) (bounded {buy})
    moves {k} {r} h loss refl refl""",
        )
        terms.append(
            f"abbrev table-{key} : B.Table d\ntable-{key} = " + _table(row["labels"], d, e, c)
        )
        claim(
            f"accept-{key}",
            f"""
pub accept-{key} : B.accept d {w} (suc loss) (F.quote groups zero {buy})
    groups (bag zero) table-{key} ≡ true
accept-{key} = refl""",
        )
        condition, extra, limit = (
            ("", "", "(inr (le_refl d))")
            if i + 1 == len(points)
            else (f"u < capacity {w + 1} → ", " small", "(inl small)")
        )
        claim(
            f"lower-{key}",
            f"""
pub lower-{key} : (other : F.Plan) (u : ℕ) → can other u →
    {condition}{c} ≤ F.quote groups zero other
lower-{key} other u ok{extra} = M.cheapest plant target held n moves d h loss driver
    groups (bag zero) bounded {w} {c} table-{key} accept-{key} other u ok {limit}""",
        )
        claim(
            f"optimal-{key}",
            f"""
pub optimal-{key} : (u : ℕ) → capacity {r} ≤ u →
    {condition}can {buy} u × ((other : F.Plan) → can other u → {c} ≤ F.quote groups zero other)
optimal-{key} u room{extra} = M.plateau plant target held n moves d h loss driver
    groups (bag zero) bounded {buy} {r} {w} table-{key}
    ({k}, {r}, refl, refl, le_refl loss, le_refl {r}) (inr accept-{key}) u room {limit}""",
        )
    return "\n\n".join(terms), names


def emit(result: Pipeline) -> tuple[str, list[str]]:
    """Caller has already reconstructed the original project and replayed the native evidence."""
    costs = _bounds(result)
    free, groups = menu(result.plant.w)
    slots = [(i, None) for i in free] + [(i, j) for j, items in enumerate(groups) for i in items]
    model = _model(result, costs, slots)
    claims, names = _claims(result, slots, costs)
    fields = {
        "model": model,
        "loss": result.record["erasures"],
        "claims": claims,
    }
    return _fill(TEMPLATE.read_text(encoding="utf-8"), fields), names
