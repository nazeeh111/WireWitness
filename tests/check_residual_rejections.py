#!/usr/bin/env python3
"""Challenge the two compact residual quotations with syntax and semantic edits."""

import argparse
import os
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_residual_quote import read, source, stage
from deps import ROOT, check_source
from residual_terms import render

from wirewitness.common import digest


def edit(raw, old, new):
    if old not in raw:
        raise SystemExit(f"Missing mutation site {old!r}")
    return raw.replace(old, new, 1)


def grammar(m, g, r, rtl, shift):
    broken = deepcopy(r)
    broken["encoder"][0][1] = 0
    choices = [
        (m, g, broken, rtl, shift),
        (m, {**g, "root": True}, r, rtl, shift),
        (m, g, {**r, "roots": [0]}, rtl, shift),
        (m, g, {**r, "representatives": []}, rtl, shift),
        (m, g, r, rtl, edit(shift, b"posedge clk", b"negedge clk")),
    ]
    for old, new in (
        (b"posedge clk", b"negedge clk"),
        (b"posedge clk", b"posedge clk or posedge clear"),
        (b"default: update", b"default: code"),
        (b"update[0]", b"update[1]"),
        (b"= choice_1;", b"= choice_01;"),
        (b"endmodule", b"assign alarm = 1;\nendmodule"),
    ):
        choices.append((m, g, r, edit(rtl, old, new), shift))
    for args in choices:
        try:
            render(*args)
        except ValueError:
            continue
        raise SystemExit("Unsupported residual record or RTL accepted")
    print(len(choices), "malformed inputs rejected by reader", flush=True)


def altered(m, g, r, rtl, shift):
    # Keep all syntax supported. Demand errors at independent definitions
    # so a parser error or failed dependency cannot masquerade as a mismatch.
    rec = deepcopy(r)
    graph = deepcopy(g)
    if m["delay"] == 1:
        # Change only the successor of one AXI edge. Also invert an old
        # shift input to check that the baseline RTL is read independently.
        rec["step"][0][1] ^= 2
        shift = edit(shift, b"past_1 <= probe", b"past_1 <= ~probe")
    else:
        graph["root"] *= -1
    rec["representatives"][1] = rec["representatives"][0]
    t = rec["tests"][-1]
    t[1], t[2] = t[2], t[1]
    w = m["data_bits"]
    fill = m["delay"] + m.get("previous_samples", 0)
    threshold = f"fill >= {fill.bit_length()}'d".encode()

    def status(raw):
        raw = edit(raw, threshold + str(fill).encode(), threshold + str(fill - 1).encode())
        return edit(raw, b"sticky <= 1'b1", b"sticky <= 1'b0")

    rtl = edit(status(rtl), f" : {w + 1}'d0;".encode(), f" : {w + 1}'d1;".encode())
    rtl = edit(rtl, f"code <= clear ? {w}'d0".encode(), f"code <= clear ? {w}'d1".encode())
    return render(m, graph, rec, rtl, status(shift))[0]


def exercise(bundle, shift, upstream, antt, keep):
    original, claims, inputs = source(bundle, shift)
    model, m, _, rtl, _, reference = read(bundle)
    if shift is None and reference is None:
        raise SystemExit("This bundle needs --shift to test the original monitor")
    args = (
        m,
        model["compact"]["detector"],
        model["memory"],
        rtl,
        read(shift)[3] if shift else reference,
    )
    if render(*args) != (original, claims) or source(bundle, shift) != (original, claims, inputs):
        raise SystemExit("Unstable residual quotation")
    grammar(*args)
    required = [
        "one-step",
        "covered",
        "tested",
        "wired",
        "counter",
        "sampled-reset",
        "sticky-law",
        "shift-wiring",
    ]
    if keep:
        if any(keep.resolve().is_relative_to(p.resolve()) for p in (bundle, shift) if p):
            raise SystemExit("Use a fresh output outside the inputs")
        keep.mkdir(parents=True)
    with nullcontext(keep) if keep else tempfile.TemporaryDirectory(prefix="ww-mutations-") as root:
        folder = Path(root).resolve()
        for key, text in (("original", original), ("altered", altered(*args))):
            project, _ = stage(folder / key, upstream, text)
            run = subprocess.run(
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
                cwd=project,
                env={**os.environ, "ANTT_CACHE_DIR": str(folder / "cache")},
                text=True,
                capture_output=True,
                timeout=300,
                check=False,
            )
            log = run.stdout + run.stderr
            if keep:
                (folder / f"{key}.log").write_text(log)
            if key == "original":
                if run.returncode or "0 rejected, 0 with holes" not in log:
                    raise SystemExit("Original rejected\n" + log[:1200])
            else:
                for claim in required:
                    if run.returncode != 1 or not any(
                        f"{kind}: in `{claim}`" in log for kind in ("TypeMismatch", "BoundaryMismatch")
                    ):
                        raise SystemExit(f"Missing expected rejection at {claim}\n{log[:1200]}")
            print(
                key,
                digest(text.encode()),
                "admitted" if key == "original" else "rejected at " + ", ".join(required),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--shift", type=Path)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    parser.add_argument("--antt", default="antt")
    parser.add_argument("--keep", type=Path)
    a = parser.parse_args()
    check_source(a.upstream.resolve())
    exercise(a.bundle, a.shift, a.upstream.resolve(), a.antt, a.keep)
