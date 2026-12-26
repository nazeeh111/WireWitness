#!/usr/bin/env python3
"""Require direct AnTT rejections in an actual scheduled observer with feedback and delay."""

import argparse
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_access_quote import stage_libraries
from check_ring_rejections import elaborate
from check_scheduled_quote import LIBRARIES, source
from deps import ROOT, check_source
from scan_terms import expect


def variants(text):
    # Each mutation changes a single value and must fail at the named use.
    for name, prefix, suffix, goals in (
        ("event", r"row q\d+ .* = \(true, .*, ", r", q\d+\)", ["modeled"]),
        ("answer", r"declared t0 = .*, ", r", \(in.*", ["agrees"]),
        ("rom", r"hardware .* = .*, ", r"\)", ["agrees", "transitions"]),
        ("pending", r"item r\d+ .* q\d+, \(", r", .*", ["transitions"]),
        ("feedback", r"item r\d+ .*, ", r"\), q\d+, .*", ["transitions"]),
        ("packing", r"flag = ", "", ["distinct"]),
    ):
        bit = "true" if name in ("rom", "feedback", "pending") else "true|false"
        site = re.search(rf"^{prefix}({bit}){suffix}$", text, re.MULTILINE)
        expect(site, f"Need a delayed firing example for {name}")
        changed = "false" if site[1] == "true" else "true"
        yield name, text[: site.start(1)] + changed + text[site.end(1) :], goals

    reset = re.search(r"^reset q\d+ = true$", text, re.MULTILINE)
    expect(reset, "No quoted reset image")
    yield "reset", text.replace(reset[0], reset[0][:-4] + "false"), ["seeded", "reachable"]

    # Removing a purchased nonconstant group must break both directions.
    purchase = re.search(r"^buy .* = true$", text, re.MULTILINE)
    if purchase:
        yield (
            "purchase",
            text.replace(purchase[0], purchase[0][:-4] + "false"),
            ["observations", "restored"],
        )


def run(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, _ = source(args.project, args.bundle, states=args.states, minimum=True)
    project, contents = stage_libraries(folder, upstream, text, LIBRARIES)
    (folder / "cache").mkdir()
    src = project / "src/Lib.antt"
    rc, report, item = elaborate(project)
    expect(
        rc == 0
        and report["verdict"] == "accepted"
        and report["trust"]["clean"]
        and item["kernel_checked"]
        and not item["counts"]["axioms"],
        "Unmodified quotation was rejected",
    )
    try:
        for name, variant, goals in variants(text):
            src.write_text(variant)
            rc, report, item = elaborate(project)
            direct = {
                d["name"]: {e["kind"] for e in d["errors"]}
                for d in item["declaration_reports"]
                if d["status"] == "rejected"
            }
            expect(
                rc == 1
                and report["verdict"] == "rejected:user"
                and set(goals) <= direct.keys()
                and all(errors == {"TypeMismatch"} for errors in direct.values()),
                f"Expected direct rejections at {goals}, got {direct}",
            )
            print(name, sorted(direct), flush=True)
    finally:
        src.write_text(text)
    expect(all(p.read_bytes() == body for p, body in contents.items()), "Changed AnTT stage")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("bundle", type=Path)
    cli.add_argument("--states", type=int)
    cli.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="ww-bad-schedule-") as folder:
        run(args, Path(folder))
