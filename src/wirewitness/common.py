"""Shared failure types, tool boundaries and deterministic file encodings."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path


class Error(Exception):
    """Actionable diagnostic at the command line or in the studio."""


class ProcessFailure(Error):
    """Nonzero exit, retaining the final stdout record separately from diagnostics."""

    def __init__(self, message, code, final):
        super().__init__(message)
        self.code = code
        self.final = final


class Limit(Error):
    """Finite resources ran out. This never means observable or impossible."""


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Error(f"Duplicate JSON key {key!r}")
        result[key] = value
    return result


def nonfinite(value):
    raise Error(f"Nonfinite JSON value {value!r}")


def parse_json(text: str):
    try:
        return json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)
    except json.JSONDecodeError as exc:
        raise Error(f"Invalid JSON at line {exc.lineno}, column {exc.colno}. {exc.msg}") from exc


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise Error(f"Cannot find {name!r} on PATH. Run wirewitness doctor to inspect the toolchain.")
    return path


def execute(args, *, cwd=None, data=None, timeout=90, log: Path | None = None, silent=False) -> str:
    env = None
    if cwd:
        name = Path(args[0]).name
        if name.startswith("nextpnr"):
            env = {**os.environ, "HOME": "."}
        elif name == "yosys":
            # The ABC bridge can split a temporary pathname at spaces
            # when it emits its own Yosys script. Keep its files local
            # to this job and use relative names even in a spaced cwd.
            env = {**os.environ, "TMPDIR": "."}
    try:
        process = subprocess.run(
            [os.fspath(x) for x in args],
            cwd=cwd,
            capture_output=True,
            timeout=timeout,
            input=data,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise Limit(f"{Path(args[0]).name} exceeded {timeout:g} seconds. No verdict.") from exc
    except OSError as exc:
        raise Error(f"Could not start {args[0]}. {exc}") from exc
    if silent and (process.stdout or process.stderr):
        raise Error(f"Unexpected output from {Path(args[-1]).name}. No verdict.")
    stdout = process.stdout.decode(errors="replace")
    stderr = process.stderr.decode(errors="replace")
    if log:
        log.write_text(stdout + stderr, encoding="utf-8")
    if process.returncode:
        detail = (stderr or stdout).strip()
        if len(detail) > 2400:
            detail = detail[:800] + "\n…\n" + detail[-1500:]
        raise ProcessFailure(
            f"{Path(args[0]).name} exited {process.returncode}.\n{detail}",
            process.returncode,
            stdout.rstrip().rsplit("\n", 1)[-1],
        )
    return stdout


class Budget:
    """Wall deadline and explicit combinatorial limits, shared across a query."""

    def __init__(self, seconds=90.0, max_calls=8000, max_nodes=250000, max_leaves=100000):
        self.start = time.monotonic()
        self.seconds = seconds
        self.calls = 0
        self.max_calls = max_calls
        self.max_nodes = max_nodes
        self.max_leaves = max_leaves
        self.branches = 0

    def remaining(self) -> float:
        left = self.start + self.seconds - time.monotonic()
        if left <= 0:
            raise Limit(f"Analysis exceeded {self.seconds:g} seconds. No verdict.")
        return left

    def call(self):
        self.calls += 1
        if self.calls > self.max_calls:
            raise Limit(
                f"Exceeded {self.max_calls} solver calls. Narrow the cone or shorten the window."
            )
        return self.remaining()
