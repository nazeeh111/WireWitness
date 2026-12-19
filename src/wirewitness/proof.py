"""Transport for the native Rattle proof machine.

The host builds the questions, enforces framing and matches responses. It
does not decide whether a split closes a Boolean goal.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .common import Error, Limit, digest, execute
from .packing import Payment
from .spec import require


def executable():
    override = os.environ.get("WIREWITNESS_KERNEL")
    if override:
        file = Path(override).resolve()
    else:
        installed = shutil.which("wirewitness-kernel")
        file = (
            Path(installed)
            if installed
            else Path(__file__).resolve().parents[2] / "build" / "wirewitness-kernel"
        )
    if file.is_file() and os.access(file, os.X_OK):
        return file
    return None


def inputs(problem):
    return 0 if isinstance(problem, Payment) else len(problem.seeds)


def words(problem, tree=None, limit=100000):
    if isinstance(problem, Payment):
        require(tree is None or tree == [0], "Payment response must be a single leaf")
        return problem.header()
    if tree is None:
        if problem.seeds.count(2) > 512:
            raise Limit("A proof has more than 512 free cut bits. Reduce the cone.")
        return problem.header() + [1, limit]
    return problem.header() + [0, *tree]


def frame(problems, trees=None, limit=100000):
    lines = [f"771 {len(problems)}"]
    for i, p in enumerate(problems):
        values = words(p, trees[i] if trees is not None else None, limit)
        lines.append(" ".join(map(str, values)))
    return ("\n".join(lines) + "\n").encode("ascii")


def shape(tokens, num_seeds):
    stack = [0]
    out = []
    while stack:
        depth = stack.pop()
        value = next(tokens)
        require(type(value) is int and value in (0, 1), "Expected leaf or split")
        out.append(value)
        if value == 1:
            i = next(tokens)
            require(
                type(i) is int and 0 <= i < num_seeds and depth < 512,
                "Cut index or depth outside proof limits",
            )
            out.append(i)
            stack.extend((depth + 1, depth + 1))
    return out


def check(problems, trees=None, timeout=90, limit=100000):
    path = executable()
    if path is None:
        raise Error(
            "The native Rattle kernel is missing. Build it first or use --explore for an unchecked run."
        )
    require(problems, "No proof obligations")
    try:
        if trees is not None:
            require(isinstance(trees, list) and len(trees) == len(problems), "Wrong number of proofs")
            for p, t in zip(problems, trees):
                require(
                    isinstance(t, list) and len(t) <= 600000 and shape(iter(t), inputs(p)) == t,
                    "Malformed proof tree",
                )
        data = frame(problems, trees, limit)
        command = [path]
        if runner := os.environ.get("WIREWITNESS_RUNNER"):
            command = [Path(runner).resolve(), path]
        try:
            result = execute(command, data=data, timeout=timeout)
        except Limit:
            raise
        except Error as exc:
            raise Error(
                "Rattle did not close all obligations. A proof limit, counterexample or invalid "
                f"input is possible. No verdict.\n{exc}"
            ) from exc
        lines = result.splitlines()
        require(lines and lines[-1] == "CLOSED", "Rattle did not finish checking the batch")
        tokens = (int(v) for line in lines[:-1] for v in line.split())
        proofs = [shape(tokens, inputs(p)) for p in problems]
        require(next(tokens, None) is None, "Extra proof data in kernel output")
        require(trees is None or trees == proofs, "Kernel output differs from submitted proof")
        return proofs
    except (StopIteration, ValueError) as exc:
        raise Error("Malformed or truncated proof stream") from exc


def receipt(problems, trees):
    path = executable()
    return {
        "format": "wirewitness.proof/1",
        "kernel_sha256": digest(path.read_bytes()),
        "questions": [p.summary() for p in problems],
        "trees": trees,
        "transcript_sha256": digest(frame(problems, trees)),
    }
