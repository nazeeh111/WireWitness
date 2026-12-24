"""Quote an AXI-Lite write observer and its six-prefix lower bound."""

from __future__ import annotations

from collections import defaultdict, deque
from itertools import combinations, product
from pathlib import Path

from residual_terms import at, by_state, dag, named, number, tape, word
from scan_terms import bit, bits, expect

BASE = Path(__file__).resolve().parents[1] / "theory/access"
WIDTHS = {"s_axil_awaddr": 32, "s_axil_awprot": 3, "s_axil_wdata": 32, "s_axil_wstrb": 4}
PINS = ("reg_wr_en", "s_axil_awready", "s_axil_wready")
EXTRA = ("s_axil_awvalid", "s_axil_bready", "s_axil_bvalid", "s_axil_wvalid")
DRIVES = ("reg_wr_ack", "reg_wr_wait", "s_axil_awvalid", "s_axil_bready", "s_axil_wvalid")


def project(value, indices):
    return sum(((value >> bit) & 1) << j for j, bit in enumerate(indices))


def coordinates(values, names):
    expect(len(values) == len(set(values)), "Repeated label")
    return tuple(values.index(key) for key in names)


def constructors(kind, prefix, size):
    names = " ".join(f"{prefix}{i}" for i in range(size))
    return f"pub data {kind} : Type 0 where\n    {names} : {kind}"


def cases(name, signature, labels, values):
    return "\n".join(
        [f"abbrev pub {name} : {signature}"]
        + [f"{name} {label} = {value}" for label, value in zip(labels, values, strict=True)]
    )


def bits_as_tuple(code, n):
    return tuple((code >> i) & 1 for i in range(n))


