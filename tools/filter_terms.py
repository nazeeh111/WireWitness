"""Typed, bounded quotation of the two prim_filter observation plans."""

from __future__ import annotations

from scan_terms import bit, bits, expect, natural


def sequence(terms):
    return " ∷ ".join([*terms, "[]"])


def table(plant):
    domain, moves = plant["domain"]["rows"], plant["moves"]
    states = [row["state"] for row in domain]
    expect(
        all(type(q) is int for q in states) and sorted(states) == list(range(16)),
        "Expected every four-bit filter state exactly once",
    )
    roots = [q for q, row in zip(states, domain, strict=True) if row["parent"] is None]
    expect(roots == [0], "Expected just the all-zero reset state")
    expect(len(moves) == 64, "Expected one filter edge per state and binary drive")
    cells, order = [], {}
    for i, row in enumerate(moves):
        expect(
            isinstance(row, list) and len(row) == 5 and all(type(v) is int for v in row),
            "Malformed filter transition",
        )
        q, word, event, dst, drive = row
        expect(
            0 <= q < 16 and 0 <= dst < 16 and 0 <= drive < 4 and word & 3 == drive,
            "Unknown state, input or raw drive order",
        )
        key = states[q], drive
        expect(key not in order, "Duplicate filter state and input")
        order[key] = i
        value = f"({bits(key[0], 4)}, {bits(word, 4)}, {bit(event)}, {bits(states[dst], 4)})"
        cells.append(f"abbrev edge-{i} : Cell\nedge-{i} = {value}")
    ordered = [f"edge-{order[key]}" for key in sorted(order)]
    cells.append("abbrev pub rows : Seq Cell\nrows =\n    " + " ∷\n    ".join([*ordered, "[]"]))
    return "\n\n".join(cells)


