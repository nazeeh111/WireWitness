"""Bounded quotation of a scheduled allocation point after native replay.

Only numerals, bit constants and generated identifiers go into the terms.
The closure algorithm proposes row indices. AnTT checks every drive on
every row, including disallowed entries and the last move to a dead end.
"""

from __future__ import annotations

import re
from itertools import combinations
from pathlib import Path

from residual_terms import at, by_state, cardinal, le, named, number, tape, word
from scan_terms import bit, expect

from wirewitness.allocation_cuts import memory
from wirewitness.common import Budget
from wirewitness.logic import bit as literal
from wirewitness.plant import unpack
from wirewitness.scheduled import _closure

TEMPLATE = Path(__file__).resolve().parents[1] / "theory/scheduled/Quote.antt"
MINIMUM = ["readback", "distinct", "lower"]
CLAIMS = [
    "seeded",
    "image",
    "reachable",
    "modeled",
    "observations",
    "agrees",
    "initialize",
    "transitions",
    "follows",
    "certificate",
    "implemented",
    "active",
    "latched",
]


def lookup(raw, a, b, w, states):
    """Read the emitted combinational row ROM, including omitted zeros."""
    text = raw.decode("utf-8")
    fields = [
        name for name, width in (("phase", a), ("sticky", 1), ("ww_memory", b), ("probe", w)) if width
    ]
    head = "        case ({" + ", ".join(fields) + "})\n"
    tail = "            default: row = 0;\n        endcase"
    if head not in text:
        expect(
            f"    wire [{b}:0] row = 0;\n" in text and "case (" not in text, "Missing scheduled ROM"
        )
        return {}
    expect(
        text.count(head) == text.count(tail) == text.count("case (") == 1
        and text.index(head) < text.index(tail),
        "Ambiguous scheduled ROM",
    )
    body = text.split(head)[1].split(tail)[0]
    width = a + 1 + b + w
    cells = {}
    for line in body.splitlines():
        match = re.fullmatch(rf"            {width}'h([0-9a-f]+): row = {b + 1}'d([0-9]+);", line)
        expect(match, "Unexpected scheduled case item")
        key = number(int(match[1], 16), 1 << width)
        value = number(int(match[2]), 2 * states)
        expect(key not in cells and value, "Duplicate or redundant scheduled case item")
        cells[key] = divmod(value, 2)
    return cells


def equations(g, names, roots, output):
    """Signed AND graph as lets in topological order, without host folding."""
    terms = {1: "true"}
    lines = []

    def ref(i):
        return terms[i] if i > 0 else f"(not {terms[-i]})"

    cone = sorted(g.cone(roots))
    expect(len(cone) <= 64, "Oversized one-step graph")
    for i in cone:
        x = g.nodes[i]
        if isinstance(x, str):
            terms[i] = names[x]
        else:
            a, b = x
            terms[i] = f"g-{i}"
            lines.append(f"    let g-{i} = {ref(a)} && {ref(b)} in")
    lines.append("    " + output([ref(i) for i in roots]))
    return "\n".join(lines)


def vector(g, drives, roots):
    """Propose concrete reduction results. AnTT independently normalizes each cone."""
    row = g.evaluate(drives)
    return sum(int(literal(row, x)) << i for i, x in enumerate(roots))


def legal(n):
    return "(" * n + "refl" + ", refl, refl)" * n


