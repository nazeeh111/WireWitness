"""Build the small scheduled reporters, replay their bundles and check the emitted ROMs."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "src")]
from test_allocation_oracle import fixtures

from wirewitness.allocation import Allocation
from wirewitness.engine import Project
from wirewitness.spec import load_project, require

HIDDEN = """module sample(input clk, rst, x, y, output reg p, q, output wire d, z);
    assign d = x && y;
    assign z = p && q;
    always @(posedge clk) begin
        p <= rst ? x : d;
        q <= rst ? 0 : p;
    end
endmodule
"""


def examples():
    for name, d, h, cfg, rtl, _, _ in fixtures():
        if name in ("time", "feedback", "combined", "same_bits"):
            yield name, d, h, cfg, rtl + "\n"
        if name == "same_bits":
            # Two reset states and four drives. Three drives are legal,
            # two of which have identical effects on the entire menu.
            yield "constrained", d, h, {**cfg, "assume": ["!x || y"]}, HIDDEN


def check(out, *, prove=False):
    out.mkdir(parents=True)
    receipts = {}
    for name, d, h, cfg, rtl in examples():
        wd = out / name
        wd.mkdir()
        project = wd / "project.json"
        bundle = wd / "curve"
        project.write_text(json.dumps(cfg, indent=2) + "\n")
        (wd / "sample.sv").write_text(rtl)
        p = Project(*load_project(project))
        a = Allocation(p, delay=d, history=h)
        a.certify()
        a.validate()
        a.save(bundle)
        b = Allocation.replay(p, bundle)
        require(a.report() == b.report() and a.complete, f"Unexpected replay of {name}")
        points = [x for x in a.report()["points"] if x["monitor"]["kind"] == "scheduled"]
        require(
            len(points) == 1 and points[0]["states"] == (3 if d == 2 else 2),
            f"Changed schedule on {name}",
        )
        print(name, points[0]["name"], points[0]["monitor"], flush=True)
        if prove:
            dest = wd / "receipt.json"
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    ROOT / "tools/check_scheduled_quote.py",
                    project,
                    bundle,
                    "--minimum",
                    "--out",
                    dest,
                ],
                check=True,
                timeout=600,
                stdout=subprocess.DEVNULL,
            )
            receipts[name] = json.loads(dest.read_bytes())
    if prove:
        wd = out / "same_bits"
        subprocess.run(
            [
                sys.executable,
                "-B",
                ROOT / "tests/check_scheduled_rejections.py",
                wd / "project.json",
                wd / "curve",
            ],
            check=True,
            timeout=900,
        )
        (out / "schedules.json").write_text(json.dumps(receipts, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--out", type=Path, required=True, help="fresh directory for the five projects and results"
    )
    cli.add_argument(
        "--prove", action="store_true", help="also run both AnTT kernels and nine altered proofs"
    )
    args = cli.parse_args()
    check(args.out.resolve(), prove=args.prove)
