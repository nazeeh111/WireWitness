"""Serialize a four-state AXI horizon certificate for replay in AnTT."""

from __future__ import annotations

from scan_terms import bit, bits, expect, machine, natural

BANDS = ("instant", "delayed")
PURCHASES = {(): "free-only", (0,): "buy-ready", (1,): "buy-valid", (0, 1): "buy-both"}


def matrix(rows, entries):
    table, last = {}, ()
    for cell in rows:
        expect(
            isinstance(cell, list) and len(cell) == 3 and all(type(x) is int for x in cell),
            "Invalid rank triple",
        )
        s, t, n = cell
        expect(0 <= s < 4 and 0 <= t < 4 and last < (s, t), "Unordered or invalid rank cell")
        last = s, t
        table[last] = n

    def row(s):
        return "    (four " + " ".join(entries(table.get((s, t))) for t in range(4)) + ")"

    return "four\n" + "\n".join(row(s) for s in range(4))


def tables(data, report):
    menu = data["menu"]
    bands = data["frontier"]["bands"]
    rows = data["plant"]["domain"]["rows"]
    initial = sum(1 << i for i, x in enumerate(rows) if x["parent"] is None)
    body = [machine(data["plant"]["moves"], initial)]
    # Only fixed identifiers and checked integer constants enter the proof.
    for name, value in zip(
        ("observed", "ready-bit", "valid-bit"), [menu["free"], *menu["groups"]], strict=True
    ):
        body.append(f"abbrev pub {name} : Bus\n{name} = {bits(value, 4)}")
    for name, value in zip(("ready-cost", "valid-cost"), menu["prices"], strict=True):
        body.append(f"abbrev pub {name} : ℕ\n{name} = {natural(value)}")

    def per_band(name, ty, f):
        lines = [f"abbrev pub {name} : Band → {ty}"]
        for tag, band, info in zip(BANDS, bands, report["bands"], strict=True):
            lines.append(f"{name} {tag} = {f(band, info)}")
        body.append("\n".join(lines))

    per_band("chosen", "Purchase", lambda b, _: PURCHASES[tuple(b["selected"])])
    per_band("starts", "ℕ", lambda b, _: natural(b["start"]))
    per_band("billed", "ℕ", lambda _, info: natural(info["cost"]))
    per_band("charged", "ℕ", lambda band, _: natural(band["charges"][0][1]))
    per_band(
        "prefix",
        "Control → Control → Bool",
        lambda b, _: matrix(b["ranks"], lambda n: bit(int(n is not None))),
    )
    per_band(
        "rank",
        "Control → Control → ℕ",
        lambda b, _: matrix(b["ranks"], lambda n: natural(0 if n is None else n)),
    )
    return "\n\n".join(body)


def citation(witness):
    declarations = []
    for name, key in (("bad", "bad"), ("ok", "clear")):
        for pos, row in enumerate(witness[key]):
            expect(type(row) is int and 0 <= row < 16, "Invalid row number")
            slot = f"{name}-{pos}"
            declarations.append(f"abbrev pub {slot} : Citation\n{slot} = (axi-{row}, id-{row}, refl)")
    return "\n\n".join(declarations)


def samples(prefix):
    return "\n\n".join(
        f"abbrev sample-{i} : Sample\nsample-{i} = ({bits(mask, 4)}, {bits(value, 4)})"
        for i, (mask, value) in enumerate(prefix)
    )
