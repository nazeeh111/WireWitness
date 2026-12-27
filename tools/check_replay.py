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
from mailbox_monitor import extend_mailbox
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


MAILBOX_CLAIMS = (
    "decimal?-sound",
    "mail-decoded",
    "mail-shapes",
    "mail-verdicts",
    "mail-optimal",
    "mail-direct",
    "mail-accepted",
    "mail-optimum",
    "mail-unique",
    "mail-trigger",
    "mail-dropped",
    "mail-wrong-price",
    "mail-wrong-witness",
    "mail-wrong-root",
)

TRANSCRIPT = "docs/evidence/mailbox/closed.ww"
FRAGMENTS = ("DecimalCheck", "Mailbox", "Verify", "Choice", "Rejections")


def mailbox():
    files = {p: (ROOT / p).read_bytes() for p in (*PURE, "tools/replay_sources.py")}
    imports = "from native.Bool use eqb, leb, ltb, ltb-eq-true_iff, eqb-eq-true_iff, leb-eq-true_iff\n"
    shared = imports + specification(files)
    names = [f"theory/mailbox/{name}.antt" for name in FRAGMENTS]
    files.update({path: (ROOT / path).read_bytes() for path in (*names, TRANSCRIPT)})
    raw = files[TRANSCRIPT]
    if len(raw) != 2013:
        raise ValueError("The archived mailbox proof has changed")
    # Byte values only. The model, item boundaries and expected claims are
    # authored in AnTT. There is no host-side decimal or frame parser here.
    chunks = ("[ " + ", ".join(str(b) for b in raw[i : i + 64]) + " ]" for i in range(0, len(raw), 64))
    literal = "\nabbrev pub mail-bytes : List ℕ\nmail-bytes =\n    " + " ++\n    ".join(chunks) + "\n"
    text = shared + files[names[0]].decode() + literal
    text += "".join("\n" + files[path].decode() for path in names[1:])
    return extend_mailbox((text, MAILBOX_CLAIMS, hashes(files)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mailbox",
        action="store_true",
        help="prove the literal mailbox frame, monitor and minimum conformance test",
    )
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument("--core", default="antt-core")
    parser.add_argument("--runner", type=Path, help="optional trusted AnTT launcher")
    dest = parser.add_mutually_exclusive_group()
    dest.add_argument("--out", type=Path, help="fresh path for a dual-kernel receipt")
    dest.add_argument("--emit", type=Path, help="write just the AnTT source to a fresh file")
    args = parser.parse_args()
    build = mailbox if args.mailbox else subject
    if args.emit:
        args.emit.parent.mkdir(parents=True, exist_ok=True)
        with args.emit.open("x", encoding="utf-8") as f:
            f.write(build()[0])
        print(f"Wrote {args.emit} for inspection. No check performed.")
        return
    if args.out and (args.out.exists() or args.out.is_symlink()):
        parser.error("Choose a fresh output")
    with tempfile.TemporaryDirectory(prefix="ww-replay-") as folder:
        report = verify(args, Path(folder), build, {}, ("nat",))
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
