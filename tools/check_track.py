#!/usr/bin/env python3
"""Reify a projected clock system, a concrete monitor and its adversarial evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from check_quote import evidence_json, recheck
from deps import ROOT, check_source
from restart_terms import extend
from stream_terms import Quotation

THEORY = ROOT / "theory/src/Lib.antt"
FINITE = ROOT / "theory/finite"
RESTART = ROOT / "theory/restart"


def source(data, monitor=None):
    if len(data) > 4 * 1024 * 1024:
        raise ValueError("Choose a smaller tracking table for direct quotation")
    if monitor is not None and len(monitor) > 1024 * 1024:
        raise ValueError("Use a generated monitor no larger than 1 MiB")
    try:
        model = evidence_json(data)
        terms = Quotation(model)
        if monitor is not None:
            extend(terms, model, monitor)
    except (IndexError, TypeError, KeyError) as exc:
        raise ValueError("Malformed tracking certificate") from exc
    theory = THEORY.read_text()
    if "finite-window" in terms.claims:
        # Extend the final module with the rank and finite search proofs.
        theory = (FINITE / "Imports.antt").read_text() + theory + (FINITE / "Suffix.antt").read_text()
    if monitor is not None:
        theory = (
            (RESTART / "Imports.antt").read_text() + theory + (RESTART / "Suffix.antt").read_text()
        )
        if "recurrence" in model:
            theory += (RESTART / "Arithmetic.antt").read_text()
    return theory + "\n" + "\n".join(terms.source) + "\n", terms.claims


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    data = args.model.read_bytes()
    monitor = args.monitor.read_bytes() if args.monitor else None
    text, claims = source(data, monitor)
    project = folder / "clock"
    (project / "src").mkdir(parents=True)
    (project / "src/Lib.antt").write_text(text)
    config = {"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}}
    (project / "antt-project.json").write_text(json.dumps(config))
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    if (
        args.model.read_bytes() != data
        or (args.monitor and args.monitor.read_bytes() != monitor)
        or source(data, monitor) != (text, claims)
    ):
        raise SystemExit("Changed inputs during AnTT replay")
    return {
        **receipt,
        "track_sha256": hashlib.sha256(data).hexdigest(),
        **({"monitor_sha256": hashlib.sha256(monitor).hexdigest()} if monitor is not None else {}),
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path, help="track.json from a replayed continuous monitor")
    p.add_argument(
        "--monitor",
        type=Path,
        help="also quote the generated monitor.sv logic and check shared reset behavior",
    )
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
    if args.monitor:
        print(
            "Restart results use the quoted monitor operations and the reset semantics of the generated wrapper."
        )
    print(
        "These claims cover the projected table. Use ww track --replay for the source, input witnesses and price checks."
    )


if __name__ == "__main__":
    main()
