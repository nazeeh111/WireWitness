"""Specialize a window detector to the legal observation language.

The original detector and its universal obligations stay in the bundle.
The physical table implements representatives on a product invariant.
"""

from __future__ import annotations

from .common import Limit
from .obligations import Network
from .residual import _bits, _read, _select
from .spec import integer


class Dense:
    def __init__(self, memory, packing):
        self.packing = packing
        self.bits = packing.bits
        self.initial = packing.initial
        rows = memory.record["step"]
        roots = [memory.record["roots"][i] for i in packing.representatives]
        todo = roots.copy()
        used = set()
        while todo:
            i = todo.pop()
            if i >= 0 and i not in used:
                used.add(i)
                todo.extend(rows[i][1:])

        # Each terminal carries one answer and the original next code.
        # Share equal subgraphs after folding the new terminal codes.
        nodes, index, renamed = [], {}, {}

        def move(ref):
            if ref >= 0:
                return renamed[ref]
            reply = ~ref
            return ~((packing.encode[reply >> 1] << 1) | (reply & 1))

        for i in sorted(used):
            pin, lo, hi = rows[i]
            lo, hi = move(lo), move(hi)
            if lo == hi:
                renamed[i] = lo
                continue
            key = (pin, lo, hi)
            if key not in index:
                index[key] = len(nodes)
                nodes.append(key)
            renamed[i] = index[key]
        self.record = {"step": nodes, "roots": [move(r) for r in roots]}

    def problem(self, memory):
        """Match representatives, including spare codes, on every probe word."""
        if self.bits + memory.width > 512:
            raise Limit("More than 512 free inputs to the legal encoding proof")
        names = [
            *(f"code:{i}" for i in range(self.bits)),
            *(f"probe:{j}" for j in range(memory.width)),
        ]
        n = Network(dict.fromkeys(names, 2))
        bus = [n.wire[k] for k in names]
        code, word = bus[: self.bits], bus[self.bits :]
        p = self.packing
        total = _read(n, memory.record["step"], memory.record["roots"], word, memory.bits + 1)
        hit, *raw = _select(n, code, [total[r] for r in p.representatives])
        dense = [_bits(i, self.bits) for i in p.encode]
        packed = _select(n, raw, dense)
        integer(self.initial, "physical reset code", 0, len(p.representatives) - 1)
        reset = _select(n, _bits(memory.initial, memory.bits), dense)
        reset_ok = n.matches(reset[::-1], self.initial)
        machine = _read(n, self.record["step"], self.record["roots"], word, self.bits + 1)
        actual = _select(n, code, machine)
        equal = n.all(n.inv(n.xor(a, b)) for a, b in zip([hit, *packed], actual, strict=True))
        return n.problem(
            "Dense reset and representative transition on every binary word", n.nand(reset_ok, equal)
        )


def lookup(name, value, width, target, rows):
    """A total SV lookup. Spare codes follow dense state zero."""
    return [
        f"    reg [{target - 1}:0] {name};",
        "    always @* begin",
        f"        case ({value})",
        *(f"            {width}'d{i}: {name} = {target}'d{r};" for i, r in enumerate(rows)),
        f"            default: {name} = {target}'d{rows[0]};",
        "        endcase",
        "    end",
    ]
