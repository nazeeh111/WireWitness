#!/usr/bin/env python3
"""Replay a pipeline bundle and prove the complete price curve in AnTT.

The quotation starts from the decoded shift graph. It includes input words,
the reset vector, NANDs, root order, pin occurrences, group costs, timing
and the decoded reporter equations for each selected plan. The step and
sampled claims cover pre-edge reports, post-edge sticky and sampled reset.
The front end, graph translation, physical tap binding and monitor reader
remain trusted. The reader accepts only the fixed small pipeline template.

Use 1–24 stages, at most 16 input bits, 48 NANDs, eight groups, 32 physical
occurrences, total price 128 and delay and additional history up to 24 each.
The compiler and native replay support larger examples.
"""

from __future__ import annotations

from allocation_quote import run
from check_scheduled_quote import LIBRARIES as SCHEDULED
from pipeline_terms import emit
from scan_terms import expect
from stepped_terms import hardware

from wirewitness.allocation import MAX_FILES
from wirewitness.common import digest
from wirewitness.engine import Project, read_files, read_record, verify_artifacts
from wirewitness.pipeline import Pipeline
from wirewitness.spec import load_project

LIBRARIES = {
    **SCHEDULED,
    **{
        f"{name}/src/Lib.antt": f"theory/{name}/Lib.antt"
        for name in ("lags", "budget", "wires", "grouped", "stepped")
    },
    "wires/src/Nand.antt": "kernel/specs/Lib.antt",
}


def replay(config, bundle):
    project = Project(*load_project(config), seconds=420)
    data = read_files(bundle, project.binding, max_files=MAX_FILES)
    expect(len(data["allocation.json"]) <= 1 << 20, "Oversized allocation subject")
    result = Pipeline(project, read_record(data, "allocation.json"), timeout=420)
    verify_artifacts(result, data, 420, measurements=True, viewer=True)
    return (
        result,
        data,
        {
            "binding": project.binding,
            "rattle": result.trees.kernel_hash,
            "questions": len(result.problems),
            **{k: digest(data[k]) for k in ("allocation.json", "closed.ww")},
            "monitors": {p.name: digest(data[p.name + "-monitor.sv"]) for p in result.points},
        },
    )


def source(config, bundle):
    result, data, inputs = replay(config, bundle)
    text, names = hardware(result, data, *emit(result))
    return text, names, inputs


if __name__ == "__main__":
    run(
        __doc__,
        "pipeline",
        lambda args: source(args.project, args.bundle),
        LIBRARIES,
        extensions=("nat",),
    )
