#!/usr/bin/env python3
"""Reify a same-run read problem and adversary in AnTT, then check both kernels."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from adaptive_terms import adaptive_document
from check_antt import sha
from check_quote import evidence_json, recheck
from deps import ROOT, check_source
from quote import settings


def source(model, lower_only=False):
    if not isinstance(model, dict) or set(model) != {
        "ninputs",
        "gates",
        "legal",
        "event",
        "queries",
        "rows",
        "nodes",
        "claim",
        "tree",
    }:
        raise ValueError("Expected adversary.json from ww resolve")
    kernel = ROOT / "kernel" / "specs" / "Lib.antt"
    theory = ROOT / "theory" / "adaptive" / "Adaptive.antt"
    return adaptive_document(
        kernel.read_text(),
        theory.read_text(),
        **{**model, "tree": None if lower_only else model["tree"]},
    )


def check(args, directory):
    check_source(args.upstream.resolve())
    data = args.model.read_bytes()
    if len(data) > 16 * 1024 * 1024:
        raise ValueError("Choose a smaller example for AnTT reduction")
    model = evidence_json(data)
    text = source(model, args.lower_only)
    folder = directory / "policy"
    (folder / "src").mkdir(parents=True)
    (folder / "src/Lib.antt").write_text(text)
    (folder / "antt-project.json").write_text(json.dumps(settings(args.upstream)))
    cache = directory / "cache"
    cache.mkdir()
    claims = ["adaptive-lower-bound"]
    if model["claim"]:
        claims.append("adaptive-witness")
    if not args.lower_only:
        claims.extend(["adaptive-exact", "adaptive-upper-bound", "adaptive-optimal"])
    result = recheck(folder, cache, args.antt, args.core, args.runner, claims)
    if data != args.model.read_bytes() or text != source(model, args.lower_only):
        raise SystemExit("Inputs changed during AnTT replay")
    return {**result, "adversary_sha256": sha(args.model), "cost": model["claim"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path, help="adversary.json from a resolution bundle")
    p.add_argument(
        "--lower-only", action="store_true", help="skip exhaustive exactness and upper bound"
    )
    p.add_argument("--upstream", type=Path, default=ROOT / "build" / "rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument("--out", type=Path, help="write a fresh receipt")
    p.add_argument("--keep", type=Path, help="new folder for proof source and checker outputs")
    args = p.parse_args()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=False)
        result = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-reads-") as temp:
            result = check(args, Path(temp))
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
