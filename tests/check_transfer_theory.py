"""Finite diagnostics against the production transfer generator.

The mathematical claims are proved in AnTT. These tests independently
exercise packaging and support discovery on a small exhaustive domain.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
from itertools import product
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness import scan_transfer


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tiny(module):
    plant = SimpleNamespace(ports=(0,), states=(0,), moves=[(0, 0, 0, 0, 0)])
    # The first quotation covers the original universal layout.
    tables = module.Transfers(plant, factor=False)
    tables._cubes = {}
    for k, o, a in ((0, 0, 1), (1, 0, 1), (1, 1, 1), (1, 0, 0), (0, 1, 1)):
        assert tables.checked("post", k, o, a) == (int(a and not (k and o)), 0)
    lib = (ROOT / "theory/transfer/Lib.antt").read_text()
    gates = ast.literal_eval(re.search(r"post-net kind = (\[.*?\])", lib, re.DOTALL)[1])
    root = int(re.search(r"post-root kind = (\d+)", lib)[1])
    compact = re.search(r"compact = \[(.*?)\]", lib, re.DOTALL)[1]
    quoted = []
    for item in compact.split(","):
        args = re.findall(r"any|true|false", item)
        assert len(args) == 4
        quoted.append([0, 1, *[{"any": 2, "true": 1, "false": 0}[a] for a in args], 0])
    assert len(quoted) == 4 and quoted == [p.seeds for p in tables.problems]
    assert all(p.gates == gates and p.root == root for p in tables.problems)
    for k, o, a, x, y in product(range(2), repeat=5):
        possible = 0
        for i, seed in enumerate(quoted):
            same_inputs = all(u in (2, v) for u, v in zip(seed[2:5], (k, o, a), strict=True))
            if same_inputs and seed[5:] == [x, y]:
                possible |= 1 << i
        candidates = tables._cubes.get(("post", (x, y)), 0)
        for field, bit in zip(tables._columns["post"], (k, o, a), strict=True):
            candidates &= field[0][bit]
        assert candidates == possible
        assert tables._covered("post", (k, o, a), (x, y)) == bool(possible)
        assert tables._covered("pre", (k, o, a), (x, y)) is False
        assert bool(possible) == ((x, y) == (int(a and not (k and o)), 0))
    print(
        "Quoted graph, root and four rail vectors match. 32 answer queries and wrong-kind checks pass."
    )


def masks(module):
    path = ROOT / "docs/evidence/axis_scan/refill/scan.json"
    moves = json.loads(path.read_text())["plant"]["moves"]
    assert len(moves) == 16
    t = module.Transfers(SimpleNamespace(ports=range(4), states=range(4), moves=moves))
    positives = negatives = 0
    for kind in ("pre", "post"):
        oriented = [(d, w, e, s) if kind == "pre" else (s, w, e, d) for s, w, e, d, _ in moves]
        grouped = {
            (e, d): [(s, w) for s, w, b, r in oriented if b == e and r == d]
            for e in range(2)
            for d in range(4)
        }
        for k, o, a in product(range(16), repeat=3):
            result = t.evaluate(kind, k, o, a)
            kp, op, states = t._support(kind, (k, o, a), result)
            zero, reject = kp & ~k, kp & k
            assert op == ((15 ^ zero if any(result) else 0) | reject)
            for (e, d), rows in grouped.items():
                bit = (result[e] >> d) & 1
                assert bool(bit) == any(a >> s & 1 and not ((w ^ o) & k) for s, w in rows)
                if bit:
                    positives += 1
                    assert any((states & a) >> s & 1 and not ((w ^ o) & ~zero) for s, w in rows)
                else:
                    negatives += 1
                    assert all((states & ~a) >> s & 1 or (w ^ o) & reject for s, w in rows)
    print("AXI pre/post supports", digest(path), positives, "positive and", negatives, "negative bits")
    for front, a, b in product(range(16), repeat=3):
        result = t.evaluate("overlap", front, a, b)
        assert result == (int(bool(front & a)), int(bool(front & b)))
        fp, ap, bp = t._support("overlap", (front, a, b), result)
        u, v = (ap if result[0] else a), (bp if result[1] else b)
        assert fp == u | v
        for known, side, mask, value in zip((ap, bp), (a, b), (u, v), result, strict=True):
            if value:
                assert known == mask and (front & side & mask)
            else:
                assert known & 15 == 15 and not (front & side) and not (side & ~mask)
    print("All 4,096 four-state overlap questions pass both support tests.")


if __name__ == "__main__":
    tiny(scan_transfer)
    masks(scan_transfer)
