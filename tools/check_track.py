#!/usr/bin/env python3
"""Reify a projected clock system, a concrete monitor and its adversarial evidence."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from check_antt import sha
from check_quote import recheck
from deps import ROOT, check_source
from stream_terms import Quotation

THEORY = ROOT / "theory/src/Lib.antt"
FINITE = ROOT / "theory/finite"


def source(data):
    if len(data) > 4 * 1024 * 1024:
        raise ValueError("Choose a smaller tracking table for direct quotation")
    try:
        terms = Quotation(json.loads(data))
    except (IndexError, TypeError, KeyError) as exc:
        raise ValueError("Malformed tracking certificate") from exc
    theory = THEORY.read_text()
    if "finite-window" in terms.claims:
        # Extend the final module with the rank and finite search proofs.
        theory = (FINITE / "Imports.antt").read_text() + theory + (FINITE / "Suffix.antt").read_text()
    return theory + "\n" + "\n".join(terms.source) + "\n", terms.claims


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    data = args.model.read_bytes()
    text, claims = source(data)
    project = folder / "clock"
    (project / "src").mkdir(parents=True)
    (project / "src/Lib.antt").write_text(text)
    config = {"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}}
    (project / "antt-project.json").write_text(json.dumps(config))
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    if args.model.read_bytes() != data or source(data) != (text, claims):
        raise SystemExit("Changed inputs during AnTT replay")
    return {**receipt, "track_sha256": sha(args.model)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path, help="track.json from a replayed continuous monitor")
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
        with tempfile.TemporaryDirectory(prefix="ww-track-") as temp:
            result = check(args, Path(temp))
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as file:
            file.write(text + "\n")
    print(text)
    print(
        "These claims cover the projected table. Use ww track --replay for the source, input witnesses and price checks."
    )


if __name__ == "__main__":
    main()