class Plant:
    """Every supplied move is quoted. Equal projections share one step proof."""

    def __init__(self, model):
        p = model["plant"]
        rows = p["domain"]["rows"]
        expect(len(rows) == 17 and len(p["moves"]) == 208, "Expected the AXI-Lite control table")
        self.states = [number(r["state"], 64) for r in rows]
        self.reset = [r["parent"] is None for r in rows]
        expect(len(set(self.states)) == len(rows), "Duplicate controller state")
        self.index = {value: i for i, value in enumerate(self.states)}
        labels = model["menu"]["signals"]
        payload = {f"{name}[{i}]" for name, width in WIDTHS.items() for i in range(width)}
        expect(
            set(labels) == payload | set(PINS + EXTRA)
            and set(p["inputs"]) == {"in:0:" + s for s in payload | set(DRIVES)},
            "Wrong AXI-Lite controls or payload layout",
        )
        pins = coordinates(labels, PINS)
        extras = coordinates(labels, EXTRA)
        drives = coordinates(p["inputs"], tuple("in:0:" + name for name in DRIVES))
        mask = sum(1 << k for k in (*pins, *extras))
        expect(
            len(labels) == 78
            and len(p["inputs"]) == 76
            and p["independent"] == ((1 << 78) - 1) ^ mask,
            "Unexpected payload projection",
        )
        input_mask = sum(1 << j for j in drives)
        self.modes = []
        self.rows = []
        self.drivers = {}
        for q, bus, event, after, drive in p["moves"]:
            number(bus, 1 << 78)
            number(drive, 1 << 76)
            number(q, 17)
            number(after, 17)
            number(event, 2)
            expect(
                not (bus & p["independent"]) and (drive & input_mask) == drive,
                "Noncanonical independent word",
            )
            tup = (q, after, project(bus, pins), event)
            if tup not in self.modes:
                self.modes.append(tup)
            self.rows.append((self.modes.index(tup), project(bus, extras), project(drive, drives)))
            self.drivers.setdefault((q, after, project(bus, extras)), len(self.rows) - 1)

    def table(self):
        return "\n\n".join(
            [
                constructors("State", "s-", 17),
                constructors("Mode", "m-", len(self.modes)),
                constructors("Row", "r-", len(self.rows)),
                cases(
                    "image",
                    "State → Registers",
                    (f"s-{i}" for i in range(17)),
                    (bits(q, 6) for q in self.states),
                ),
                cases(
                    "begins",
                    "State → Bool",
                    (f"s-{i}" for i in range(17)),
                    (bit(int(v)) for v in self.reset),
                ),
                cases(
                    "mode",
                    "Mode → State × State × Word × Bool",
                    (f"m-{i}" for i in range(len(self.modes))),
                    (f"(s-{a}, s-{b}, {word(w, 3)}, {bit(hit)})" for a, b, w, hit in self.modes),
                ),
                cases(
                    "row",
                    "Row → Mode × (Bool × Bool × Bool × Bool) × Drive",
                    (f"r-{i}" for i in range(len(self.rows))),
                    (f"(m-{m}, {bits(side, 4)}, {bits(d, 5)})" for m, side, d in self.rows),
                ),
            ]
        )

    def drive_row(self, q, d):
        """Untrusted proposal. Each result is checked against the DUT equations."""
        b, enable, low, high, a, w = bits_as_tuple(self.states[q], 6)
        ack, wait, aw, ready, data = bits_as_tuple(d, 5)
        t = low + 2 * high
        close = enable and (ack or not t)
        write = aw if not a else not close
        payload = data if not w else not close
        answer = close or (b and not ready)
        active = write and payload and not answer
        timer = t - 1 if enable and not wait and t else (t if a else 3)
        dest = answer + 2 * active + 4 * timer + 16 * write + 32 * payload
        key = q, self.index[dest], aw + 2 * ready + 4 * b + 8 * data
        return self.drivers[key]

    def drives(self):
        items = [
            """-- The whole projected transition table compared in both directions to the
-- independently stated controller. Payload is arbitrary at every sample.
abbrev pub body : Row → Side
body i = ((mode (row i).0).2, (row i).1)
abbrev pub drives : State → Drive → Row → Type 0
drives s u i =
    let m = mode (row i).0 in
    (m.0 ≡ s) × (outputs-dut (image s) u ≡ body i) ×
    (advance-dut (image s) u ≡ image m.1) ×\n    (advance-dut (image s) u ≡ intended (image s) u) ×\n    (outputs-dut (image s) u ≡ now (image s) u)
pub realized : (i : Row) →
    drives (mode (row i).0).0 (row i).2 i × (trigger (body i) ≡ (mode (row i).0).3)"""
        ]
        items.extend(
            f"realized r-{i} = ((refl, refl, refl, refl, refl), refl)" for i in range(len(self.rows))
        )
        items.append("pub complete : (s : State) (u : Drive) → (i : Row) × drives s u i")
        for q, d in product(range(17), range(32)):
            items.append(
                f"complete s-{q} {bits(d, 5)} = (r-{self.drive_row(q, d)}, (refl, refl, refl, refl, refl))"
            )
        return "\n".join(items)


def emit(model, monitor, rtl, module):
    p = Plant(model)
    slots = {
        "table": p.table(),
        "modes": "\n".join(f"mode-law m-{n} = (refl, refl, refl, refl)" for n in range(len(p.modes))),
        "drives": p.drives(),
        "timer": reset_terms(p),
        "witnesses": witnesses(p, model["access"]),
    }
    slots["gates"] = controls(module, model)
    slots.update(machine(p, model["memory"], model["access"]))
    import residual_rtl_terms as hardware

    slots.update(
        logic=hardware.parse(rtl, monitor["pins"], 4, 6, 3, 4),
        wired="\n".join(
            f"wired {tape(v[:3], '_')} {tape(v[3:], '_')} = refl"
            for v in product(("false", "true"), repeat=6)
        ),
        fill=hardware.counter(4, 3),
    )
    source = "\n".join(
        (BASE / name).read_text() for name in ("Write.antt", "WriteRTL.antt", "WriteFamily.antt")
    )
    for name, value in slots.items():
        marker = "-- @" + name
        expect(source.count(marker) == 1, "Missing proof slot")
        source = source.replace(marker, value)
    return source


