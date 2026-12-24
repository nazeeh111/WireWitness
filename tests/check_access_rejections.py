#!/usr/bin/env python3
"""Challenge the D=4 AXI-Lite proof or a D=128 implementation extension."""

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
import bank_terms
import ram_terms
from access_terms import emit
from check_access_quote import proof_report, source, stage
from check_quote import evidence_json
from deps import ROOT, check_source
from scan_terms import expect

from wirewitness.common import Error


def mutated(bundle):
    model, report, netlist = (
        (proof_report if name == "report.json" else evidence_json)((bundle / name).read_bytes())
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


def changed(data, before, after):
    expect(data.count(before) == 1, f"Changed monitor shape at {before!r}")
    return data.replace(before, after)


def mutated_bank(bundle, pulse):
    controller, _ = source(bundle)
    model = evidence_json((pulse / "horizon.json").read_bytes())
    rtl = (pulse / "monitor.sv").read_bytes()

    # The parser must recognize the entire fixed wiring. No extra statements,
    # overlapping slices, switched arguments, aliases or alternative clock.
    for before, after in (
        (b"posedge clk", b"negedge clk"),
        (b"candidate, confirm", b"confirm, candidate"),
        (b"state, resolve, feed", b"state, feed, resolve"),
        (b"NEXT_1[{state, feed}]", b"NEXT_0[{state, feed}]"),
        (b"ww_memory[5:4]", b"ww_memory[4:3]"),
        (b"following[85:84]", b"following[84:83]"),
        (b"ww_memory[5:4], carry_2", b"ww_memory[5:4], carry_1"),
        (b"valid && carry_43", b"valid && carry_42"),
        (b"ww_memory <= 0;", b"ww_memory <= 1;"),
        (b"sticky <= 0;", b"sticky <= 0; sticky <= 1;"),
        (b"8'h92", b"8'h192"),
        (b"8'h92", b"8'hx2"),
        (b"endmodule\n", b"endmodule\nmodule another; endmodule\n"),
    ):
        bad = changed(rtl, before, after)
        try:
            bank_terms.decode(bad)
        except ValueError:
            continue
        raise AssertionError(f"Pulse reader accepted {after!r}")

    # Well-formed, wrong values make it through the reader. Also change the
    # nominal state count by one and substitute a moving edge for the hold.
    bad = rtl
    for before, after in (
        (b"probe == 3'd6", b"probe == 3'd5"),
        (b"8'haa", b"8'hab"),
        (b"4'ha", b"4'hb"),
        (b"4'h8", b"4'h0"),
        (b"8'h14", b"8'h1c"),
        (b"if (alarm) sticky", b"if (!alarm) sticky"),
    ):
        bad = changed(bad, before, after)
    wrong = deepcopy(model)
    wrong["pulse"]["counts"][-1] -= 1
    wrong["pulse"]["hold"] = wrong["pulse"]["cycle"][0]
    yield (
        "Pulse pins, masks, sticky, count and cycle",
        bank_terms.emit(controller, wrong, bad),
        {
            "bank-taps",
            "first-law",
            "second-law",
            "triple-law",
            "triple-padding",
            "bank-sticky",
            "bank-count",
            "bank-cycle",
        },
    )

    bad = changed(rtl, b"if (clear) begin", b"if (!clear) begin")
    bad = changed(bad, b"fill < 8'd128", b"fill < 8'd127")
    terms = bank_terms.emit(controller, model, bad)
    terms = changed(terms, "price (suc (suc k)) = two", "price (suc (suc k)) = one")
    yield (
        "Clear priority, counter saturation and local bit price",
        terms,
        {"bank-reset", "bank-registers", "lockstep", "counted", "stable", "short-prices"},
    )

    # Reverse the following field in the decoded equations while preserving
    # every local table, the global widths and the assignment skeleton.
    terms = bank_terms.emit(controller, model, rtl)
    yield (
        "Swapped low and high bits of each two-bit register",
        changed(
            terms,
            "(tail.0, (pair.1.0, (pair.1.1.0, tail.1)))",
            "(tail.0, (pair.1.1.0, (pair.1.0, tail.1)))",
        ),
        {"tail-wired"},
    )


def mutated_ram(bundle, pulse, ram):
    bank, _ = source(bundle, pulse)
    rtl = (ram / "monitor.sv").read_bytes()

    # Only the discarded mapping record can contain finite decimals.
    expect(
        proof_report(b'{"mapping":{"mhz":207.039},"delay":128}') == {"delay": 128},
        "Mapping leaked into proof inputs",
    )
    for invalid in (b'{"delay":128.0}', b'{"mapping":1e999}', b'{"x":1,"x":1}', b'{"mapping":NaN}'):
        try:
            proof_report(invalid)
        except (Error, ValueError):
            continue
        raise AssertionError(f"RAM reader accepted ambiguous report {invalid!r}")

    # In particular the RAM access must also happen on a clear edge.
    for before, after in (
        (b"wire [6:0] read_slot", b"wire [7:0] read_slot"),
        (b"reg memory [0:127]", b"reg memory [0:126]"),
        (b"cursor - 7'd126", b"cursor - 7'd128"),
        (b"memory[cursor] <=", b"if (!clear) memory[cursor] <="),
        (b"delayed <= memory[read_slot]", b"delayed <= memory[cursor]"),
        (b"pending <= candidate", b"pending <= !clear && candidate"),
        (b"cursor <= 0;", b"cursor <= 1;"),
        (b"reg delayed;", b"reg delayed = 0;"),
        (b"posedge clk) begin\n        pending", b"negedge clk) begin\n        pending"),
        (b"endmodule\n", b"endmodule\nmodule extra; endmodule\n"),
    ):
        bad = changed(rtl, before, after)
        try:
            ram_terms.decode(bad)
        except ValueError:
            continue
        raise AssertionError(f"RAM reader accepted {after!r}")

    bad = rtl
    for before, after in (
        (b"3'd6", b"3'd5"),
        (b"7'd126", b"7'd125"),
        (b"!clear && warmed", b"clear && warmed"),
        (b"if (clear)", b"if (!clear)"),
        (b"if (alarm)", b"if (!alarm)"),
    ):
        bad = changed(bad, before, after)
    yield (
        "RAM read distance, pin, clear, mask and sticky",
        ram_terms.emit(bank, bad),
        {"ram-literals", "ram-taps", "ram-mask", "ram-clear-edge", "ram-latch"},
    )

    bad = changed(rtl, b"7'd127", b"7'd126")
    bad = changed(bad, b"pending && confirm", b"!pending && confirm")
    bad = changed(bad, b"valid && delayed", b"valid && !delayed")
    yield (
        "RAM startup, stored bit and readout",
        ram_terms.emit(bank, bad),
        {"ram-literals", "ram-taps", "ram-mask"},
    )

    bad = changed(rtl, b"cursor + 1'b1", b"cursor + 1'b0")
    bad = changed(bad, b"confirm = probe == 3'd0", b"confirm = probe == 3'd1")
    terms = ram_terms.emit(bank, bad)
    terms = changed(terms, "raw-states = b1 (", "raw-states = b2 (")
    terms = changed(terms, "fire = (six-word, idle-word);", "fire = (idle-word, idle-word);")
    yield (
        "RAM stride, confirmation and raw lower bound",
        terms,
        {"ram-literals", "ram-taps", "raw-count", "unrestricted-cycle"},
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
    p.add_argument("--pulse", type=Path, help="test the D=128 pulse bank on this controller")
    p.add_argument("--ram", type=Path, help="test the D=128 RAM comparison with --pulse")
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    args = p.parse_args()
    if args.ram is not None and args.pulse is None:
        p.error("--ram requires --pulse on the same design")
    upstream = args.upstream.resolve()
    check_source(upstream)
    clean, inputs = source(args.bundle, args.pulse, args.ram)
    if args.ram is not None:
        cases = mutated_ram(args.bundle, args.pulse, args.ram)
    elif args.pulse is not None:
        cases = mutated_bank(args.bundle, args.pulse)
    else:
        cases = mutated(args.bundle)
    for label, body, expected in cases:
        print(label, flush=True)
        expect(body != clean, "Missing mutation")
        with tempfile.TemporaryDirectory(prefix="ww-legal-") as name:
            folder = Path(name)
            project, _ = stage(folder, upstream, body, args.pulse, args.ram)
            cache = folder / "cache"
            cache.mkdir()
            reject(project, cache, expected)
    expect(source(args.bundle, args.pulse, args.ram) == (clean, inputs), "Changed source bundle")


if __name__ == "__main__":
    main()