def circuit(p, states):
    # The reset image can depend on arbitrary old registers and inputs.
    r = p.reset
    names = sorted(r.graph.names.values())
    n, m, w = len(names), len(p.inputs), len(p.ports)
    expect(n <= 5 and len(p.state_names) <= 8, "Oversized reset or register cone")
    image = equations(r.graph, {k: at("u", j) for j, k in enumerate(names)}, r.after, tape)
    boot, initial, seeds = [], [], {}
    for i in range(1 << n):
        q = p.states.index(vector(r.graph, unpack(names, i), r.after))
        boot.append(f"boot {word(i, n)} = {states[q]}")
        initial.append(f"seeded {word(i, n)} = (refl, refl)")
        seeds[q] = word(i, n)

    def outcome(xs):
        menu = tape(xs[2 : 2 + w])
        return f"({xs[0]}, {menu}, {xs[1]}, {tape(xs[2 + w :])})"

    pins = {k: at("q", i) for i, k in enumerate(p.state_names)}
    pins.update({k: at("u", i) for i, k in enumerate(p.inputs)})
    graph = equations(p.w.graph, pins, p.roots, outcome)
    known = {(s, v): i for i, (s, _, _, _, v) in enumerate(p.moves)}
    expect(len(known) == len(p.moves), "Repeated source and input witness")
    effect = {tuple(row[:4]): i for i, row in enumerate(p.moves)}
    # A move can represent several drives with the same menu, event and successor.
    # Expand the omitted drives. No uncovered legal input may be marked illegal.
    rows, proof, moves = [], [], {}
    for i, s in enumerate(states):
        for v in range(1 << m):
            key = f"{s} {word(v, m)}"
            j = known.get((i, v))
            if j is None:
                drives = {**unpack(p.state_names, p.states[i]), **unpack(p.inputs, v)}
                x = vector(p.w.graph, drives, p.roots)
                if x & 1:
                    dst = p.states.index(x >> (2 + w))
                    j = effect[i, x >> 2 & ((1 << w) - 1), x >> 1 & 1, dst]
            if j is None:
                row, case = f"false, {word(0, w)}, false, {s}", "λ e. absurd (false≢true e)"
            else:
                _, menu, hit, dst, _ = p.moves[j]
                moves[i, v] = j
                row, case = (
                    f"true, {word(menu, w)}, {bit(hit)}, {states[dst]}",
                    "λ e. (refl, refl, refl)",
                )
            rows.append(f"row {key} = ({row})")
            proof.append(f"modeled {key} = (refl, {case})")

    # Recover one actual reset-rooted path to every independent entry.
    paths, reachable = [], []
    for i, record in enumerate(p.domain.rows):
        q = record["parent"]
        if q is None:
            u, xs = seeds[i], []
        else:
            u, xs = paths[q]
            v = next(v for (s, v), j in moves.items() if s == q and p.moves[j][3] == i)
            xs = [f"({states[q]}, {word(v, m)})", *xs]
        paths.append((u, xs))
        reachable.append(f"reachable {states[i]} = ({u}, [{', '.join(xs)}], {legal(len(xs))}, refl)")
    return {
        "moves": "\n".join(rows),
        "encoding": "\n".join(
            f"encode {s} = {word(x, len(p.state_names))}"
            for s, x in zip(states, p.states, strict=True)
        ),
        "initial": image,
        "boot": "\n".join(boot),
        "seeded": "\n".join(initial),
        "image": "\n".join(
            f"image {s} ok = ({seeds[i]}, refl)"
            if i in seeds
            else f"image {s} ok = absurd (false≢true ok)"
            for i, s in enumerate(states)
        ),
        "reachable": "\n".join(reachable),
        "graph": graph,
        "modeled": "\n".join(proof),
    }, moves


def observations(plant, point, states):
    """Use zero padding for unavailable menu pins and preserve overlapping groups."""
    width = len(plant.ports)
    count = len(plant.inputs)
    drives = range(1 << count)
    tests = [f"observations ({s}, {word(v, count)}) = refl" for s in states for v in drives]

    def padded(mask):
        return tape(at("(menu e)", j) if (mask >> j) & 1 else "false" for j in range(width))

    def read(j):
        if (plant.free >> j) & 1:
            return at("b.0", j)
        for i in point.offers:
            if plant.groups[i] >> j & 1:
                return at(f"(get_or (b.1 {named(i)}) {word(0, width)})", j)
        raise ValueError("Probe outside the purchased menu")

    pins = point.tail.chosen
    return {
        "states": "\n".join(f"    {x} : Control" for x in states),
        "reset": "\n".join(
            f"reset {x} = {bit(int(i in plant.initial))}" for i, x in enumerate(states)
        ),
        "free": padded(plant.free),
        "group": by_state(
            "group", "Slots actions → Move → Bus", ["λ e. " + padded(m) for m in plant.groups]
        ),
        "buy": by_state(
            "buy", "Plan actions", [bit(int(i in point.offers)) for i in range(len(plant.groups))]
        ),
        "decode": tape(read(j) for j in pins),
        "project": tape(at("v", j) for j in pins),
        "observations": "\n".join(tests),
    }