def reset_terms(p):
    lines = [
        "timer : (l h : Bool) → (s : State) × (begins s ≡ true) ×",
        "    ((false, false, l, h, false, false) ≡ image s)",
        *(f"timer {bit(j & 1)} {bit(j >> 1)} = (s-{p.index[j * 4]}, refl, refl)" for j in range(4)),
        "pub reset-image : (s : State) → begins s ≡ true →",
        "    (v : Registers) × (u : Drive) × (reset-dut v u ≡ image s)",
    ]
    for i, state in enumerate(p.states):
        # Keep the old timer by clearing enable and setting AW_VALID.
        pre = bits(16 | (state & 12), 6)
        value = f"({pre}, {bits(0, 5)}, refl)" if p.reset[i] else "absurd (false≢true ok)"
        lines.append(f"reset-image s-{i} ok = {value}")
    return "\n".join(lines)


def path(indices):
    return "(" + "".join(f"witness r-{number(i, 208)} ∷ " for i in reversed(indices)) + "[])"


def legal(n):
    return "(" * n + "refl" + ", refl, refl)" * n


def quiet():
    q = "tt"
    for j in range(6):
        short = "(le_of_suc-le-suc " * j + "h" + ")" * j
        evidence = f"absurd (not-suc-le-zero {short})" if j < 4 else "refl"
        q = f"({q}, λ h. {evidence})"
    return q


def witnesses(p, record):
    prefixes = record["prefixes"]
    pairs = record["pairs"]
    expect(
        len(prefixes) == 6 and len(pairs) == 15 and all(len(seq) == 6 for seq in prefixes),
        "Expected six fixed prefixes of length six",
    )
    nodes = []
    for xs in prefixes:
        edges = path(xs)
        start = p.modes[p.rows[xs[0]][0]][0]
        nodes.append(f"(s-{start}, {edges}, {legal(len(xs))}, refl)")
    terms = [by_state("runs", "Slots six → Prefix reset six", nodes)]
    off = by_state(
        "silent",
        "(i : Slots six) → Clear reset target four four (le_refl four) seen (runs i).1",
        [quiet()] * 6,
        True,
    )
    terms.append("mod _ {W : Type 0} (seen : Edge → W) where\n    " + off.replace("\n", "\n    "))
    terms.append("""distinct : (i j : Slots six) → (i ≡ j) ⊎
    Split reset target four six wait menu (runs i) (runs j)""")
    for i in range(6):
        terms.append(f"distinct {named(i, 'p')} {named(i, 'q')} = inl refl")
    for (i, j), (u, v) in zip(combinations(range(6), 2), pairs, strict=True):
        expect(
            0 < len(u) == len(v) <= 4, "Expected suffix paths of equal positive length through four"
        )

        def extension(steps):
            return f"({path(steps[:-1])}, witness r-{number(steps[-1], 208)}, {legal(6 + len(steps))})"

        def target(a, b):
            return p.modes[p.rows[(prefixes[a] + b)[-5]][0]][3]

        for a, b, left, right in ((i, j, u, v), (j, i, v, u)):
            proof = "true≢false" if target(a, left) else "false≢true"
            terms.append(
                f"distinct {named(a, 'p')} {named(b, 'q')} = inr\n"
                f"    ({extension(left)},\n     {extension(right)}, refl, refl, {proof})"
            )
    end = "(inr " * 6 + "h" + ")" * 6
    terms.extend([f"distinct {end} j = absurd h", f"distinct i {end} = absurd h"])
    return "\n".join(terms)


