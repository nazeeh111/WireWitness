#!/usr/bin/env python3
"""Corrupt the real SERV bundle in memory and require rejection at the right layer."""

from __future__ import annotations

import argparse
import sys
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import serv_hardware as hw
from check_quote import evidence_json
from check_ring_rejections import elaborate
from check_serv_quote import emit, source, stage
from deps import ROOT, check_source
from scan_terms import expect


def changed(body, old, new):
    expect(body.count(old) == 1, f"Expected one mutation site for {old!r}")
    return body.replace(old, new)


def controls(bundle):
    files = {n: (bundle / n).read_bytes() for n in ("monitor.sv", "attached.sv", "instrumented.sv")}
    model = evidence_json((bundle / "horizon.json").read_bytes())
    ram, wrapper, dut = files.values()
    # Renaming temporary wires and following a forwarding assignment
    # must not change the quoted logic.
    alias = changed(dut, b"ww_taps[2] = i_ibus_cyc", b"ww_taps[2] = o_wb_ibus_cyc")
    expect(hw.flattened(alias) == hw.flattened(dut), "Tap alias changed SERV equations")
    for reader, raw in (
        (hw.monitor, ram + b"module extra; endmodule\n"),
        (hw.monitor, ram.replace(b"posedge clk", b"negedge clk")),
        (hw.monitor, changed(ram, b"memory[cursor] <=", b"if (!clear) memory[cursor] <=")),
        (hw.monitor, changed(ram, b"pending <= candidate;", b"pending <= ~candidate;")),
        (hw.monitor, changed(ram, b"memory[read_slot]", b"memory[cursor]")),
        (hw.attached, changed(wrapper, b".clear(rst)", b".clear(!rst)")),
        (hw.flattened, changed(dut, b".probe(ww_taps)", b".probe(~ww_taps)")),
        (hw.flattened, changed(dut, b"  reg ctrl_misal;", b"  wire ctrl_misal;")),
        (
            hw.flattened,
            changed(
                dut, b"  assign ww_taps[2] =", b"  assign ww_taps[2] = rst;\n  assign ww_taps[2] ="
            ),
        ),
        (hw.flattened, changed(dut, b"ww_taps[2] = i_ibus_cyc", b"ww_taps[2] = ww_taps[2]")),
        (hw.flattened, changed(dut, b"ww_taps[2] = i_ibus_cyc", b"ww_taps[2] = lower_hw[0]")),
        (hw.flattened, dut + b"\x00"),
    ):
        try:
            reader(raw)
        except ValueError:
            continue
        raise AssertionError(f"Reader accepted malformed {reader.__name__}")

    # Swap the two address taps in the original attachment. Although
    # phase uses XOR, the claimed ordering is part of the interface.
    swap = changed(wrapper, b"o_wb_ibus_adr[2], i_ibus_adr[2]", b"i_ibus_adr[2], o_wb_ibus_adr[2]")
    yield emit(model, {**files, "attached.sv": swap}), {"attachment", "tap-order"}

    # Keep the interface unchanged and rewire the flattened phase
    # update and a tap. Both changes are valid scalar netlists.
    flat = changed(dut, b"ww_taps[2] = i_ibus_cyc", b"ww_taps[2] = i_wb_ibus_ack")
    flat = changed(flat, b"rst ? 1'h0", b"rst ? 1'h1")
    yield emit(model, {**files, "instrumented.sv": flat}), {"tap-order", "phase-step"}

    # The metadata should not agree merely because the hardware did.
    wrong = deepcopy(model)
    wrong["plant"]["moves"][0][2] ^= 1
    wrong["ram"]["channel"]["encoder"][0][1] ^= 1
    wrong["ram"]["channel"]["decoder"][0][2] ^= 1
    yield emit(wrong, files), {"plant", "encoder", "decoder"}

    monitor = changed(ram, b"candidate[0] = probe == 3'd1", b"candidate[0] = probe == 3'd0")
    monitor = changed(monitor, b"pending == 2'd1", b"pending == 2'd3")
    monitor = changed(monitor, b"cursor - 6'd62", b"cursor - 6'd61")
    monitor = changed(monitor, b"if (alarm)", b"if (!alarm)")
    yield emit(model, {**files, "monitor.sv": monitor}), {"encoder", "decoder", "geometry", "held"}


def check(bundle, upstream, folder):
    check_source(upstream)
    good, inputs = source(bundle)
    project, files = stage(folder, upstream, good)
    path = project / "src/Lib.antt"
    cache = folder / "cache"
    cache.mkdir()
    try:
        for body, expected in [(good, set()), *controls(bundle)]:
            expect((body == good) == (not expected), "Missing mutation")
            path.write_text(body)
            code, report, m = elaborate(project)
            failures = {
                x["name"]: {e["kind"] for e in x["errors"]}
                for x in m["declaration_reports"]
                if x["status"] == "rejected"
            }
            print("Baseline accepted" if not failures else f"Direct rejections {failures}", flush=True)
            expect(
                code == int(bool(expected))
                and report["verdict"] == ("rejected:user" if expected else "accepted")
                and set(failures) == expected
                and all(kinds == {"TypeMismatch"} for kinds in failures.values())
                and (
                    bool(expected)
                    or (m["kernel_checked"] and report["trust"]["clean"] and not m["counts"]["axioms"])
                ),
                "Unexpected SERV quotation result",
            )
    finally:
        path.write_text(good)
    expect(all(p.read_bytes() == b for p, b in files.items()), "Changed AnTT stage")
    expect(source(bundle) == (good, inputs), "Changed input bundle")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    p.add_argument("--out", type=Path, required=True, help="fresh directory for staging")
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    args = p.parse_args()
    if args.out.resolve().is_relative_to(args.bundle.resolve()):
        p.error("Choose a fresh staging directory outside the bundle")
    args.out.mkdir(parents=True)
    check(args.bundle, args.upstream.resolve(), args.out.resolve())