def witnesses(plant, pairs):
    """The before arm travels back from the mark. The after arm travels forward."""
    moves = plant["moves"]
    seen = set()

    def quote(row, mask, left, right, claim, plan):
        bad, clear = row["bad"], row["clear"]
        mark = row["mark"]
        expect(
            isinstance(bad, list)
            and isinstance(clear, list)
            and 1 <= len(bad) == len(clear) <= 24
            and all(type(i) is int and 0 <= i < 64 for i in (*bad, *clear))
            and type(mark) is int
            and 0 <= mark < len(bad),
            "Malformed conflict",
        )

        def observation(j):
            return bits(moves[bad[j]][1] & mask, 4)

        def step(j, reverse=False):
            x, y = bad[j], clear[j]
            seen.update(((reverse, x), (reverse, y)))
            prefix, name = ("flip ", "back") if reverse else ("", "id")
            return f"{prefix}edge-{x}, {prefix}edge-{y}, ({name}-{x}, refl), ({name}-{y}, refl)"

        def walk(indices, reverse=False):
            term = "(refl, refl)"
            for j in reversed(indices):
                term = f"({step(j, reverse)}, refl, refl,\n         {term})"
            return term

        def loop(reverse):
            index = row["past_loop_end" if reverse else "loop"]
            expect(
                type(index) is int and (1 <= index <= mark if reverse else mark < index < len(bad)),
                "Expected a nonempty ordered-pair cycle",
            )
            stem = list(range(mark - 1, index - 1, -1)) if reverse else list(range(mark + 1, index))
            cycle = list(range(index - 1, -1, -1)) if reverse else list(range(index, len(bad)))
            point = 3 if reverse else 0
            x, y = (f"edge-{path[cycle[0]]}.{point}" for path in (bad, clear))
            return (
                f"({sequence(map(observation, stem))}, {x}, {y},\n        {walk(stem, reverse)},\n"
                f"       {observation(cycle[0])}, {sequence(map(observation, cycle[1:]))},\n"
                f"       {walk(cycle, reverse)})"
            )

        def past_two():
            expect(
                mark == 2 and len(bad) == 3 and row["loop"] is None and row["past_loop_end"] is None,
                "Expected exactly two preceding observations and no loops",
            )

            def path(ids):
                term = "tt"
                for i in ids[:mark]:
                    seen.add((True, i))
                    term = f"(flip edge-{i}, (back-{i}, refl), refl, {term})"
                return term

            return (
                f"({observation(1)} ∷ {observation(0)} ∷ [], refl,\n"
                f"       {path(bad)},\n       {path(clear)})"
            )

        before = loop(True) if left else past_two()
        after = loop(False) if right else "([], refl, tt, tt)"
        ls = "forever" if left else "(last two)"
        rs = "forever" if right else "(last zero)"
        return (
            f"pub {claim} : Conflict rows (read {plan}) any-state {ls} {rs}\n"
            f"{claim} =\n    ({observation(mark)}, {step(mark)}, refl, refl,\n"
            f"     {before},\n     {after})"
        )

    no_store, no_input, short = pairs
    cuts = [
        quote(no_store, 7, True, True, "without-store", "input-only"),
        quote(no_input, 13, True, False, "without-input", "store-only"),
        quote(no_input, 5, True, True, "free-loop", "free"),
        quote(short, 15, False, False, "short", "both"),
    ]
    # On this pair the pre-loop starts at the actual reset state on both sides.
    # Quote the same rows forward to reuse the two cuts with a known reset.
    mark = no_input["mark"]

    def before(path):
        proof = "refl"
        for i in path[:mark]:
            seen.add((False, i))
            proof = f"(edge-{i}, (id-{i}, refl), refl, {proof})"
        return proof

    for plan, name, cut in (
        ("free", "free-start", "free-loop"),
        ("store-only", "store-start", "without-input"),
    ):
        prefix = sequence(
            bits(moves[i][1] & (5 if plan == "free" else 13), 4)
            for i in reversed(no_input["bad"][:mark])
        )
        cuts.append(
            f"pub {name} : Together rows (read {plan}) initial {cut}.1.0 {cut}.2.0\n"
            f"unfolding {cut}\n{name} = ({prefix},\n    {before(no_input['bad'])},\n    {before(no_input['clear'])})"
        )
    facts = []
    for back, j in sorted(seen):
        key, fn, ty = (
            ("back", "backwards", f"(flip edge-{j}) (reverse rows)")
            if back
            else ("id", "includes", f"edge-{j} rows")
        )
        facts.append(f"{key}-{j} : Listed {ty}\n{key}-{j} = {fn} edge-{j}.0 edge-{j}.1.0 edge-{j}.1.1")
    return "\n\n".join([*facts, *cuts])


def controls():
    states = [bits(i, 4) for i in range(16)]
    cover = [
        "abbrev states : Seq Quad",
        "states = " + sequence(states),
        "",
        "cover : (q : Quad) → Listed q states",
    ]
    arrived = ["arrived : (s : Quad) → run (setup s) ≡ s"]
    for i, state in enumerate(states):
        cover.append(f"cover {state} = " + "inr (" * i + "inl refl" + ")" * i)
        arrived.append(f"arrived {state} = refl")
    return "\n".join(cover), "\n".join(arrived)


def prices(model, report):
    plans = {(): "free", (0,): "store-only", (1,): "input-only", (0, 1): "both"}
    storage, raw = model["menu"]["prices"]
    lines = [
        "abbrev store-price : ℕ",
        "store-price = " + natural(storage),
        "abbrev input-price : ℕ",
        "input-price = " + natural(raw),
    ]
    first, later = report["bands"]
    for name, ty, quote in (
        ("selected", "Plan", lambda band: plans[tuple(band["selected"])]),
        ("billed", "ℕ", lambda band: natural(band["cost"])),
        ("prior", "ℕ", lambda band: natural(band["minimum_history"])),
    ):
        lines.extend(
            [
                f"abbrev pub {name} : ℕ → {ty}",
                f"{name} zero = {quote(first)}",
                f"{name} (suc d) = {quote(later)}",
            ]
        )
    return "\n".join(lines)
