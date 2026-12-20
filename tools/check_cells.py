#!/usr/bin/env python3
"""Check Icarus cell observations and WireWitness's lifted tables against AnTT expressions."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path
from types import SimpleNamespace

from check_quote import recheck
from deps import REVISION, ROOT, check_source

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.definedness import GateGraph, lift
from wirewitness.logic import FALSE, TRUE, bit
from wirewitness.rtl import PRIMS, Circuit

THEORY = ROOT / "theory/rails/Lib.antt"
CELLS = {
    f"$_{name}_": pins
    for pins, names in [
        ("A", "BUF NOT"),
        ("AB", "AND OR XOR XNOR NAND NOR ANDNOT ORNOT"),
        ("ABS", "MUX NMUX"),
    ]
    for name in names.split()
}
BITS = {False: "false", True: "true"}
STATES = {(False, False): "lo", (True, False): "hi", (False, True): "xlo", (True, True): "xhi"}
LABELS = """
pub data Port : Type 0 where
    A B S : Port
pub data State : Type 0 where
    lo hi xlo xhi : State

abbrev pub encode : Port → State → Expr Bool Port
encode p lo = lit false
encode p hi = lit true
encode p xlo = unknown p
encode p xhi = inv (unknown p)

abbrev pub concrete : Expr Bool Port → Bool
concrete e = eval (λ i. i) (λ p. false) e
"""


def simulate(folder):
    datdir = subprocess.check_output(["yosys-config", "--datdir"], text=True, timeout=30).strip()
    cells = (Path(datdir) / "simcells.v").resolve()
    bench = ["module tb;", f"reg A,B,S; wire [0:{len(CELLS) - 1}] Y; integer i;"]
    for i, (kind, pins) in enumerate(CELLS.items()):
        ports = ", ".join(f".{p}({p})" for p in pins)
        bench.append(f"\\{kind} cell{i} ({ports}, .Y(Y[{i}]));")
    bench += [
        "initial for (i = 0; i < 8; i = i + 1) begin",
        '    {A,B,S} = i; #1 $display("%b%b%b %b", A,B,S,Y);',
        "end",
        "endmodule",
    ]
    (folder / "tb.sv").write_text("\n".join(bench) + "\n")
    cmd = ["iverilog", "-g2012", "-s", "tb", "-o", "sim", "tb.sv", cells]
    subprocess.run(cmd, cwd=folder, check=True, timeout=120)
    return subprocess.check_output(["vvp", "sim"], cwd=folder, text=True, timeout=120)


def observations(log):
    """Require all eight ABS vectors in order, including checks on unused pins."""
    tables = {kind: {} for kind in CELLS}
    for i, row in zip(range(8), log.splitlines(), strict=True):
        pins, values = row.split()
        if pins != f"{i:03b}" or set(values) - {"0", "1"}:
            raise ValueError(f"Invalid simulation row {i}")
        for (kind, ports), value in zip(CELLS.items(), values, strict=True):
            key = tuple(b == "1" for b in pins[: len(ports)])
            if tables[kind].setdefault(key, value == "1") != (value == "1"):
                raise ValueError(f"Inconsistent samples for {kind}")
    return tables


def binary(kind, pins):
    """Run the ordinary two-state reader on a one-cell netlist, including the mux path."""
    ports = {p: {"direction": "input", "bits": [i]} for i, p in enumerate(["clk", *pins], start=2)}
    connections = {p: ports[p]["bits"] for p in pins}
    cells = {"gate": {"type": kind, "connections": {**connections, "Y": [6]}}}
    module = {"ports": ports, "netnames": ports, "cells": cells}
    spec = SimpleNamespace(top="dut", clock="clk", reset=None, start="any")
    c = Circuit({"modules": {"dut": module}}, spec)
    root = c.read(6, 0)
    names = [f"in:0:{p}" for p in pins]
    return {
        xs: bit(c.graph.evaluate(dict(zip(names, xs, strict=True))), root)
        for xs in product(BITS, repeat=len(pins))
    }


def lifted(kind, pins, observed):
    """Quote evaluations of the symbolic graph. Check constants and independent completions."""
    graph = GateGraph()
    inputs = [(graph.var(p), graph.var("d" + p)) for p in pins]
    outputs = lift(graph, kind, *inputs)
    rows = {}
    for args in product(STATES, repeat=len(pins)):
        values = {p: x for p, (x, _) in zip(pins, args, strict=True)}
        values.update({"d" + p: d for p, (_, d) in zip(pins, args, strict=True)})
        model = graph.evaluate(values)
        pair = tuple(bit(model, y) for y in outputs)
        constants = [tuple(TRUE if b else FALSE for b in a) for a in args]
        if lift(GateGraph(), kind, *constants) != tuple(TRUE if b else FALSE for b in pair):
            raise ValueError(f"Constant transfer mismatch for {kind} at {args}")
        possibilities = product(*(BITS if d else (x,) for x, d in args))
        outcomes = {observed[xs] for xs in possibilities}
        nominal = observed[tuple(x for x, _ in args)]
        if pair != (nominal, len(outcomes) > 1):
            raise ValueError(f"Completion mismatch for {kind} at {args}")
        rows[args] = pair
    return rows


def quote(kind, pins, rows, packed):
    """Generate a total table and an agreement theorem with one clause per argument tuple."""
    name = kind[2:-1]
    op = "inv" if name == "NOT" else name
    if packed:
        prefix, domain, codomain, labels = "packed", "State", "Packed", STATES
        args = " ".join(f"(encode {p} {p.lower()})" for p in pins)
        rhs = f"rails (λ i. i) ({op} {args})"
    else:
        prefix, domain, codomain, labels = "binary", "Bool", "Bool", BITS
        args = " ".join(f"(lit {p.lower()})" for p in pins)
        rhs = f"concrete ({op} {args})"
    claim = f"{prefix}-{name}"
    table = claim + "-table"
    words = " ".join(pins.lower())
    head = " → ".join([domain] * len(pins) + [codomain])
    lines = [f"abbrev pub {table} : {head}"]
    proof = [f"pub {claim} : ({words} : {domain}) → {table} {words} ≡ {rhs}"]
    for xs, y in rows.items():
        args = " ".join(labels[x] for x in xs)
        literal = f"({BITS[y[0]]}, {BITS[y[1]]})" if packed else BITS[y]
        lines.append(f"{table} {args} = {literal}")
        proof.append(f"{claim} {args} = refl")
    return claim, "\n".join(lines + proof)


def source(log):
    if PRIMS != CELLS:
        raise ValueError("Unexpected Yosys primitive set or pin order")
    tables = observations(log)
    terms = {}
    for kind, pins in CELLS.items():
        observed = tables[kind]
        if binary(kind, pins) != observed:
            raise ValueError(f"Binary transfer mismatch for {kind}")
        for packed, rows in ((False, observed), (True, lifted(kind, pins, observed))):
            claim, text = quote(kind, pins, rows, packed)
            terms[claim] = text
    return "\n\n".join([THEORY.read_text(), LABELS, *terms.values()]) + "\n", list(terms)


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    log = simulate(folder)
    save(folder / "rows.txt", log)
    text, claims = source(log)
    project = folder / "cells"
    (project / "src").mkdir(parents=True)
    src = project / "src/Lib.antt"
    src.write_text(text)
    config = project / "antt-project.json"
    settings = json.dumps({"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}})
    config.write_text(settings)
    cache = folder / "cache"
    cache.mkdir()
    result = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    if source(log) != (text, claims) or src.read_text() != text or config.read_text() != settings:
        raise SystemExit("Changed cell quotation during AnTT replay")
    if args.source:
        save(args.source, text)
    return {**result, "upstream": REVISION, "observations": hashlib.sha256(log.encode()).hexdigest()}


def save(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as f:
        f.write(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument("--core", default="antt-core")
    parser.add_argument("--runner")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--source", type=Path, help="save the checked AnTT source")
    parser.add_argument("--keep", type=Path, help="new directory for simulation and proof")
    args = parser.parse_args()
    if args.keep:
        args.keep.mkdir(exist_ok=False, parents=True)
        receipt = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-cells-") as folder:
            receipt = check(args, Path(folder))
    text = json.dumps(receipt, sort_keys=True, indent=2)
    if args.out:
        save(args.out, text + "\n")
    print(text)
    print("Trust simulation, host graph evaluation and quotation. Covers isolated Boolean cells.")


if __name__ == "__main__":
    main()
