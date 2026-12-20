"""Exhaustive truth tables for the five AXI transfer networks, including proposed answers.

These are exhaustive finite software tests, separate from any proof system.
"""

import json
import sys
from itertools import product
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness.scan_transfer import Transfers, template

# The high input bits and proposed output bits select a batch. Each bit
# of a Python integer in the batch tests a different lower input pattern.
WIDTH = 16
LANES = 1 << WIDTH
TOP = (1 << LANES) - 1


def plane(bit):
    step = 1 << bit
    seq = ((1 << step) - 1) << step
    while 2 * step < LANES:
        step *= 2
        seq |= seq << step
    return seq


planes = [plane(j) for j in range(WIDTH)]


def wires(number, n):
    return [TOP if number & (1 << j) else 0 for j in range(n)]


def outcomes(c0, c1, b0, b1, known):
    available = {c0 or c1, b0 or b1} == {1}
    # Enumerate every total function of a single bit.
    allowed = [(0, 0), (0, 1), (1, 0), (1, 1)]
    for event, row in enumerate(((c0, c1), (b0, b1))):
        for bit, exists in enumerate(row):
            if exists:
                allowed = [f for f in allowed if f[bit] == event]
    result = (0, 0)
    if not known and available and allowed:
        assert len(allowed) == 1
        result = tuple(allowed[0])
    return result


def decide(bits, moves):
    known, low, high, bad0, bad1 = [bits[i : i + 4] for i in range(0, 20, 4)]
    answers = [0] * 8
    for k, a, b, c, d in product(range(2), repeat=5):
        p = outcomes(a, b, c, d, k)
        if not any(p):
            continue
        for j in range(4):
            active = TOP
            for v, w in zip((k, a, b, c, d), (known, low, high, bad0, bad1), strict=True):
                active &= w[j] if v else TOP ^ w[j]
            for val in range(2):
                if p[val]:
                    answers[4 * val + j] |= active
    return answers


def read(bits, moves):
    known, obs, front, back, allowed = [bits[i : i + 4] for i in range(0, 20, 4)]
    answers = [0] * 8
    for s, word, event, t, _ in moves:
        active = front[s] & back[t] & allowed[event]
        for j in range(4):
            mismatch = (TOP ^ obs[j]) if word >> j & 1 else obs[j]
            active &= TOP ^ (known[j] & mismatch)
        for j in range(4):
            answers[4 * ((word >> j) & 1) + j] |= active
    return answers


def states(backwards):
    def compute(bits, moves):
        known, obs, active = bits[:4], bits[4:8], bits[8:12]
        answers = [0] * 8
        for src, word, event, dst, _ in moves:
            x, y = (dst, src) if backwards else (src, dst)
            mask = active[x]
            for j in range(4):
                mask &= TOP ^ (known[j] & (obs[j] ^ (TOP if word >> j & 1 else 0)))
            answers[event * 4 + y] |= mask
        return answers

    return compute


def overlap(bits, moves):
    import functools
    import operator

    return [
        functools.reduce(operator.or_, (bits[i] & bits[offset + i] for i in range(4)))
        for offset in (4, 8)
    ]


def check(kind, moves, expected, *, compact=False):
    graph, layout = template(moves, 4, 4, kind, compact=compact)
    width, out = sum(layout[:-2]), sum(layout[-2:])
    batch = min(width, WIDTH)
    assert len(graph.seeds) == 2 + width + out
    for high in range(1 << (width - batch)):
        bits = planes[:batch] + wires(high, width - batch)
        oracle = expected(bits, moves)
        for answer in range(1 << out):
            proposal = wires(answer, out)
            circuit = [0, TOP, *bits, *proposal]
            for a, b in graph.gates:
                circuit.append(TOP ^ (circuit[a] & circuit[b]))
            wrong = 0
            for ref, value in zip(oracle, proposal, strict=True):
                wrong |= ref ^ value
            assert circuit[graph.root] == wrong, (kind, high, answer)
    print(
        kind,
        "factored" if compact else "direct",
        len(graph.gates),
        "gates,",
        1 << (width + out),
        "NAND seed assignments",
    )


def host(moves):
    tc = Transfers(SimpleNamespace(moves=moves, states=range(4), ports=range(4)))
    valid = 0
    for known, obs, front, back, allowed in product(
        range(16), range(16), range(16), range(16), range(4)
    ):
        supported = {
            w
            for s, w, e, t, _ in moves
            if front >> s & 1 and back >> t & 1 and allowed >> e & 1 and (w ^ obs) & known == 0
        }
        result = tuple(
            sum(1 << j for j in range(4) if any((w >> j & 1) == v for w in supported)) for v in (0, 1)
        )
        assert tc.evaluate("read", known, obs, front, back, allowed) == result
        valid += 1
    print("host read", valid, "assignments including ignored positions")
    tiny = Transfers(SimpleNamespace(moves=[], states=[0], ports=[0]))
    for k, a, b, c, d in product(range(2), repeat=5):
        assert outcomes(a, b, c, d, k) == tiny.evaluate("decisive", k, a, b, c, d)
    print("host decisive, including all impossible event masks", 32, "assignments")


if __name__ == "__main__":
    docs = ROOT / "docs/evidence/axis_scan"
    moves = json.loads((docs / "refill/scan.json").read_bytes())["plant"]["moves"]
    assert len(moves) == 16
    for case in ["empty", "unresolved", "bad_refill"]:
        assert json.loads((docs / case / "scan.json").read_bytes())["plant"]["moves"] == moves
    check("post", moves, states(False))
    check("pre", moves, states(True))
    check("post", moves, states(False), compact=True)
    check("pre", moves, states(True), compact=True)
    check("overlap", moves, overlap)
    check("read", moves, read)
    check("decisive", moves, decide)
    host(moves)
