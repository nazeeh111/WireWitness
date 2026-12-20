#!/usr/bin/env python3
"""Use AnTT to close one Boolean frame by checking all its cover leaves in parallel.

The generated wire values are untrusted. The proof reduces each page of
gate equations in AnTT, proves the proposed values match all original
leaf inputs, and derives Nand.closed for the original tree. The final
claim invokes exactly the same soundness theorem as direct quotation.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from check_quote import recheck
from deps import ROOT, check_source
from quote import settings, validate_frame, word

THEORY = ROOT / "theory/tape"
SPEC = ROOT / "kernel/specs/Lib.antt"

# Heights and widths bound generated syntax independently of proof feasibility.
MAX_GATES = 512
MAX_SEEDS = 64
MAX_LEAVES = 256
MAX_DEPTH = 64
MAX_PRODUCT = 4096
MAX_FRAME = 128 * 1024 * 1024
PAGE = 16
STRIPE = 32


@dataclass(frozen=True)
class Branch:
    index: int
    low: Branch | None
    high: Branch | None


def decode(line):
    values = iter(map(int, line.split()))
    n = word(values, MAX_SEEDS)
    if not n:
        raise ValueError("A lane proof requires a Boolean question")
    seeds = [word(values, 2) for _ in range(n)]
    count = word(values, MAX_GATES)
    gates = [(word(values, n + j - 1), word(values, n + j - 1)) for j in range(count)]
    root = word(values, n + count - 1)
    if word(values, 1) != 0:
        raise ValueError("Expected a closed cover")
    leaves = 0

    def parse(depth):
        nonlocal leaves
        if depth > MAX_DEPTH:
            raise ValueError("Too many nested decisions")
        if not word(values, 1):
            leaves += 1
            if leaves > MAX_LEAVES or n * leaves > MAX_PRODUCT:
                raise ValueError("Too many input lanes to quote")
            return None
        return Branch(word(values, n - 1), parse(depth + 1), parse(depth + 1))

    tree = parse(0)
    if next(values, None) is not None:
        raise ValueError("Unexpected transcript suffix")
    return seeds, gates, root, tree


def force(rs, k, v):
    return [*rs[:k], v, *rs[k + 1 :]]


def leaves(tree, rs):
    if tree is None:
        yield rs
    else:
        yield from leaves(tree.low, force(rs, tree.index, 0))
        yield from leaves(tree.high, force(rs, tree.index, 1))


def columns(seeds, gates, tree):
    """One bit per original leaf in each possibility mask, left branch first."""
    rows = list(leaves(tree, seeds))
    tape = [
        (
            sum((x != 1) << i for i, x in enumerate(words)),
            sum((x != 0) << i for i, x in enumerate(words)),
        )
        for words in zip(*rows, strict=True)
    ]
    for a, b in gates:
        x, y = tape[a], tape[b]
        tape.append((x[1] & y[1], x[0] | y[0]))
    return tape


def render_tape(tape):
    """Balanced total lookup. The proof separately bounds every used index."""

    def go(l, r):
        if r == l + 1:
            return str(tape[l])
        mid = (l + r) // 2
        return f"(cond (ltb j {mid}) {go(l, mid)} {go(mid, r)})"

    return go(0, len(tape))


def rails(rs):
    return "[ " + ", ".join(["(pin false)", "(pin true)", "any"][x] for x in rs) + " ]"


def cover(tree):
    if tree is None:
        return "done"
    return f"(fork {tree.index} {cover(tree.low)} {cover(tree.high)})"


def refl(tree):
    if tree is None:
        return "refl"
    return f"({refl(tree.low)}, {refl(tree.high)})"


def quote(i, seeds, gates, root, tree):
    """Bound the reductions within individual declarations by staging both dimensions."""
    n = len(seeds)
    tape = columns(seeds, gates, tree)
    lines = [
        "",
        f"abbrev seeds{i} : List Rail",
        f"seeds{i} = {rails(seeds)}",
        "",
        f"abbrev tree{i} : Cover",
        f"tree{i} = {cover(tree)}",
        "",
        f"abbrev tape{i} : Tape",
        f"tape{i} j = {render_tape(tape)}",
        "",
    ]
    pages = list(range(0, len(gates), PAGE)) or [0]

    def part(j):
        return f"part{i}-{j}"

    for j in pages:
        chunk = gates[j : j + PAGE]
        lines.extend(
            [
                f"abbrev {part(j)} : List Gate",
                f"{part(j)} = {chunk}",
                "",
                f"verify{i}-{j} : checked tape{i} {j + n} {part(j)} ≡ true",
                f"verify{i}-{j} = refl",
                "",
            ]
        )

    def suffix(j):
        return f"gates{i}" if j == 0 else f"gates{i}-{j}"

    for j in reversed(pages):
        name = suffix(j)
        body = part(j)
        proof = f"verify{i}-{j}"
        if j != pages[-1]:
            rest = suffix(j + PAGE)
            body += f" ++ {rest}"
            proof = f"checked-join tape{i} {n + j} {part(j)} {rest} verify{i}-{j} all{i}-{j + PAGE}"
        lines.extend(
            [
                f"abbrev {name} : List Gate",
                f"{name} = {body}",
                "",
                f"all{i}-{j} : checked tape{i} {n + j} {name} ≡ true",
                f"all{i}-{j} = {proof}",
                "",
            ]
        )

    def fragment(node, rs, base):
        count = sum(1 for _ in leaves(node, rs))
        if n * count <= STRIPE or node is None:
            name = f"leaf{i}-{base}"
            lines.extend(
                [
                    f"{name} : binding tape{i} {n} {cover(node)} {base} {rails(rs)}",
                    f"{name} = {refl(node)}",
                    "",
                ]
            )
            return name, count
        left, k = fragment(node.low, force(rs, node.index, 0), base)
        right, m = fragment(node.high, force(rs, node.index, 1), base + k)
        return f"({left}, {right})", k + m

    proof, _ = fragment(tree, seeds, 0)
    lines.extend(
        [
            f"lanes{i} : binding tape{i} {n} tree{i} 0 seeds{i}",
            f"lanes{i} = {proof}",
            "",
            f"pub closed{i} : closed tree{i} gates{i} seeds{i} {root} ≡ true",
            f"closed{i} = tape-closed tape{i} {n} gates{i} {root} all{i}-0 refl refl tree{i} 0 seeds{i} lanes{i}",
            "",
            f"pub question{i} : (bs : List Bool) → R seeds{i} bs → value gates{i} bs {root} ≡ false",
            f"question{i} = sound tree{i} gates{i} seeds{i} {root} closed{i}",
            "",
        ]
    )
    return "\n".join(lines)


def source(data, index):
    if type(index) is not int or index < 0:
        raise ValueError("Expected a nonnegative question index")
    if len(data) > MAX_FRAME or not data.endswith(b"\n"):
        raise ValueError("Expected a newline-terminated transcript of at most 128 MiB")
    lines = data[:-1].decode("ascii").split("\n")
    if not lines or lines[0] != f"771 {len(lines) - 1}" or index >= len(lines) - 1:
        raise ValueError("Missing question or malformed transcript")
    for line in lines[1:]:
        validate_frame(line)
    seed, gates, root, tree = decode(lines[1 + index])
    stamp = sha256(data).hexdigest()
    text = (
        (THEORY / "Imports.antt").read_text()
        + SPEC.read_text()
        + "\n"
        + (THEORY / "Suffix.antt").read_text().rstrip()
        + "\n\n"
        + f"-- Transcript SHA256 {stamp}\n"
        + quote(index, seed, gates, root, tree)
    )
    claims = [
        "operation-sound",
        "checked-replay",
        "input-agrees",
        "tape-closed",
        "checked-join",
        f"closed{index}",
        f"question{index}",
    ]
    meta = {
        "transcript": stamp,
        "index": index,
        "inputs": len(seed),
        "gates": len(gates),
        "root": root,
        "leaves": sum(1 for _ in leaves(tree, seed)),
    }
    return text, claims, meta


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    data = args.transcript.read_bytes()
    text, claims, meta = source(data, args.index)
    project = folder / "lanes"
    (project / "src").mkdir(parents=True)
    (project / "src/Lib.antt").write_text(text)
    config = settings(upstream)
    cfg = project / "antt-project.json"
    cfg.write_text(json.dumps(config))
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims)
    if (
        args.transcript.read_bytes() != data
        or source(data, args.index) != (text, claims, meta)
        or cfg.read_text() != json.dumps(config)
    ):
        raise SystemExit("Changed inputs during AnTT replay")
    return {**receipt, **meta}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("transcript", type=Path, help="closed.ww with the original closed questions")
    p.add_argument("index", type=int, help="zero-based Boolean question index")
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument("--out", type=Path, help="save a fresh two-kernel receipt")
    p.add_argument("--keep", type=Path, help="retain the generated proof source in a fresh folder")
    p.add_argument("--emit", type=Path, help="write unchecked AnTT source only")
    args = p.parse_args()
    try:
        if args.transcript.stat().st_size > MAX_FRAME:
            raise ValueError("Transcript exceeds 128 MiB")
        if args.emit:
            if args.out or args.keep:
                p.error("--emit only writes unchecked source")
            text, _, _ = source(args.transcript.read_bytes(), args.index)
            with args.emit.open("x", encoding="utf-8") as f:
                f.write(text)
            print(f"Wrote unchecked quotation to {args.emit}")
            return
        if args.keep:
            args.keep.mkdir(parents=True, exist_ok=False)
            result = check(args, args.keep.resolve())
        else:
            with tempfile.TemporaryDirectory(prefix="ww-tape-") as temp:
                result = check(args, Path(temp))
        text = json.dumps(result, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(exist_ok=True, parents=True)
            with args.out.open("x", encoding="utf-8") as f:
                f.write(text + "\n")
        print(text)
    except (ValueError, OSError) as error:
        p.error(str(error))


if __name__ == "__main__":
    main()
