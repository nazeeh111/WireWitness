#!/usr/bin/env python3
"""Replay an allocation bundle and quote one small scheduled observer in AnTT.

The active and reset graphs, action projections, explicit rules and case
ROM are concrete terms. The HDL front end, serializer, clocked RTL shell
and wiring stay outside the theorem. The optional minimum concerns data
codes at this purchase with public time and previous sticky available.

Caps for these explicit quotations include eight control states, eight
live registers, three step input bits, five reset input bits, 64 nodes
per graph cone, 32 representative moves and eight menu columns from
at most four paid actions. No projected inputs. Up to three probe pins,
four data codes, eight phases, eight ROM address bits, 64 rules, 96
relation rows, 256 row-drive pairs and 160,000 source bytes. A requested
minimum also requires a packing of depth at most eight.
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from check_access_quote import stage_libraries
from check_quote import recheck
from check_residual_quote import LIBRARIES as RESIDUAL
from deps import REVISION, ROOT, check_source
from scan_terms import expect
from scheduled_terms import CLAIMS, MINIMUM, emit

from wirewitness.allocation import MAX_FILES, Allocation
from wirewitness.common import Error, digest
from wirewitness.engine import Project, read_files, read_record, verify_artifacts
from wirewitness.scheduled import Scheduled
from wirewitness.spec import load_project

LIBRARIES = {
    **{"residual/src/" + name: path for name, path in RESIDUAL.items()},
    **{
        f"{name}/src/Lib.antt": f"theory/{name}/Lib.antt"
        for name in ("access", "sticky", "allocation", "scheduled")
    },
}


def source(config, bundle, *, states=None, minimum=False):
    # Native replay consumes the very bytes from which we extract terms.
    project = Project(*load_project(config), seconds=240)
    data = read_files(bundle, project.binding, max_files=MAX_FILES)
    expect(len(data["allocation.json"]) <= 1 << 20, "Oversized allocation subject")
    result = Allocation(project, read_record(data, "allocation.json"), timeout=240)
    points = [p for p in result.points if isinstance(p.tail, Scheduled) and states in (None, p.states)]
    expect(len(points) == 1, "Expected exactly one scheduled point. Select one with --states K")
    point = points[0]
    monitor = point.name + "-monitor.sv"
    expect(len(data[monitor]) <= 65536, "Oversized scheduled monitor")
    verify_artifacts(result, data, 240, measurements=True, viewer=True)
    text = emit(result.plant, point, data[monitor], result.record["cuts"] if minimum else None)
    return text, {
        "binding": project.binding,
        "point": point.name,
        "rattle": result.trees.kernel_hash,
        "questions": len(result.problems),
        **{k: digest(data[k]) for k in ("allocation.json", "closed.ww", monitor)},
    }


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    claims = CLAIMS + (MINIMUM if args.minimum else [])

    def subject():
        return source(args.project, args.bundle, states=args.states, minimum=args.minimum)

    text, inputs = subject()
    project, contents = stage_libraries(folder, upstream, text, LIBRARIES)
    if args.emit:
        print(f"Replayed {inputs['point']}. Staged {len(claims)} unchecked AnTT claims in {project}")
        return
    cache = folder / "cache"
    cache.mkdir()
    report = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    expect(subject() == (text, inputs), "Changed scheduled proof inputs")
    expect(all(p.read_bytes() == b for p, b in contents.items()), "Changed AnTT stage")
    imports = {p: digest(contents[folder / name]) for name, p in LIBRARIES.items()}
    expect(
        all(digest((ROOT / k).read_bytes()) == v for k, v in imports.items()), "Changed AnTT imports"
    )
    return {**report, "inputs": inputs, "imports": imports, "upstream": REVISION}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("bundle", type=Path)
    p.add_argument("--states", type=int, help="number of scheduled data codes at the requested point")
    p.add_argument("--minimum", action="store_true", help="also require a matching data lower bound")
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner", help="optional AnTT launcher. Use WIREWITNESS_RUNNER for Rattle")
    targets = p.add_mutually_exclusive_group()
    targets.add_argument("--out", type=Path, help="fresh dual-kernel receipt")
    targets.add_argument("--emit", type=Path, help="only stage AnTT sources after native replay")
    args = p.parse_args()
    target = args.emit or args.out
    if target and (
        target.exists()
        or target.is_symlink()
        or target.resolve().is_relative_to(args.bundle.resolve())
    ):
        p.error("Choose a fresh output outside the bundle")
    try:
        if args.emit:
            args.emit.mkdir(parents=True)
            check(args, args.emit.resolve())
            return
        with tempfile.TemporaryDirectory(prefix="ww-scheduled-") as folder:
            report = check(args, Path(folder))
        text = json.dumps(report, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (
        Error,
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        StopIteration,
    ) as exc:
        raise SystemExit(f"Cannot quote scheduled observer. {exc}") from exc


if __name__ == "__main__":
    main()
