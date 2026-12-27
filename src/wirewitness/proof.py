"""Transport for the native Rattle proof machine.

The host builds the questions, enforces framing and matches responses. It
does not decide whether a split closes a Boolean goal.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import replay
from .common import Budget, Error, Limit, ProcessFailure, canonical, digest, execute
from .matrix import Matrix
from .model_claim import ModelClaim
from .optimum import Optimum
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
    if isinstance(problem, Optimum):
        return len(problem.model.inputs) + problem.prefix
    return 0 if isinstance(problem, (Payment, ModelClaim, Matrix)) else len(problem.seeds)


def words(problem, tree=None, limit=100000):
    # L leaves give 2L-1 nodes and 3L-2 words. Never exceed the requested
    # discovery budget with an untrusted suggestion. Replay always takes priority.
    advice = getattr(problem, "advice", None)
    if tree is None and advice is not None and (2 * len(advice) + 1) // 3 <= limit:
        tree = advice
    if isinstance(problem, Optimum):
        if tree is None:
            return problem.header() + [1, limit, len(problem.order), *problem.order]
        return problem.header() + [0, *tree]
    if isinstance(problem, (Payment, ModelClaim, Matrix)):
        require(tree is None or tree == [0], "Expected a single proof leaf")
        return problem.header()
    if tree is None:
        if problem.seeds.count(2) > 512:
            raise Limit("A proof has more than 512 free cut bits. Reduce the cone.")
        return problem.header() + [1, limit]
    return problem.header() + [0, *tree]


def frame(problems, trees=None, limit=100000):
    require(trees is None or len(trees) == len(problems), "Wrong number of proofs")
    lines = [f"771 {len(problems)}".encode("ascii")]
    for i, p in enumerate(problems):
        tree = trees[i] if trees is not None else None
        if isinstance(p, Matrix):
            require(tree is None or tree == [0], "Expected a single proof leaf")
            lines.append(p.encode())
        else:
            lines.append(" ".join(map(str, words(p, tree, limit))).encode("ascii"))
    return b"\n".join([*lines, b""])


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


def valid_tree(problem, tree):
    if not isinstance(tree, list) or len(tree) > 600000:
        return False
    try:
        return shape(iter(tree), inputs(problem)) == tree
    except StopIteration:
        return False


class Checked(list):
    """Keep the checker identity and exact accepted questions with its response."""

    def __init__(self, trees, kernel_hash, transcript_hash, replay_hash=None):
        super().__init__(trees)
        self.kernel_hash = kernel_hash
        self.transcript_hash = transcript_hash
        self.replay_hash = replay_hash


def check(problems, trees=None, timeout=90, limit=100000, *, prefix=None):
    path = executable()
    if path is None:
        raise Error(
            "The native Rattle kernel is missing. Build it first or use --explore for an unchecked run."
        )
    require(problems, "No proof obligations")
    companion = replay.executable(path)
    try:
        if prefix is not None:
            require(
                trees is None and isinstance(prefix, list) and len(prefix) <= len(problems),
                "Invalid partial proof",
            )
        if trees is not None:
            require(isinstance(trees, list) and len(trees) == len(problems), "Wrong number of proofs")
        supplied = prefix if prefix is not None else trees
        for p, t in zip(problems, supplied or []):
            require(valid_tree(p, t), "Malformed proof tree")
        submitted = trees
        if prefix is not None:
            submitted = [*prefix, *([None] * (len(problems) - len(prefix)))]
        data = frame(problems, submitted, limit)
        kernel_hash = digest(path.read_bytes())
        command = [path]
        if runner := os.environ.get("WIREWITNESS_RUNNER"):
            command = [Path(runner).resolve(), path]
        budget = Budget(timeout)
        try:
            result = execute(command, data=data, timeout=budget.remaining())
        except Limit:
            raise
        except Error as exc:
            if (
                trees is None
                and isinstance(exc, ProcessFailure)
                and exc.code == 1
                and exc.final == "FUEL"
            ):
                raise Limit(
                    f"Rattle exhausted the {limit:,}-node search budget for one obligation. "
                    "No verdict."
                ) from exc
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
        if prefix is not None:
            require(proofs[: len(prefix)] == prefix, "Kernel changed a reused proof")
        require(digest(path.read_bytes()) == kernel_hash, "Rattle checker changed during execution")
        # Discovery runs the native certifier before serializing its tree.
        # Require the original executable to accept the exact replay bytes
        # we are about to distribute, including a mixed batch with advice.
        closed = frame(problems, proofs)
        if closed != data:
            require(trees is None, "Replay frame changed during checking")
            try:
                echo = execute(command, data=closed, timeout=budget.remaining())
            except Limit:
                raise
            except Error as exc:
                raise Error("Rattle rejected its exported proof during replay. No verdict.") from exc
            require(echo == result, "Native replay returned a different proof. No verdict.")
            require(digest(path.read_bytes()) == kernel_hash, "Rattle checker changed during replay")
        # The confined process sees only a completed replay, never search advice.
        replay_hash = replay.check(companion, closed, budget) if companion else None
        return Checked(proofs, kernel_hash, digest(closed), replay_hash)
    except (StopIteration, ValueError) as exc:
        raise Error("Malformed or truncated proof stream") from exc


def receipt(problems, trees):
    require(
        isinstance(trees, Checked)
        and len(trees) == len(problems)
        and all(valid_tree(p, t) for p, t in zip(problems, trees, strict=True))
        and trees.transcript_hash == digest(frame(problems, trees)),
        "Question or proof changed since native checking",
    )
    return {
        "format": "wirewitness.proof/1",
        "kernel_sha256": trees.kernel_hash,
        **({"replay_sha256": trees.replay_hash} if trees.replay_hash else {}),
        "questions": [p.summary() for p in problems],
        "trees": trees,
        "transcript_sha256": trees.transcript_hash,
    }


def artifacts(problems, trees):
    if trees is None:
        return {"queries.ww": frame(problems)}
    return {"closed.ww": frame(problems, trees), "proof.json": canonical(receipt(problems, trees))}
