"""Cut the *emitted* reporter into finite NAND questions for native replay.

Yosys retains the ternary cells as hierarchy. Each stored bit must be a
positive-edge register on clk. Its D cone can use only clear and the
corresponding next-code bit. The insertion cones may read only the
preceding cell's oldest digit and the appropriate physical lane. Thus the
largest local data table has 243 * 3 rows, even at a 512-cycle delay.

The importer, structural checks, choice of cuts and coverage of the rows
are host responsibilities. Rattle checks the NAND computation on every row.
"""

from __future__ import annotations

import json
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import execute, tool
from .matrix import Matrix
from .obligations import Network
from .qualified_rtl import layout
from .spec import require

LOWER = """read_verilog -sv -noautowire monitor.sv
hierarchy -check -top ww_monitor
proc
opt_clean
check -assert
techmap
opt -fine -noff
dffunmap
simplemap
aigmap
opt_clean
check -assert
write_json reporter.json
"""


def _pack(words, widths):
    row = []
    require(len(words) == len(widths), "Missing cut value")
    for value, width in zip(words, widths, strict=True):
        require(0 <= value < 1 << width, "Cut value out of range")
        row.extend((value >> i) & 1 for i in range(width))
    return row


class _Module:
    def __init__(self, module, inputs, outputs):
        ports = module["ports"]
        self.p = {k: p["bits"] for k, p in ports.items()}
        for direction, expected in (("input", inputs), ("output", outputs)):
            require(
                {k: len(p["bits"]) for k, p in ports.items() if p["direction"] == direction}
                == expected,
                f"Unexpected {direction} on qualified monitor or trit cell",
            )
        require(
            set(ports) == inputs.keys() | outputs.keys()
            and all(not any(p.get(k) for k in ("offset", "upto", "signed")) for p in ports.values()),
            "Changed qualified port shape",
        )
        self.nets = module["netnames"]
        self.gates, self.d, self.slots = {}, {}, {}
        for name, cell in module["cells"].items():
            kind, c = cell["type"], cell["connections"]
            if kind in ("$_AND_", "$_NOT_"):
                self.gates[c["Y"][0]] = [c[k][0] for k in ("AB" if kind == "$_AND_" else "A")]
            elif kind == "$_DFF_P_" and "clk" in inputs and c["C"] == self.p["clk"]:
                self.d[c["Q"][0]] = c["D"][0]
            elif kind.startswith("ww_trit_") and "clk" in inputs:
                self.slots[name] = (kind, c)
            else:
                require(False, f"Unsupported qualified reporter cell {kind}")

    def table(self, label, given, expect, rules):
        """No input outside this named cut may affect any result bit."""
        widths = [len(bits) for bits in (*given.values(), *expect.values())]
        names = [
            f"{name}[{i}]"
            for group in (given, expect)
            for name, bits in group.items()
            for i in range(len(bits))
        ]
        net = Network(dict.fromkeys(names, 2))
        wires = [w for bits in given.values() for w in bits]
        require(
            len(set(wires)) == len(wires)
            and all(type(w) is int for w in wires)
            and len(set(names)) == len(names),
            "Aliased qualified cut inputs",
        )
        wire = {"0": 0, "1": 1, **{w: i for i, w in enumerate(wires, 2)}}

        def read(w):
            if w not in wire:
                require(w in self.gates, f"Unexpected dependency or unknown bit in {label}")
                args = [read(x) for x in self.gates[w]]
                wire[w] = net.inv(args[0]) if len(args) == 1 else net.land(*args)
            return wire[w]

        actual = [read(w) for bits in expect.values() for w in bits]
        diff = [net.xor(w, i) for i, w in enumerate(actual, len(wires) + 2)]
        root = net.inv(net.all(net.inv(d) for d in diff))
        rows = tuple(bytes([0, 1, *_pack(rule, widths)]) for rule in rules)
        return Matrix(label, tuple(net.inputs), tuple(net.gates), root, rows)

    def state(self, name, width):
        if not width:
            return []
        bits = self.nets.get(name, {}).get("bits", [])
        require(len(bits) == width and all(w in self.d for w in bits), f"Expected {name} registers")
        return bits


