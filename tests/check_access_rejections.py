#!/usr/bin/env python3
"""Reject syntactically valid changes to D=4 AXI-Lite proof inputs."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from access_terms import emit
from check_access_quote import source, stage
from check_quote import evidence_json
from deps import ROOT, check_source
from scan_terms import expect


def mutated(bundle):
    model, report, netlist = (
        evidence_json((bundle / name).read_bytes())
        for name in ("horizon.json", "report.json", "miter.json")
    )
    monitor = report["monitor"]
    graph = netlist["modules"]["ww_exposed"]
    rtl = (bundle / "monitor.sv").read_bytes()

    # A confirmed pulse requires both occupied slots and a suppressed
    # register write. Replace the firing edge with the quiet self-loop.
    claims = emit(model, monitor, rtl, graph)
    for before, after in (
        ("confirm w = not w.0 && not w.1.0 && not w.1.1.0", "confirm w = not w.1.0 && not w.1.1.0"),
        ("fire = witness r-157;", "fire = witness r-168;"),
    ):
        expect(claims.count(before) == 1, "Changed family proof shape")
        claims = claims.replace(before, after)
    yield "Pulse confirmation and return cycle", claims, {"mode-law", "recurrence-cycle"}

    def first(module, cell):
        return next(c for c in module["cells"].values() if c["type"] == cell)

    # Clock substitutions, aliased taps and payload changes must fail before AnTT.
    for name in ("clock", "tap", "payload"):
        g = deepcopy(graph)
        if name == "clock":
            first(g, "$_DFF_P_")["connections"]["C"] = g["ports"]["rst"]["bits"]
        elif name == "tap":
            g["ports"]["ww_taps"]["bits"].reverse()
        else:
            g["ports"]["s_axil_awaddr"]["bits"].pop()
        try:
            emit(model, monitor, rtl, g)
        except ValueError:
            continue
        raise AssertionError(f"Reader accepted {name} substitution")

    # The changed XOR and representative are structurally legal. Shortening
    # both sides preserves alignment and legality but misses one distinction.
    a = deepcopy(model)
    g = deepcopy(graph)
    pivot = first(g, "$_XOR_")
    pivot["type"] = "$_OR_"
    cert = a["access"]
    expect(cert["reduce"][8] == 0 and len(cert["pairs"][0][0]) == 4, "Different packing")
    cert["reduce"][8] = 1
    for side in cert["pairs"][0]:
        side.pop()
    yield (
        "DUT, continuation and code",
        emit(a, monitor, rtl, g),
        {"realized", "complete", "step", "distinct", "wired"},
    )
    b = rtl
    for tag, next_value in (
        (b"probe[2] ? 4'd8 : 4'd0", b"probe[2] ? 4'd10 : 4'd0"),
        (b"if (fill < 3'd4)", b"if (fill < 3'd3)"),
        (b"code <= clear ?", b"code <= !clear ?"),
        (b"if (alarm) sticky", b"if (!alarm) sticky"),
    ):
        expect(b.count(tag) == 1, "Changed hardware shape")
        b = b.replace(tag, next_value)
    yield (
        "Data, startup, reset and sticky",
        emit(model, monitor, b, graph),
        {"wired", "counter", "sampled-reset", "sticky-law"},
    )


def reject(project, cache, expected):
    command = [
        "antt",
        "report",
        "--declared",
        "--no-cache",
        "--arena-nodes",
        "4194304",
        "-j",
        "1",
        "src",
    ]
    result = subprocess.run(
        command,
        cwd=project,
        capture_output=True,
        timeout=420,
        check=False,
        env={**os.environ, "ANTT_CACHE_DIR": str(cache)},
    )
    expect(result.returncode == 1, "Expected an AnTT rejection")
    r = json.loads(result.stdout)
    (m,) = [x for x in r["modules"] if x["name"] == "certificate"]
    errors = {
        x["name"]: {e["kind"] for e in x["errors"]}
        for x in m["declaration_reports"]
        if x["status"] != "skipped"
    }
    print("Direct rejections", errors, flush=True)
    expect(
        r["verdict"] == "rejected:user"
        and set(errors) == expected
        and all(err == {"TypeMismatch"} for err in errors.values())
        and not m["counts"]["with_holes"],
        f"Wrong AnTT rejection {errors}",
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    args = p.parse_args()
    upstream = args.upstream.resolve()
    check_source(upstream)
    clean, inputs = source(args.bundle)
    for label, body, expected in mutated(args.bundle):
        print(label, flush=True)
        expect(body != clean, "Missing mutation")
        with tempfile.TemporaryDirectory(prefix="ww-legal-") as name:
            folder = Path(name)
            project, _ = stage(folder, upstream, body)
            cache = folder / "cache"
            cache.mkdir()
            reject(project, cache, expected)
    expect(source(args.bundle) == (clean, inputs), "Changed source bundle")


if __name__ == "__main__":
    main()
