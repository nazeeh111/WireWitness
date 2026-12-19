#!/usr/bin/env python3
"""Reify selected questions of a closed.ww file as standalone AnTT proofs.

No WireWitness imports and no solver. The output quotes the mathematical
claim, including all seeds, gates, root or the initial price row. Inspect
it against the intended question. AnTT is the only judge of the term.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_WORD = 2**64 - 1


def word(xs, limit=MAX_WORD):
    try:
        n = next(xs)
    except StopIteration as exc:
        raise ValueError("Incomplete question") from exc
    if not 0 <= n <= limit:
        raise ValueError("Integer is outside the concrete machine domain")
    return n


def boolean(xs, n, i):
    if n > 400:
        raise ValueError("Select a smaller cone for direct AnTT reduction")
    rails = ["(true, false)", "(false, true)", "(true, true)"]
    inputs = [rails[word(xs, 2)] for _ in range(n)]
    gates = []
    for j in range(word(xs, 256)):
        a, b = word(xs, n + j - 1), word(xs, n + j - 1)
        gates.append(f"({a}, {b})")
    root = word(xs, n + len(gates) - 1)
    if word(xs) != 0:
        raise ValueError("Expected replay mode")

    def quote(depth):
        if not word(xs, 1):
            return "done"
        if not depth:
            raise ValueError("Tree is too deep")
        split = word(xs, n - 1)
        left = quote(depth - 1)
        right = quote(depth - 1)
        return f"(fork {split} {left} {right})"

    tree = quote(128)
    return f"""
abbrev seeds{i} : List Rail
seeds{i} = {" ∷ ".join([*inputs, "[]"])}

abbrev gates{i} : List Gate
gates{i} = {" ∷ ".join([*gates, "[]"])}

abbrev tree{i} : Cover
tree{i} = {tree}

pub question{i} : (bs : List Bool) → R seeds{i} bs → value gates{i} bs {root} ≡ false
question{i} = sound tree{i} gates{i} seeds{i} {root} refl
"""


def payment(xs, i):
    width, count, claim = word(xs, 128), word(xs, 128), word(xs)
    if width * count == 0 or width * count > 512:
        raise ValueError("Select a smaller payment for direct AnTT reduction")

    def row():
        result = "end"
        for _ in range(width):
            p, hit = word(xs), word(xs, 1)
            result = f"(slot {p} {'true' if hit else 'false'} {result})"
        return result

    follow = row()
    ledger = "settled"
    justification = "refl"
    for _ in range(count):
        amount = word(xs)
        ledger = f"(debit {amount} {follow} {ledger})"
        follow = row()
        # The type checker must reduce every debit and establish every
        # affordability inequality. These terms give it no assumptions.
        fees = "(omega, refl, " * width + "refl" + ")" * width
        justification = f"(omega, {fees}, {justification})"
    return f"""
abbrev initial{i} : Row
initial{i} = {follow}

abbrev ledger{i} : Ledger
ledger{i} = {ledger}

payment{i} : funded initial{i} ledger{i} {claim}
payment{i} = {justification}

pub question{i} : (plan : List Bool) → hits initial{i} ledger{i} plan → {claim} ≤ price initial{i} plan
question{i} = dual-sound initial{i} ledger{i} {claim} payment{i}
"""


def validate_frame(line):
    """Validate an entire row, including unselected rows, against the wire grammar."""
    if not line or len(line) > 128 * 1024 * 1024:
        raise ValueError("Empty or oversized frame")

    def natural(token):
        if not token.isascii() or not token.isdigit() or len(token) > 20:
            raise ValueError("Expected native decimal words separated by spaces")
        return int(token)

    xs = map(natural, line.split(" "))
    size = word(xs)
    if size:
        for _ in range(size):
            word(xs, 2)
        count = word(xs)
        for j in range(count):
            word(xs, size + j - 1)
            word(xs, size + j - 1)
        word(xs, size + count - 1)
        word(xs, 0)
        todo = [0]
        while todo:
            depth = todo.pop()
            if word(xs, 1):
                if depth >= 512:
                    raise ValueError("Split tree exceeds native depth")
                word(xs, size - 1)
                todo.extend([depth + 1, depth + 1])
    else:
        width, count = word(xs, 512), word(xs, 512)
        if not width or not count:
            raise ValueError("Empty payment")
        word(xs)
        for j in range(count + 1):
            if j:
                word(xs)
            for _ in range(width):
                word(xs)
                word(xs, 1)
    if next(xs, None) is not None:
        raise ValueError("Trailing words in a native frame")


def document(data, questions):
    if not data.endswith(b"\n"):
        raise ValueError("Expected a newline-terminated canonical transcript")
    lines = data[:-1].decode("ascii").split("\n")
    if not lines or lines[0] != f"771 {len(lines) - 1}" or not questions:
        raise ValueError("Expected a nonempty native transcript")
    for line in lines[1:]:
        validate_frame(line)
    source = ROOT / "kernel" / "specs" / "Lib.antt"
    out = [source.read_text(), f"-- Transcript SHA256 {hashlib.sha256(data).hexdigest()}\n"]
    for i in sorted(set(questions)):
        if not 0 <= i < len(lines) - 1:
            raise ValueError(f"No question {i}")
        line = lines[i + 1]
        if len(line) > 64000 or not re.fullmatch(r"[0-9]+(?: [0-9]+)*", line):
            raise ValueError("Select a small canonical question")
        xs = map(int, line.split())
        n = word(xs)
        out.append(boolean(xs, n, i) if n else payment(xs, i))
        if next(xs, None) is not None:
            raise ValueError("Trailing proof words")
    return "\n".join(out).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("transcript", type=Path)
    p.add_argument("questions", type=int, nargs="+", help="zero-based indices in transcript order")
    p.add_argument("--out", type=Path, required=True, help="fresh AnTT project directory")
    p.add_argument("--upstream", type=Path, default=ROOT / "build" / "rattle")
    args = p.parse_args()
    source = document(args.transcript.read_bytes(), args.questions)
    std = args.upstream.resolve() / "antt" / "lib"
    if not (std / "native").is_dir():
        p.error("Pass --upstream with the anthropics/rattle checkout")
    settings = {
        "name": "certificate",
        "mounts": {"std": str(std), "native": str(std / "native")},
        "native-extensions": ["nat"],
    }
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "src").mkdir()
    (args.out / "src" / "Lib.antt").write_bytes(source)
    (args.out / "antt-project.json").write_text(json.dumps(settings, indent=2) + "\n")
    print(f"Quoted {len(set(args.questions))} question(s). Check {args.out}/src with AnTT.")


if __name__ == "__main__":
    main()
