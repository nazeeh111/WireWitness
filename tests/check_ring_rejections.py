#!/usr/bin/env python3
"""Require specific AnTT type rejections after changes to the ring equations."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_access_quote import stage
from deps import ROOT, check_source
from scan_terms import expect

CASES = {
    "keep-old-cursor": ("cursor = l.advance r.cursor;", "cursor = r.cursor;", "cursor"),
    "premature-warm": (
        "filled = false; prior = candidate x;",
        "filled = true; prior = candidate x;",
        "before",
    ),
    "lost-fill-on-wrap": (
        "filled = r.filled || l.stop r.cursor;",
        "filled = l.stop r.cursor;",
        "before",
    ),
    "wrong-candidate-sample": (
        "ram = store l r (resolve r.prior x);",
        "ram = store l r (resolve (candidate x) x);",
        "in-flight",
    ),
    "read-after-increment": (
        "readout = r.ram (l.head r.cursor); sticky = (output r false).1 || r.sticky",
        "readout = r.ram (l.head (l.advance r.cursor)); sticky = (output r false).1 || r.sticky",
        "registered",
    ),
    "missing-reset-mask": (
        "output r true = (false, false)",
        "output r true = (r.filled, r.readout)",
        "interrupted",
    ),
    "sticky-does-not-hold": (
        "sticky = (output r false).1 || r.sticky",
        "sticky = (output r false).1",
        "sticky-exact",
    ),
    "off-by-one-wrap": (
        "advance = λ q. (suc q.0 % n, mod-lt (suc q.0) nonempty);",
        "advance = λ q. (suc (suc q.0) % n, mod-lt (suc (suc q.0)) nonempty);",
        "pointer",
    ),
    "aliased-address": (
        "head = λ q. ((q.0 + (n - k)) % n, mod-lt (q.0 + (n - k)) nonempty);",
        "head = λ q. q;",
        "address",
    ),
    "wrong-stop": (
        "stop = λ q. ite (ℕ_discrete q.0 f) true false;",
        "stop = λ q. ite (ℕ_discrete q.0 (suc f)) true false;",
        "circular",
    ),
    "dropped-clear-clock": (
        "execute (clear w ∷ xs) = tick l candidate resolve (execute xs) true w",
        "execute (clear w ∷ xs) = execute xs",
        "restart",
    ),
    "wrong-delay": (
        "event hit (drop (suc k) xs))\n\n    abbrev pub fired",
        "event hit (drop k xs))\n\n    abbrev pub fired",
        "pre-edge",
    ),
    "wrong-capacity": (
        "↔ (prior + suc (suc (suc d)) ≤ n)",
        "↔ (prior + suc (suc d) ≤ n)",
        "depth-iff",
    ),
}


def elaborate(folder):
    run = subprocess.run(
        [
            "antt",
            "report",
            "--declared",
            "--no-cache",
            "--arena-nodes",
            "4194304",
            "--memory-limit",
            "492MiB",
            "-j",
            "1",
            "src",
        ],
        cwd=folder,
        check=False,
        timeout=420,
        capture_output=True,
        env={**os.environ, "ANTT_CACHE_DIR": str(folder.parent / "cache")},
    )
    report = json.loads(run.stdout)
    (item,) = [m for m in report["modules"] if m["name"] == "certificate"]
    expect(not item["counts"]["with_holes"] and not item["stopped"], "Incomplete AnTT check")
    return run.returncode, report, item


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True, help="fresh proof staging directory")
    cli.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    cli.add_argument("--only", action="append", choices=CASES)
    args = cli.parse_args()
    upstream = args.upstream.resolve()
    check_source(upstream)
    good = (ROOT / "theory/ring/Lib.antt").read_text()
    out = args.out.resolve()
    out.mkdir(parents=True)
    project, contents = stage(out, upstream, good)
    (out / "cache").mkdir()
    source = project / "src/Lib.antt"
    code, report, item = elaborate(project)
    expect(
        code == 0
        and report["verdict"] == "accepted"
        and report["trust"]["clean"]
        and item["kernel_checked"]
        and not item["counts"]["axioms"],
        "Unmodified ring theory was rejected",
    )
    try:
        for name in args.only or CASES:
            old, change, goal = CASES[name]
            expect(good.count(old) == 1, f"Missing mutation site for {name}")
            source.write_text(good.replace(old, change))
            code, report, item = elaborate(project)
            direct = {
                d["name"]: {e["kind"] for e in d["errors"]}
                for d in item["declaration_reports"]
                if d["status"] == "rejected"
            }
            # Skipped dependents never count as direct rejections.
            kind = "BoundaryMismatch" if goal == "sticky-exact" else "TypeMismatch"
            # The raw probe theorem compares the delayed answer to an
            # independently indexed pair. Require its failure as well.
            if name == "wrong-delay":
                expect(
                    direct.pop("agreement", None) == {"BoundaryMismatch"},
                    "The incorrect delay escaped the raw-pair comparison",
                )
            expect(
                code == 1
                and report["verdict"] == "rejected:user"
                and direct.get(goal) == {kind}
                and all(err == {kind} for err in direct.values()),
                f"Expected a direct rejection at {goal}, got {direct}",
            )
            print(name, goal, flush=True)
    finally:
        source.write_text(good)
    expect(all(p.read_bytes() == body for p, body in contents.items()), "Changed AnTT stage")
    expect((ROOT / "theory/ring/Lib.antt").read_text() == good, "Changed ring source")


if __name__ == "__main__":
    main()
