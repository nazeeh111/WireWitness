#!/usr/bin/env python3
"""Prove exact recovery or a hidden conflict on a projected one-way channel."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from channel_terms import Quotation
from check_quote import evidence_json, recheck
from deps import ROOT, check_source

THEORY = Path(__file__).resolve().parents[1] / "theory/channel/Lib.antt"


def source(data):
    if len(data) > 4 * 1024 * 1024:
        raise ValueError("Choose a smaller channel table for direct quotation")
    try:
        terms = Quotation(evidence_json(data))
    except (IndexError, TypeError, KeyError, RecursionError) as exc:
        raise ValueError("Malformed channel certificate") from exc
    return THEORY.read_text() + "\n" + "\n".join(terms.source) + "\n", terms.claims


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    data = args.model.read_bytes()
    text, claims = source(data)
    project = folder / "channel"
    (project / "src").mkdir(parents=True)
    (project / "src/Lib.antt").write_text(text)
    config = {"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}}
    settings = json.dumps(config)
    (project / "antt-project.json").write_text(settings)
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    if (
        args.model.read_bytes() != data
        or source(data) != (text, claims)
        or (project / "antt-project.json").read_text() != settings
        or (project / "src/Lib.antt").read_text() != text
    ):
        raise SystemExit("Changed inputs during AnTT replay")
    return {**receipt, "channel_sha256": hashlib.sha256(data).hexdigest()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path, help="channel.json with the projected legal rows")
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument("--out", type=Path, help="save a fresh two-kernel receipt")
    p.add_argument("--keep", type=Path, help="new directory for reading the exact proof source")
    args = p.parse_args()
    if args.keep:
        args.keep.mkdir(exist_ok=False, parents=True)
        result = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-channel-") as temp:
            result = check(args, Path(temp))
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as file:
            file.write(text + "\n")
    print(text)
    print(
        "These claims cover the listed rows. RTL, reachability and hardware require separate checks."
    )


if __name__ == "__main__":
    main()