def _cell(module, length):
    count = 3**length
    w = (count - 1).bit_length()
    m = _Module(module, {"q": w, "inserted": 2}, {"next_code": w, "oldest": 2})
    return m.table(
        f"Drop oldest and push one digit in a {length}-trit cell",
        {"q": m.p["q"], "inserted": m.p["inserted"]},
        {"next_code": m.p["next_code"], "oldest": m.p["oldest"]},
        (
            (q, d, (3 * q + d) % count, (3 * q + d) // count)
            for q, d in product(range(count), range(3))
        ),
    )


def _assembly(module, rtl, blocks):
    n = len(rtl.ages)
    m = _Module(
        module,
        {"clk": 1, "clear": 1, "probe": n, "present": n},
        {"valid": 1, "known": 1, "alarm": 1, "sticky": 1},
    )
    p, d = m.p, m.d
    stats = rtl.stats()
    phase = m.state("phase", stats["phase_bits"])
    history = m.state("history", stats["data_bits"])
    regs = [*phase, *history, *p["sticky"]]
    require(len(regs) == len(d) and set(regs) == d.keys(), "Wrong qualified register set")
    require(len(m.slots) == len(blocks), "Wrong trit cell count")
    yield m.table(
        "Sampled clear, warmup and first due clock",
        {"clear": p["clear"], "phase": phase},
        {"valid": p["valid"], "next_phase": [d[w] for w in phase]},
        (
            (c, q, not c and q == rtl.fill, 0 if c else min(q + 1, rtl.fill))
            for c in range(2)
            for q in range(1 << len(phase) if c else rtl.fill + 1)
        ),
    )

    # No block crosses a physical observation or the deadline. Check this
    # independently of the choice of block sizes made by the emitter.
    lanes = {a: i for i, a in enumerate(rtl.ages)}
    require(
        set(lanes) <= {a for a, _ in blocks} | {rtl.delay}
        and [t for a, k in blocks for t in range(a, a + k)] == list(range(min(lanes), rtl.delay)),
        "Uncovered observation or pending event",
    )
    previous, offset = [], 0
    for age, length in [*blocks, (rtl.delay, 0)]:
        if length:
            name = f"slot_{age}"
            require(name in m.slots, "Missing trit cell")
            kind, conn = m.slots[name]
            width = (3**length - 1).bit_length()
            require(
                kind == f"ww_trit_{length}"
                and conn["q"] == history[offset : offset + width]
                and len(conn["oldest"]) == len(conn["inserted"]) == 2
                and len(conn["next_code"]) == width,
                "Changed trit block or register order",
            )
            offset += width
            for q, value in zip(conn["q"], conn["next_code"], strict=True):
                yield m.table(
                    "Clear or store a code bit",
                    {"clear": p["clear"], "code": [value]},
                    {"next_q": [d[q]]},
                    ((c, x, 0 if c else x) for c, x in product(range(2), repeat=2)),
                )
            inserted = conn["inserted"]
        else:
            inserted = m.nets[f"at_{age}"]["bits"] if age in lanes else previous

        if age in lanes:
            j = lanes[age]
            yield m.table(
                "Overwrite with a marked reading" if previous else "Mark the first reading",
                {"received": previous, "probe": [p["probe"][j]], "present": [p["present"][j]]},
                {"inserted": inserted},
                (
                    (x, b, v, 1 + b if v else x)
                    for x, b, v in product(range(3 if previous else 1), range(2), range(2))
                ),
            )
        else:
            require(previous == inserted, "Broken ternary delay chain")
        previous = conn["oldest"] if length else inserted
    require(offset == len(history), "Unexpected spare history bits")
    yield m.table(
        "Interpret the due digit and latch only reported alarms",
        {"clear": p["clear"], "valid": p["valid"], "due": previous, "sticky": p["sticky"]},
        {"known": p["known"], "alarm": p["alarm"], "next_sticky": [d[p["sticky"][0]]]},
        (
            (
                c,
                ready,
                x,
                held,
                ready and x != 0,
                ready and x == 2,
                not c and (held or (ready and x == 2)),
            )
            # On a sampled clear even an uninitialized or spare two-bit
            # code must suppress known and alarm and reset sticky.
            for c, ready, x, held in product(range(2), range(2), range(4), range(2))
            if not (c and ready) and (c or x != 3)
        ),
    )


def questions(rtl, text, timeout):
    """Only call with regenerated RTL. Never consume a bundle's script or source."""
    blocks = layout(rtl.ages, rtl.delay, rtl.block)
    lengths = sorted({n for _, n in blocks})
    with TemporaryDirectory(prefix="ww-cuts-") as tmp:
        job = Path(tmp)
        (job / "monitor.sv").write_text(text)
        execute([tool("yosys"), "-Q", "-p", LOWER], cwd=job, timeout=timeout)
        modules = json.loads((job / "reporter.json").read_bytes())["modules"]
    require(
        set(modules) == {"ww_monitor", *(f"ww_trit_{n}" for n in lengths)},
        "Unexpected qualified reporter hierarchy",
    )
    # Identical NAND questions need only one native replay. Each instance
    # is still imported, including all Q, D and physical cut connections.
    return [
        *(_cell(modules[f"ww_trit_{n}"], n) for n in lengths),
        *dict.fromkeys(_assembly(modules["ww_monitor"], rtl, blocks)),
    ]
