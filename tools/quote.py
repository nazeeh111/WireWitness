#!/usr/bin/env python3
"""Reify selected questions of a closed.ww file as standalone AnTT proofs.

No WireWitness imports and no solver. Inspect the quoted inputs, gates,
observations, prices and any selected detector against the intended
question. AnTT is the only judge of the term.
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


def read_gates(xs, n, *, selected):
    count = word(xs, MAX_WORD - n)
    if selected and (n > 400 or count > 256):
        raise ValueError("Select a smaller cone for direct AnTT reduction")
    return [(word(xs, n + j - 1), word(xs, n + j - 1)) for j in range(count)]


def replay_tree(xs, n, *, selected):
    """Read a preorder cover over the available rails, rendering only selected trees."""
    if word(xs) != 0:
        raise ValueError("Expected replay mode")
    pending = [0]
    parts = []
    while pending:
        depth = pending.pop()
        if depth is None:
            parts.append(")")
        elif word(xs, 1):
            if depth >= 512 or (selected and depth >= 128):
                raise ValueError("Tree is too deep")
            split = word(xs, n - 1)
            if selected:
                parts.append(f" (fork {split}")
                pending.append(None)  # close this fork after both children
            pending.extend([depth + 1, depth + 1])
        elif selected:
            parts.append(" done")
    return "".join(parts).lstrip()


def boolean(xs, n, i):
    if n > 400:
        raise ValueError("Select a smaller cone for direct AnTT reduction")
    rails = ["(true, false)", "(false, true)", "(true, true)"]
    inputs = [rails[word(xs, 2)] for _ in range(n)]
    gates = read_gates(xs, n, selected=True)
    root = word(xs, n + len(gates) - 1)
    tree = replay_tree(xs, n, selected=True)
    return f"""
abbrev seeds{i} : List Rail
seeds{i} = {" ∷ ".join([*inputs, "[]"])}

abbrev gates{i} : List Gate
gates{i} = {" ∷ ".join([*map(str, gates), "[]"])}

abbrev tree{i} : Cover
tree{i} = {tree}

pub question{i} : (bs : List Bool) → R seeds{i} bs → value gates{i} bs {root} ≡ false
question{i} = sound tree{i} gates{i} seeds{i} {root} refl
"""


def decode_price(xs, *, selected=False):
    """Return the model, bill and optional hidden pair or optimum detector."""
    width = word(xs, 512)
    linked = width == 0
    tag = word(xs, 514) if linked else width
    direct = tag in (513, 514)
    cut = word(xs) if tag == 514 else 0
    width = word(xs, 512) if direct else tag
    count, claim = (word(xs, 512), word(xs)) if tag else (0, 0)
    if direct:
        if bool(count) != bool(claim) or (count and not width):
            raise ValueError("Inconsistent optimum price and ledger dimensions")
    elif width and not count:
        raise ValueError("Empty payment")
    if selected and (max(width, count) > 128 or width * count > 512):
        raise ValueError("Select a smaller payment for direct AnTT reduction")
    model = None
    if linked:
        n = word(xs, 65536 if direct else MAX_WORD)
        if n < 2:
            raise ValueError("Missing fixed input pins")
        gates = read_gates(xs, n, selected=selected)
        if tag == 514 and not 1 <= cut <= len(gates):
            raise ValueError("Expected a nonempty prefix of the source gates")
        last = n + len(gates) - 1
        legal, event = word(xs, last), word(xs, last)

        def ports():
            return [word(xs, last) for _ in range(word(xs, 32768))]

        free = ports()
        groups = [ports() for _ in range(width)]
        model = (n, gates, legal, event, free, groups)

    def vector():
        if word(xs, 1) != 0 or word(xs, 1) != 1:
            raise ValueError("Expected fixed false and true input pins")
        return [0, 1, *(word(xs, 1) for _ in range(n - 2))]

    def row():
        return [(word(xs), word(xs, 1)) for _ in range(width)]

    if not tag:
        return model, None, (vector(), vector())
    terminal = row()
    if linked and any(marked for _, marked in terminal):
        raise ValueError("Terminal marks must be zero on a linked payment")
    debits = []
    for _ in range(count):
        amount, before = word(xs), row()
        debits.append((amount, before, (vector(), vector()) if linked else None))
    detector = None
    if direct:
        # Selection and ports are already in natural order. Keep repeated taps.
        plan = [word(xs, 1) for _ in groups]
        arity = 2 + len(free) + sum(len(g) for g, take in zip(groups, plan) if take)
        monitor = read_gates(xs, arity, selected=selected)
        root = word(xs, arity + len(monitor) - 1)
        # Only the cover sees the extra rails. Trials still carry exactly n bits.
        tree = replay_tree(xs, n + cut, selected=selected)
        detector = (plan, monitor, root, tree, cut)
    return model, (claim, terminal, debits), detector


def payment(xs, i):
    model, bill, extra = decode_price(xs, selected=True)

    def seq(values):
        return "(" + " ∷ ".join([*map(str, values), "[]"]) + ")"

    def bits(values):
        return seq("true" if v else "false" for v in values)

    def collision(width):
        aligned = "(refl, " * width + "refl" + ")" * width
        return f"((refl, refl, refl), (refl, refl, refl), refl, refl, refl, refl, refl, {aligned})"

    intro = ""
    if model:
        n, gates, legal, event, free, groups = model
        intro = f"""