def rules(t, raw):
    count, a, b = t._shape()
    w = len(t.chosen)
    width = a + 1 + b + w
    expect(width <= 8, "Scheduled ROM exceeds eight key bits")
    cells = lookup(raw, a, b, w, t.states)
    expect(
        len(cells) == sum(bool(alarm or dst) for *_, alarm, dst in t.rules),
        "Changed scheduled case count",
    )
    phase = ["abbrev phase-bits : ℕ → Tape Bool " + cardinal(a)]
    for i in range(count):
        phase.append(f"phase-bits {cardinal(i)} = {word(i, a)}")
    default = "(suc " * count + "t" + ")" * count
    phase.append(f"phase-bits {default} = {word(0, a)}")
    hardware = []
    for key in range(1 << width):
        dst, alarm = cells.get(key, (0, 0))
        hardware.append(f"hardware {word(key, width)} = ({named(dst)}, {bit(alarm)})")
    serial = []
    for i, (pos, st, code, x, answer, dst) in enumerate(t.rules):
        serial.append(
            f"declared t{i} = (S.phase l p {cardinal(pos)}, {bit(st)}, {named(code)}, "
            f"{word(x, w)}, {bit(answer)}, {named(dst)})"
        )
    return {
        "phase": "\n".join(phase),
        "memory": by_state(
            "data-bits", "S.Code k → Tape Bool " + cardinal(b), [word(i, b) for i in range(t.states)]
        ),
        "hardware": "\n".join(hardware),
        "key": tape(
            [
                *(at("w", j) for j in range(w)),
                *(at("b", j) for j in range(b)),
                "st",
                *(at("a", j) for j in range(a)),
            ]
        ),
        "rules": "\n".join(f"    t{i} : Rule" for i in range(len(t.rules))),
        "declared": "\n".join(serial),
        "agreement": "\n".join(f"agrees t{i} = refl" for i in range(len(t.rules))),
    }


def certificate(plant, t, moves):
    rows, edges = _closure(plant, t, Budget())
    count = len(plant.inputs)
    expect(
        len(rows) <= 96 and len(rows) * (1 << count) <= 256,
        "Scheduled relation exceeds quotation limits",
    )
    indices = {(i, m): j for i, m, _, j in edges}
    expect(len(indices) == len(edges), "Ambiguous incidence")
    init, relation, checks = [], [], []
    for i, (age, flag, q, queue, data) in enumerate(rows):
        state = f"q{plant.states[q]}"
        if i < len(plant.states):
            init.append(f"initialize {state} = (r{i}, refl)")
        relation.append(
            f"item r{i} = ((S.phase l p {cardinal(age)}, {named(data)}, {bit(flag)}), "
            f"{state}, {word(queue, t.delay)})"
        )
        answer = "refl"
        if age < t.fill:
            reduced = "(le_of_suc-le-suc " * age + "live" + ")" * age
            answer = f"absurd (not-suc-le-zero {reduced})"
        for v in range(1 << count):
            dst = indices.get((i, moves.get((q, v))))
            proof = (
                "absurd (false≢true allowed)" if dst is None else f"(λ live. {answer}, (r{dst}, refl))"
            )
            checks.append(f"transitions r{i} {word(v, count)} allowed = {proof}")
    return {
        "indices": "\n".join(f"    r{i} : Index" for i in range(len(rows))),
        "relation": "\n".join(relation),
        "initialize": "\n".join(init),
        "transitions": "\n".join(checks),
    }


