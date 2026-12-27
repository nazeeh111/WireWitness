#!/usr/bin/env python3
"""Check the replay specification with both AnTT kernels outside Rattle.

This covers decoding and the meanings of the seven frame families.
The system-call log and the entry point are checked during the Rattle build.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from allocation_quote import verify
from deps import ROOT
from replay_sources import PURE, hashes, specification

CLAIMS = (
    "scan-start",
    "scan-digit",
    "scan-end",
    "scan-finish",
    "decimal-unique",
    "port-start",
    "port-step",
    "port-finish",
    "groups-empty",
    "groups-cons",
    "ports-unique",
    "groups-unique",
    "price-base",
    "price-step",
    "prices-unique",
    "account-base",
    "account-step",
    "account-width",
    "account-height",
    "account-unique",
    "read-pick",
    "bind-detector",
    "detector-unique",
    "detector-arity",
    "basis-build",
    "basis-unique",
    "terms-build",
    "terms-unique",
    "accept-table",
    "accept-gap",
    "accept-estimate",
    "accept-offer",
    "cut-bind",
    "typed-bind",
    "rows-unique",
    "bid-unique",
    "subject-unique",
    "close-boolean",
    "accept-invoice",
    "accept-subject",
    "zero-bind",
    "consume-zero",
    "close-empty",
    "close-cons",
    "close-batch",
    "item-unique",
    "items-unique",
    "batch-sound",
    "bytes-bound",
    "bytes-sound",
    "stream-sound",
)


def subject():
    inputs = {path: (ROOT / path).read_bytes() for path in (*PURE, "tools/replay_sources.py")}
    return specification(inputs), CLAIMS, hashes(inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument("--core", default="antt-core")
    parser.add_argument("--runner", type=Path, help="optional trusted AnTT launcher")
    parser.add_argument("--out", type=Path, help="fresh path for a dual-kernel receipt")
    parser.set_defaults(emit=None)
    args = parser.parse_args()
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("Choose a fresh output")
    with tempfile.TemporaryDirectory(prefix="ww-replay-") as folder:
        report = verify(args, Path(folder), subject, {}, ("nat",))
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            f.write(encoded)
    else:
        print(encoded, end="")
    print(f"Checked {len(report['statements'])} replay statements with both AnTT kernels")


if __name__ == "__main__":
    main()