abbrev circuit{i} : List Gate
circuit{i} = {seq(gates)}

abbrev free{i} : List ℕ
free{i} = {seq(free)}
"""
        inputs = f"{n} circuit{i} {legal} {event} free{i}"
        if bill is None:
            x, y = map(bits, extra)
            return (
                intro
                + f"""
pub question{i} : (alarm : List Bool → Bool) → Visible {inputs} alarm → ⊥
question{i} = hidden-sound {inputs} {x} {y} {collision(0)}
"""
            )
        offers = "empty"
        for wires in reversed(groups):
            offers = f"(group {seq(wires)} {offers})"
        intro += f"""
abbrev offers{i} : Groups
offers{i} = {offers}
"""
        inputs += f" offers{i}"

    claim, terminal, debits = bill
    width = len(terminal)

    def row(values):
        result = "end"
        for p, hit in values:
            result = f"(slot {p} {'true' if hit else 'false'} {result})"
        return result

    follow = row(terminal)
    ledger = "settled"
    checks = witness = "refl"
    trials = "finished"
    for amount, before, pair in debits:
        ledger = f"(debit {amount} {follow} {ledger})"
        follow = row(before)
        fees = "(omega, refl, " * width + "refl" + ")" * width
        checks = f"(omega, {fees}, {checks})"
        if pair:
            x, y = map(bits, pair)
            trials = f"(trial {x} {y} {trials})"
            witness = f"({collision(width)}, {witness})"

    intro += f"""
abbrev initial{i} : Row
initial{i} = {follow}

abbrev ledger{i} : Ledger
ledger{i} = {ledger}

payment{i} : funded initial{i} ledger{i} {claim}
payment{i} = {checks}
"""
    if model:
        intro += f"""
abbrev trials{i} : Trials
trials{i} = {trials}

collisions{i} : Witnessed {inputs} initial{i} ledger{i} trials{i}
collisions{i} = {witness}
"""
        if extra is not None:
            plan, detector, root, tree, cut = extra
            proof = f"optimal-sound {inputs}"
            if cut:
                # Keep both the public claim and collision trials on the literal full graph.
                # AnTT must reduce before ++ after to that same graph.
                intro += f"""
abbrev before{i} : List Gate
before{i} = {seq(gates[:cut])}

abbrev after{i} : List Gate
after{i} = {seq(gates[cut:])}
"""
                proof = (
                    f"prefix-optimal-sound {n} before{i} after{i} {legal} {event} free{i} offers{i}"
                )
            return (
                intro
                + f"""
abbrev plan{i} : List Bool
plan{i} = {bits(plan)}

abbrev detector{i} : List Gate
detector{i} = {seq(detector)}

abbrev tree{i} : Cover
tree{i} = {tree}

pub question{i} : Optimum {inputs} initial{i} plan{i} detector{i} {root} {claim}
question{i} = {proof} initial{i} ledger{i} trials{i} {claim}
    plan{i} detector{i} {root} tree{i} payment{i} collisions{i} refl refl
"""
            )
        return (
            intro
            + f"""
pub question{i} : (plan : List Bool) (alarm : Word → Bool) →
    Exact {inputs} plan alarm → {claim} ≤ price initial{i} plan
question{i} = bound-sound {inputs} initial{i} ledger{i} trials{i} {claim}
    payment{i} collisions{i}
"""
        )
    return (
        intro
        + f"""
pub question{i} : (plan : List Bool) → hits initial{i} ledger{i} plan → {claim} ≤ price initial{i} plan
question{i} = dual-sound initial{i} ledger{i} {claim} payment{i}
"""
    )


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
        count = word(xs, MAX_WORD - size)
        for j in range(count):
            word(xs, size + j - 1)
            word(xs, size + j - 1)
        word(xs, size + count - 1)
        replay_tree(xs, size, selected=False)
    else:
        decode_price(xs)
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


def settings(upstream):
    std = upstream.resolve() / "antt" / "lib"
    if not (std / "native").is_dir():
        raise ValueError("Pass --upstream with the anthropics/rattle checkout")
    return {
        "name": "certificate",
        "mounts": {"std": str(std), "native": str(std / "native")},
        "native-extensions": ["nat"],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("transcript", type=Path)
    p.add_argument("questions", type=int, nargs="+", help="zero-based indices in transcript order")
    p.add_argument("--out", type=Path, required=True, help="fresh AnTT project directory")
    p.add_argument("--upstream", type=Path, default=ROOT / "build" / "rattle")
    args = p.parse_args()
    source = document(args.transcript.read_bytes(), args.questions)
    config = settings(args.upstream)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "src").mkdir()
    (args.out / "src" / "Lib.antt").write_bytes(source)
    (args.out / "antt-project.json").write_text(json.dumps(config, indent=2) + "\n")
    print(f"Quoted {len(set(args.questions))} question(s). Check {args.out}/src with AnTT.")


if __name__ == "__main__":
    main()
