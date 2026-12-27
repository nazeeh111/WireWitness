"""Status-only transport for the confined Rattle process. No host-side frame parser."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .common import Budget, Error, Limit, ProcessFailure, digest, execute

NAME = "wirewitness-replay"


def executable(kernel=None):
    """Pair a kernel only with its own sibling or an explicit selection.

    Only an invocation without a kernel can look up a separate replay
    program on PATH. A broken installation must never silently downgrade.
    """
    selected = os.environ.get("WIREWITNESS_REPLAY")
    if selected is not None:
        file = Path(selected)
    elif kernel is not None:
        file = kernel.resolve().with_name(NAME)
    else:
        file = Path(shutil.which(NAME) or Path(__file__).resolve().parents[2] / "build" / NAME)
    if file.is_file() and os.access(file, os.X_OK):
        return file.resolve()
    if selected is not None or file.exists() or file.is_symlink():
        raise Error(f"Missing or non-executable Rattle replay checker at {file}")
    return None


def check(file: Path, data: bytes, budget: Budget) -> str:
    """Require silent rejection of search and silent acceptance by the same executable."""
    before = digest(file.read_bytes())
    runner = os.environ.get("WIREWITNESS_RUNNER")
    command = [Path(runner).resolve(), file] if runner else [file]
    # A misplaced executable that ignores stdin and always succeeds must
    # never issue receipts. This complete frame requests discovery.
    try:
        execute(command, data=b"771 1\n1 0 0 0 1 1\n", timeout=budget.remaining(), silent=True)
    except ProcessFailure as exc:
        if exc.code != 1:
            raise Error(f"Replay self-test expected rejection, received status {exc.code}.") from exc
    else:
        raise Error("Replay checker unexpectedly accepted a discovery request. No verdict.")
    try:
        execute(command, data=data, timeout=budget.remaining(), silent=True)
    except ProcessFailure as exc:
        reason = {1: "rejected the transcript", 2: "reported an input error"}
        detail = reason.get(exc.code, f"exited with status {exc.code}")
        raise Error(f"Rattle replay checker {detail}. No verdict.") from exc
    if digest(file.read_bytes()) != before:
        raise Error("Rattle replay checker changed during execution. No verdict.")
    return before


def transcript(path: Path, kernel: Path | None, timeout: int, max_bytes: int) -> dict:
    """Check a raw transcript independently of the experiment that produced it."""
    file = executable(kernel)
    if file is None and kernel is not None:
        # A standalone replay can use a separate installation. Project
        # certification always requires explicit selection or a sibling.
        file = executable()
    if file is None:
        raise Error("Install wirewitness-replay or set WIREWITNESS_REPLAY to its trusted path")
    if not path.is_file():
        raise Error(f"Expected a regular closed.ww file at {path}")
    with path.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise Limit(f"Transcript exceeds {max_bytes:,} bytes. No verdict.")
    return {
        "format": "wirewitness.replay/1",
        "scope": "transcript",
        "status": "accepted",
        "bytes": len(data),
        "transcript_sha256": digest(data),
        "replay_sha256": check(file, data, Budget(timeout)),
    }
