"""Bind the two symbolic factoring proofs to actual direct and compact NAND templates."""

import ast
import re
import sys
from itertools import product
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness.scan_transfer import Transfers, template


def graph(lib, key):
    raw = re.search(rf"^{key}-net kind = (\[.*?\])", lib, re.DOTALL | re.MULTILINE)
    root = re.search(rf"^{key}-root kind = (\d+)$", lib, re.MULTILINE)
    return ast.literal_eval(raw[1]), int(root[1])


def run(net, rails):
    row = [(1, 0), (0, 1), *rails]
    for a, b in net.gates:
        x, y = row[a], row[b]
        row.append((x[1] & y[1], x[0] | y[0]))
    return row[net.root]


def check(lib, pins, words, base, folded):
    moves = [(0, word, 0, 0, word) for word in words]
    plain, layout = template(moves, 1, pins, "post")
    small, new_layout = template(moves, 1, pins, "post", compact=True)
    assert layout == new_layout == [pins, pins, 1, 1, 1]
    assert (
        plain.inputs
        == small.inputs
        == [
            "false",
            "true",
            *(f"known[{i}]" for i in range(pins)),
            *(f"observed[{i}]" for i in range(pins)),
            "from[0]",
            "out0[0]",
            "out1[0]",
        ]
    )
    for key, subject in ((base, plain), (folded, small)):
        assert graph(lib, key) == (subject.gates, subject.root)
    # Include the empty rail. A test that checks only binary inputs
    # would accept replacing x OR (NOT x) by true on an unknown x.
    n = 2 * pins + 3
    symbols = list(product((0, 1), repeat=2))
    for rails in product(symbols, repeat=n):
        assert run(plain, rails) == run(small, rails)
    # On singleton rails also check both proposed bits against an independent image.
    for args in product((0, 1), repeat=n):
        s, u, b = args[-3:]
        known = sum(bit << i for i, bit in enumerate(args[:pins]))
        observed = sum(bit << i for i, bit in enumerate(args[pins:-3]))
        enabled = s and any((w ^ observed) & known == 0 for w in words)
        wrong = enabled != u or b != 0
        assert run(small, [(1 - x, x) for x in args]) == (not wrong, wrong)

    plant = SimpleNamespace(states=[0], moves=moves, ports=range(pins))
    tables = Transfers(plant)
    tables._cubes = {}
    value = {"any": 2, "true": 1, "false": 0}
    if pins == 1:
        probes = [(0, 0, 1), (1, 0, 1), (1, 1, 1), (1, 0, 0), (0, 1, 1)]
        compact = re.search(r"compact = \[(.*?)\]", lib, re.DOTALL)[1]
        expected = [
            [0, 1, *(value[b] for b in re.findall(r"any|true|false", item)), 0]
            for item in compact.split(",")
        ]
    else:
        probes = product(range(4), range(4), range(2))
        block = re.search(r"two-query b = (.*?)done\)", lib, re.DOTALL)[1]
        pattern = re.search(r"\[ \[ (.*?) \] \]", block, re.DOTALL)[1]
        expected = [[0, 1, *(value[b] for b in re.findall(r"any|true|false", pattern)), 1, 0]]
    for k, o, a in probes:
        enabled = a and any((w ^ o) & k == 0 for w in words)
        assert tables.checked("post", k, o, a) == (int(enabled), 0)
    assert all(p.gates == small.gates and p.root == small.root for p in tables.problems)
    actual = [p.seeds for p in tables.problems]
    if pins == 1:
        assert len(expected) == 4 and expected == actual
    else:
        assert expected[0] in actual
    for seeds in actual:
        rails = [((1, 0), (0, 1), (1, 1))[v] for v in seeds[2:]]
        assert run(small, rails) == (1, 0)
        # Both answer positions matter, even for the empty event group.
        for position in (-1, -2):
            damaged = list(rails)
            damaged[position] = damaged[position][::-1]
            assert run(small, damaged) == (0, 1)
    print(f"{folded}: {len(plain.gates)} to {len(small.gates)} gates, {4**n:,} rail assignments")


def main():
    lib = (ROOT / "theory/transfer/Lib.antt").read_text()
    check(lib, 1, (0,), "post", "small")
    check(lib, 2, (0, 1, 2), "unfolded", "grouped")


if __name__ == "__main__":
    main()
