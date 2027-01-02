"""Differential check of guarded updates over 2,000 seeded Boolean circuits.

The two X positions are independent inputs. Every accepted output must
agree with the direct truth table for every choice of the initial Q,
enable, address, data, and both completions. Any rejection with only one
possible result per ordinary assignment is conservative.
"""

import random
from collections import Counter
from itertools import product
from types import SimpleNamespace

from wirewitness.logic import bit
from wirewitness.rtl import Circuit, _Unknown

SEED = 731944
PRIMS = {
    "$_NOT_": "A",
    "$_BUF_": "A",
    "$_AND_": "AB",
    "$_OR_": "AB",
    "$_XOR_": "AB",
    "$_XNOR_": "AB",
    "$_NAND_": "AB",
    "$_NOR_": "AB",
    "$_ANDNOT_": "AB",
    "$_ORNOT_": "AB",
    "$_MUX_": "ABS",
    "$_NMUX_": "ABS",
}
ports = {k: {"direction": "input", "bits": [j]} for j, k in enumerate(("clk", "enable", "a", "d"), 2)}
spec = SimpleNamespace(clock="clk", reset=None, top="dut", start="any")
all_ops = list(PRIMS)


def check(condition, problem):
    if not condition:
        raise ValueError(problem)


def op(k, v):
    if k == "$_NOT_":
        return not v[0]
    if k == "$_BUF_":
        return v[0]
    if k == "$_MUX_":
        return v[1] if v[2] else v[0]
    if k == "$_NMUX_":
        return not (v[1] if v[2] else v[0])
    a, b = v
    return {
        "$_AND_": a & b,
        "$_OR_": a | b,
        "$_XOR_": a ^ b,
        "$_XNOR_": a == b,
        "$_ANDNOT_": a and not b,
        "$_ORNOT_": a or not b,
        "$_NAND_": not (a and b),
        "$_NOR_": not (a or b),
    }[k]


def classify(r, n):
    nodes = {}
    cells = {"q": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [15], "Q": [6]}}}

    def add(idx, kind, *parents):
        nodes[idx] = (kind, parents)
        cells[str(idx)] = {
            "type": kind,
            "connections": {
                k: [value] for k, value in zip(PRIMS[kind] + "Y", parents + (idx,), strict=True)
            },
        }

    # Enable 3 masks an address on 4 and a payload on 5. The register
    # on 6 feeds the low arm of the final mux.
    add(7, "$_MUX_", "x", 4, 3)
    add(8, "$_MUX_", "x", 5, 3)
    for j in range(9, 14):
        k = r.choice(all_ops)
        add(j, k, *(r.choice(list(range(3, j)) + ["0", "1"]) for _ in PRIMS[k]))
    add(
        14,
        r.choice(["$_AND_", "$_OR_", "$_ANDNOT_", "$_NAND_", "$_NOR_"]),
        r.choice([7, 8, 9, 10, 11, 12, 13]),
        r.choice([3, 3, 3, 4, 5]),
    )
    add(15, "$_MUX_", 6, r.choice([7, 8, 9, 10, 11, 12, 13]), 14)
    mod = {"cells": cells, "netnames": ports, "ports": ports}
    c = Circuit({"modules": {"dut": mod}}, spec, masked_writes=True)
    try:
        out = c.read(6, 1)
    except _Unknown:
        out = None
    independent = True
    for s, a, d, q in product((False, True), repeat=4):
        if out is not None:
            val = bit(c.graph.evaluate({"in:0:enable": s, "in:0:a": a, "in:0:d": d, "q:6": q}), out)
        choices = set()
        for x, y in product((False, True), repeat=2):
            data = {3: s, 4: a, 5: d, 6: q, "0": False, "1": True}
            for j, (k, args) in nodes.items():
                data["x"] = x if j == 7 else y
                data[j] = op(k, [data[i] for i in args])
            if out is not None:
                check(val == data[15], (n, s, a, d, q, x, y, nodes))
            choices.add(data[15])
        if len(choices) > 1:
            independent = False
            break
    if out is not None:
        return "masked" if c.writes else "ordinary"
    return "conservative" if independent else "live-X"


def main():
    rng = random.Random(SEED)
    counts = Counter(classify(rng, n) for n in range(2000))
    print(f"seed {SEED}", dict(sorted(counts.items())))
    check(
        counts == {"live-X": 1170, "conservative": 94, "ordinary": 429, "masked": 307},
        "Acceptance boundary changed, examine the new classifications",
    )


if __name__ == "__main__":
    main()
