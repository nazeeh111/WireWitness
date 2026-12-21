#!/usr/bin/env python3
"""Exercise the filter reader, then re-manifest two sets of false claims for AnTT."""

import argparse
import os
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_filter_quote import source, stage
from deps import ROOT, check_source
from filter_rtl_terms import exposed, monitor

from wirewitness.common import canonical, digest
from wirewitness.engine import read_files, read_record, write_files


def change(raw, old, new):
    if old not in raw:
        raise SystemExit(f"Missing mutation site {old!r}")
    return raw.replace(old, new, 1)


def layout(files):
    rtl, wrapper = files["monitor.sv"], files["instrumented.sv"]
    cases = [
        (monitor, rtl, b"posedge clk", b"negedge clk"),
        (monitor, rtl, b"posedge clk", b"posedge clk or posedge clear"),
        (monitor, rtl, b"[1:0] probe", b"[2:0] probe"),
        (monitor, rtl, b"fill <=", b"fill ="),
        (monitor, rtl, b"gate_7 &", b"gate_9 &"),
        (monitor, rtl, b"endmodule", b"assign valid = 1;\nendmodule"),
        (exposed, wrapper, b".clear(!rst_ni)", b".clear(rst_ni)"),
        (exposed, wrapper, b"negedge rst_ni", b"posedge rst_ni"),
        (exposed, wrapper, b"~filter_i;", b"~_06_;"),
        (exposed, wrapper, b"~filter_i;", b"~unknown;"),
        (exposed, wrapper, b"_reg[0] ;", b"_reg[0];"),
        (
            exposed,
            wrapper,
            b"assign filter_synced = filter_i;",
            b"assign filter_synced = filter_i; //",
        ),
    ]
    for parse, raw, old, new in cases:
        edited = change(raw, old, new)
        try:
            parse(edited, 0)
        except ValueError:
            continue
        raise SystemExit(f"Unsupported layout accepted for {new!r}")
    print(len(cases), "unsupported layouts rejected by reader", flush=True)


def hardware(files, model, report, delay):
    # Each modification targets a separate theorem. The active rows, monitor
    # logic and DUT must agree even at drives absent from the cited paths.
    model["plant"]["moves"][63][2] ^= 1
    report["bands"][0]["minimum_history"] = 2
    if delay:
        model["compact"]["detector"]["root"] *= -1
        files["instrumented.sv"] = change(files["instrumented.sv"], b"1'h0;", b"1'h1;")
        files["monitor.sv"] = change(files["monitor.sv"], b"sticky <= 1'b1", b"sticky <= 1'b0")
    else:
        files["instrumented.sv"] = change(
            files["instrumented.sv"], b"? ww_taps[1] : filter_i", b"? filter_i : ww_taps[1]"
        )
        files["monitor.sv"] = change(files["monitor.sv"], b"past_0[1:0]", b"past_0[2:1]")


def conflicts(files, model, report, delay):
    # The paths still reference existing rows. Break the endpoint of the
    # future loop, the past loop boundary and the short mark separately.
    a, b, c = model["frontier"]["witnesses"]
    a["bad"][-1] = a["clear"][-1] = 2
    b["past_loop_end"] = 2
    c["clear"][-1] = c["bad"][-1]
    report["bands"][0]["cost"] = 5
    for row, shown in zip((a, b, c), report["witnesses"], strict=True):
        shown["past_loop_end"] = row["past_loop_end"]
        for side, path in zip(("bad", "clear"), shown["paths"], strict=True):
            path["moves"] = row[side]


def altered(bundle, folder, binding, mutate):
    for i in (0, 1):
        name = f"bypass{i}"
        files = read_files(bundle / name, binding)
        model, report = (read_record(files, k) for k in ("horizon.json", "report.json"))
        mutate(files, model, report, i)
        files["horizon.json"], files["report.json"] = canonical(model), canonical(report)
        write_files(folder / name, binding, files)
    return source(folder)[0]


def exercise(bundle, upstream, antt, keep):
    original, claims, inputs = source(bundle)
    if (original, claims, inputs) != source(bundle):
        raise SystemExit("Nondeterministic filter quotation")
    binding = inputs["binding"]
    layout(read_files(bundle / "bypass0", binding))
    cases = [
        (None, ()),
        (
            hardware,
            (
                "table-bound",
                "dut-reset",
                "exposed",
                "circuit-binding",
                "fast-logic",
                "lag-logic",
                "prices",
            ),
        ),
        (conflicts, ("without-store", "without-input", "short", "free-loop", "prices")),
    ]
    if keep:
        if keep.resolve().is_relative_to(bundle):
            raise SystemExit("Choose a fresh output outside the bundles")
        keep.mkdir(parents=True)
    with nullcontext(keep) if keep else tempfile.TemporaryDirectory(prefix="ww-filter-test-") as out:
        root = Path(out).resolve()
        project, _ = stage(root, upstream, original)
        for mutate, required in cases:
            name = mutate.__name__ if mutate else "original"
            text = altered(bundle, root / name, binding, mutate) if mutate else original
            if mutate and text == original:
                raise SystemExit(f"{name} never reached AnTT")
            (project / "src/Lib.antt").write_text(text)
            if keep and mutate:
                (root / f"{name}.antt").write_text(text)
            result = subprocess.run(
                [
                    antt,
                    "check",
                    "--no-cache",
                    "--arena-nodes",
                    "4194304",
                    "--memory-limit",
                    "384MiB",
                    "-j",
                    "1",
                    "src",
                ],
                env={**os.environ, "ANTT_CACHE_DIR": str(root / "cache")},
                cwd=project,
                capture_output=True,
                text=True,
                timeout=300,
                check=False,
            )
            log = result.stdout + result.stderr
            if keep:
                (root / f"{name}.log").write_text(log)
            if not required:
                if result.returncode or "0 rejected, 0 with holes" not in log:
                    raise SystemExit(f"Unchanged filter failed\n{log[:1200]}")
            else:
                for claim in required:
                    if result.returncode != 1 or not any(
                        f"{error}: in `{claim}`" in log
                        for error in ("TypeMismatch", "BoundaryMismatch")
                    ):
                        raise SystemExit(f"{name} missed {claim}\n{log[:1200]}")
            print(
                name,
                digest(text.encode()),
                "rejected at " + ", ".join(required) if required else "admitted",
                flush=True,
            )
        if keep:
            (project / "src/Lib.antt").write_text(original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument(
        "--keep", type=Path, help="new directory for retained mutations and diagnostics"
    )
    args = parser.parse_args()
    upstream = args.upstream.resolve()
    check_source(upstream)
    exercise(args.bundle.resolve(), upstream, args.antt, args.keep)