def minimum(plant, point, cuts):
    """Translate a matching bound on this exact purchase. Any included
    hidden-prefix variations must preserve every purchased observation.
    """
    t = point.tail
    for entry in cuts:
        if "packing" not in entry:
            continue
        raw = entry["packing"]
        cut, groups, pairs = memory(plant, t, raw)
        if (
            cut.need == point.states
            and set(cut.different).isdisjoint(point.offers)
            and len(groups[0][0]) <= 8
        ):
            break
    else:
        raise ValueError("Need a matching packing of depth at most eight for this purchase")

    def restore(mask):
        return tape(
            at("w", t.chosen.index(i)) if (mask >> i) & 1 else "false" for i in range(len(plant.ports))
        )

    def edge(index):
        q, _, _, _, v = plant.moves[index]
        return f"(q{plant.states[q]}, {word(v, len(plant.inputs))})"

    def edges(path):
        return "[" + ", ".join(map(edge, reversed(path))) + "]"

    span = len(groups[0][0])
    paths = []
    for i, group in enumerate(groups):
        for j, path in enumerate(group):
            q = plant.states[plant.moves[path[0]][0]]
            paths.append(
                f"abbrev h{i}-{j} : Prefix (S.armed plant) cut\n"
                f"h{i}-{j} = (q{q}, {edges(path)}, {legal(span)}, refl)"
            )

    def side(i, row):
        j, suffix = row
        past = groups[i][j]
        goal = plant.moves[(past + suffix)[-1 - t.delay]][2]
        return (
            f"h{i}-{j}",
            f"({edges(suffix[:-1])}, {edge(suffix[-1])}, {legal(span + len(suffix))})",
            goal,
        )

    count = len(groups)
    cases = [f"distinct {named(i, 'a')} {named(i, 'b')} = inl refl" for i in range(count)]
    for (i, j), (x, y) in zip(combinations(range(count), 2), pairs, strict=True):
        for a, b, left, right in ((i, j, x, y), (j, i, y, x)):
            l, u, hit = side(a, left)
            r, v, _ = side(b, right)
            different = "true≢false" if hit else "false≢true"
            cases.append(
                f"distinct {named(a, 'a')} {named(b, 'b')} = inr ({l}, {r}, "
                f"(refl, refl), (refl, refl), ({u}, {v}, refl, refl, {different}))"
            )
    end = "(inr " * count + "a" + ")" * count
    cases.extend([f"distinct {end} b = absurd a", f"distinct b {end} = absurd a"])
    return {
        "restore-groups": by_state(
            "restore",
            "Slots actions → Probe → Option Bus",
            [
                "λ w. some " + restore(m) if i in point.offers else "λ w. none"
                for i, m in enumerate(plant.groups)
            ],
        ),
        "restore-free": restore(plant.free),
        "restore-proof": by_state(
            "restored",
            "(i : Slots actions) (x : Move) → restore i (see x) ≡ (observe actions free group buy x).1 i",
            ["λ x. refl"] * len(plant.groups),
        ),
        "cut": cardinal(span),
        "flag": bit(int(raw.get("sticky", False))),
        "past": le(t.fill),
        "paths": "\n".join(paths),
        "histories": by_state(
            "history", "S.Code k → List Probe", [f"map see h{i}-0.1" for i in range(count)]
        ),
        "pairs": "\n".join(cases),
    }


def emit(plant, point, raw, cuts=None):
    t = point.tail
    phases, a, b = t._shape()
    expect(
        not plant.independent
        and len(plant.states) <= 8
        and len(plant.inputs) <= 3
        and len(plant.moves) <= 32
        and len(plant.ports) <= 8
        and len(plant.groups) <= 4,
        "Expected a small explicit control plant",
    )
    expect(
        phases <= 8 and t.states <= 4 and len(t.chosen) <= 3 and len(t.rules) <= 64,
        "Expected a small scheduled observer",
    )
    states = [f"q{number(x, 1 << len(plant.state_names))}" for x in plant.states]
    graph, moves = circuit(plant, states)
    sizes = {
        "seeds": len(plant.reset.graph.names),
        "registers": len(plant.state_names),
        "l": t.transient,
        "p": t.period - 1,
        "k": t.states - 1,
        "d": t.delay,
        "h": t.prior,
        "warm": t.fill,
        "inputs": len(plant.inputs),
        "width": len(plant.ports),
        "pins": len(t.chosen),
        "actions": len(plant.groups),
        "key-width": a + 1 + b + len(t.chosen),
    }
    fields = {
        "dimensions": "\n".join(f"abbrev {k} : ℕ\n{k} = {cardinal(v)}" for k, v in sizes.items()),
        "steady": le(t.fill),
        **graph,
        **observations(plant, point, states),
        **rules(t, raw),
        **certificate(plant, t, moves),
    }
    text = TEMPLATE.read_text()
    if cuts is not None:
        text += "\n" + TEMPLATE.with_name("Minimum.antt").read_text()
        fields.update(minimum(plant, point, cuts))
    for key, value in fields.items():
        marker = "@" + key + "@"
        expect(text.count(marker) == 1, f"Missing or duplicate quotation field {key}")
        text = text.replace(marker, value)
    expect("@" not in text and len(text.encode()) <= 160000, "Incomplete or oversized schedule terms")
    return text