def pending(p, memory):
    """Propose four pending bits for each represented original code and state."""

    def next_code(c, w):
        h = memory["roots"][c]
        while h >= 0:
            pin, lo, hi = memory["step"][h]
            h = hi if w >> pin & 1 else lo
        return (~h) // 2

    graph = defaultdict(list)
    for i, j, w, b in p.modes:
        graph[i].append((j, w, b))
    queue = {(s, memory["initial"]): 0 for s in range(17)}
    todo = deque(queue)
    while todo:
        s, c = todo.popleft()
        for j, w, b in graph[s]:
            key = j, next_code(c, w)
            if key not in queue:
                queue[key] = (queue[s, c] >> 1) | (b << 3)
                todo.append(key)
    return queue


def machine(p, memory, proof):
    expect(len(memory["roots"]) == 10, "Expected the ten-code write function")
    initial = number(memory["initial"], 10)
    nodes, values = dag(
        memory["step"],
        memory["roots"],
        {j: at("x", j) for j in range(3)},
        [f"({bit(i & 1)}, c-{i >> 1})" for i in range(20)],
        "node",
        "x",
        "Word → Bool × Code",
    )
    labels = [f"c-{i}" for i in range(10)]
    reductions = [number(x, 10) for x in proof["reduce"]]
    live = [number(x, 1 << 10) for x in proof["invariant"]]
    expect(
        len(live) == 17 and len(reductions) == 10 and len(set(reductions)) == 6,
        "Unexpected code masks",
    )
    representatives = sorted(set(reductions))
    keys = list(product(range(17), range(10)))
    names = [f"s-{s} c-{c}" for s, c in keys]
    history = pending(p, memory)
    terms = [
        constructors("Code", "c-", 10),
        nodes,
        cases("move", "Code → Word → Bool × Code", labels, ["λ x. " + x for x in values]),
        f"""abbrev pub original : Mealy Code Word
original = record {{
    initial = c-{initial};
    output = λ q x. (move q x).0;
    update = λ q x. (move q x).1
}}""",
        cases(
            "pack", "Code → Slots six", labels, [named(representatives.index(c)) for c in reductions]
        ),
        by_state("choose", "Slots six → Code", [f"c-{c}" for c in representatives]),
        cases("included", "State → Code → Bool", names, [bit(live[s] >> c & 1) for s, c in keys]),
        cases("buffer", "State → Code → Queue", names, [bits(history.get(k, 0), 4) for k in keys]),
    ]
    induction = ["seed : (s : State) → Live s original.initial × (buffer s original.initial ≡ blank)"]
    induction.extend(f"seed s-{i} = (refl, refl)" for i in range(17))
    induction.append("pub step : (m : Mode) (c : Code) → Live (mode m).0 c → Step m c")
    for i, (s, _, _, _) in enumerate(p.modes):
        for c in range(10):
            result = (
                "(refl, refl, refl, (refl, refl))" if live[s] >> c & 1 else "absurd (false≢true ok)"
            )
            induction.append(f"step m-{i} c-{c} ok = {result}")
    return {"machine": "\n\n".join(terms), "induction": "\n".join(induction)}


