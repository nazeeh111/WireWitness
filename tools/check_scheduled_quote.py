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

from allocation_quote import run
from check_residual_quote import LIBRARIES as RESIDUAL
from scan_terms import expect
from scheduled_terms import CLAIMS, MINIMUM, emit

from wirewitness.allocation import MAX_FILES, Allocation
from wirewitness.common import digest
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


def subject(args):
    text, inputs = source(args.project, args.bundle, states=args.states, minimum=args.minimum)
    return text, CLAIMS + (MINIMUM if args.minimum else []), inputs


def configure(p):
    p.add_argument("--states", type=int, help="number of scheduled data codes at the requested point")
    p.add_argument("--minimum", action="store_true", help="also require a matching data lower bound")


if __name__ == "__main__":
    run(__doc__, "scheduled", subject, LIBRARIES, configure=configure)