def controls(module, model):
    """Read the complete supported fan-in of the taps, event ports and six DFF inputs."""
    ports = module["ports"]
    names = module["netnames"]
    required = {"clk": 1, "rst": 1, **dict.fromkeys(DRIVES, 1), **WIDTHS}
    inputs = {k: port["bits"] for k, port in ports.items() if port["direction"] == "input"}
    expect({k: len(v) for k, v in inputs.items()} == required, "Unexpected controller inputs")
    driven = set()
    for vector in inputs.values():
        for wire in vector:
            expect(type(wire) is int and wire >= 2 and wire not in driven, "Aliased controller input")
            driven.add(wire)

    def pins(name):
        wires = ports[name]["bits"]
        expect(
            len(wires) == 1 and ports[name]["direction"] == ("input" if name in inputs else "output"),
            "Bad port direction or width",
        )
        return wires[0]

    for i, label in enumerate(sorted((*EXTRA, "s_axil_awready", "s_axil_wready"))):
        expect(pins(f"ww_raw_{i}") == pins(label), "Aliased event input")
    state = ports["ww_domain"]["bits"]
    expect(
        len(state) == 6
        and state == model["plant"]["domain"]["registers"]
        and state
        == [
            pins("s_axil_bvalid"),
            pins("reg_wr_en"),
            *names["timeout_count_reg"]["bits"],
            *names["s_axil_awvalid_reg"]["bits"],
            *names["s_axil_wvalid_reg"]["bits"],
        ],
        "Unexpected control state layout",
    )
    taps = [pins(label) for label in PINS]
    expect(ports["ww_taps"] == {"bits": taps, "direction": "output"}, "Unexpected tap order")
    expect(ports["ww_domain"]["direction"] == "output", "Unexpected domain direction")
    gates = {}
    regs = {}
    kinds = {
        "$_DFF_P_": "CDQ",
        "$_MUX_": "ABSY",
        "$_NOT_": "AY",
        "$_AND_": "ABY",
        "$_OR_": "ABY",
        "$_XOR_": "ABY",
    }
    expect(len(module["cells"]) <= 512, "Oversized control netlist")
    for cell in module["cells"].values():
        name = cell["type"]
        expect(name in kinds and not cell["parameters"], "Unsupported control cell")
        keys = kinds[name]
        dst = keys[-1]
        con = cell["connections"]
        directions = {k: ("output" if k == dst else "input") for k in keys}
        expect(
            cell["port_directions"] == directions and con.keys() == directions.keys(),
            "Unexpected cell interface",
        )
        expect(
            all(
                isinstance(v, list)
                and len(v) == 1
                and (v[0] in ("0", "1") or type(v[0]) is int and v[0] >= 2)
                for v in con.values()
            ),
            "Nonbinary or multibit cell connection",
        )
        wire = con[dst][0]
        expect(type(wire) is int and wire not in driven, "Multiple drivers in control netlist")
        driven.add(wire)
        if dst == "Q":
            expect(con["C"] == inputs["clk"], "Wrong active clock")
            regs[wire] = con["D"][0]
        else:
            gates[wire] = (name, [con[k][0] for k in keys[:-1]])

    values = {"0": "false", "1": "true", pins("rst"): "rst"}
    values.update({q: f"v.{j}" for j, q in enumerate(state)})
    values.update({pins(name): f"u.{j}" for j, name in enumerate(DRIVES)})
    expect(len(values) == 14 and all(q in regs for q in state), "Missing or aliased control registers")
    seen = set()
    lines = ["abbrev pub gates : Registers → Drive → Bool → Registers × Side", "gates v u rst ="]

    def visit(wire):
        if wire in values:
            return values[wire]
        expect(wire in gates and wire not in seen, "Unbound wire or cycle in control fan-in")
        seen.add(wire)
        op, src = gates[wire]
        args = [visit(x) for x in src]
        if op == "$_NOT_":
            rhs = f"not {args[0]}"
        elif op == "$_MUX_":
            rhs = f"cond {args[2]} {args[1]} {args[0]}"
        elif op == "$_XOR_":
            rhs = f"not (beq {args[0]} {args[1]})"
        else:
            symbol = {"$_AND_": "&&", "$_OR_": "||"}[op]
            rhs = f"{args[0]} {symbol} {args[1]}"
        dest = f"wire-{len(lines) - 2}"
        lines.append(f"    let {dest} = {rhs} in")
        values[wire] = dest
        return dest

    after = ", ".join(visit(regs[q]) for q in state)
    exposed = tape(visit(wire) for wire in taps)
    hidden = ", ".join(visit(pins(name)) for name in EXTRA)
    lines.append(f"    (({after}), ({exposed}, ({hidden})))")
    return "\n".join(lines)
