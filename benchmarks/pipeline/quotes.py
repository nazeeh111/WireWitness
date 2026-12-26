"""Prove prices, sampled monitor equations and an impossible deadline on RTL."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness.allocation import Allocation
from wirewitness.engine import Project
from wirewitness.pipeline import Pipeline
from wirewitness.spec import load_project, require


def inputs(losses=False):
    cfg, sources = load_project(ROOT / "src/wirewitness/examples/denied.json")
    if losses:
        yield "denied", cfg, sources, 5, 2, 1, [(3, 18), (4, 7)]
        yield "shared", cfg, sources, 5, 2, 2, [(4, 18), (5, 7)]
        yield "absent", cfg, sources, 0, 0, 1, []
        gap = {**cfg, "observed": ["lost", "stages[2]"], "candidates": cfg["candidates"][:1]}
        yield "gap", gap, sources, 5, 0, 1, [(3, 7), (5, 0)]
        # Same menu incidence as the 128-stage experiment, with its late
        # tap arriving on the reporting edge. The unmodified RTL is shared.
        small, sources = load_project(ROOT / "integration/filters/vector.json")
        small.update(
            event="filter_i",
            observed=["filter_i", "stored_vector_q[3]"],
            candidates=[
                {"name": "Early", "signals": ["stored_vector_q[0]"], "cost": 1},
                {
                    "name": "Early with tail",
                    "signals": ["stored_vector_q[0]", "stored_vector_q[3]"],
                    "cost": 2,
                },
                {
                    "name": "Late with launch and tail",
                    "signals": ["filter_i", "stored_vector_q[2]", "stored_vector_q[3]"],
                    "cost": 4,
                },
            ],
        )
        yield "filter", small, sources, 3, 2, 1, [(2, 5), (3, 1)]
        return
    yield "denied", cfg, sources, 5, 2, 0, [(2, 11), (3, 7), (5, 0)]
    late = {**cfg, "observed": ["stages[2]"], "candidates": []}
    yield "late", late, sources, 2, 2, 0, []
    yield "zero", cfg, sources, 0, 0, 0, [(0, 0)]
    # This question about the OpenTitan filter concerns its sampled
    # input, independent of the filtered decision.
    c, sources = load_project(ROOT / "integration/filters/vector.json")
    c.update(
        event="filter_i",
        observed=["stored_vector_q[3]"],
        candidates=[
            {"name": "Odd", "signals": ["stored_vector_q[0]", "stored_vector_q[2]"], "cost": 3},
            {"name": "Even", "signals": ["stored_vector_q[1]", "stored_vector_q[3]"], "cost": 8},
        ],
    )
    yield "filter", c, sources, 2, 1, 0, [(0, 8), (1, 3)]


def check(out, prove, losses=False):
    out.mkdir(parents=True)
    receipts = {}
    for name, cfg, files, delay, prior, erasures, expected in inputs(losses):
        wd = out / name
        wd.mkdir()
        config = wd / "inputs.json"
        config.write_text(json.dumps(cfg, indent=2) + "\n")
        for file, body in files.items():
            (wd / file).write_text(body)
        project = Project(*load_project(config), seconds=420)
        curve = Pipeline(project, delay=delay, history=prior, erasures=erasures, timeout=420)
        require(
            curve.complete and [(p.bits, p.cost) for p in curve.points] == expected,
            f"Wrong price or data capacity for {name}",
        )
        curve.certify(timeout=420)
        curve.validate(timeout=420)
        bundle = wd / "curve"
        curve.save(bundle)
        require(
            Allocation.replay(project, bundle, timeout=420).report() == curve.report(),
            f"Changed pipeline on replay of {name}",
        )
        print(name, expected, len(curve.problems), "native questions", flush=True)
        if not prove:
            continue
        receipt = wd / "receipt.json"
        subprocess.run(
            [
                sys.executable,
                "-B",
                ROOT / ("tools/check_erasure_quote.py" if losses else "tools/check_pipeline_quote.py"),
                config,
                bundle,
                "--out",
                receipt,
            ],
            timeout=900,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        r = receipts[name] = json.loads(receipt.read_bytes())
        require(
            r["extensions"] == ["nat"] and not r["axioms"] and r["kernels"] == ["new", "proved"],
            "Unexpected trust scope for pipeline quote",
        )
        claims = set(r["statements"])
        require({"forced", "ordered", "linked", "fits"} <= claims, "Missing graph claims")
        if losses:
            base = {
                "physical",
                "bounded",
                "complete",
                "channels",
                "exhaustive",
                "charge",
                "minimum" if expected else "impossible",
            }
            if expected:
                base.add("trace")
            for k, _ in expected:
                tags = (
                    "price",
                    "exact",
                    "accept",
                    "lower",
                    "optimal",
                    "offered",
                    "sound",
                    "step",
                    "sampled",
                )
                base.update(f"{tag}-b{k}" for tag in tags)
                base.update(f"lane-b{k}-{j}" for j in range(erasures + 1))
            require(base <= claims, "Missing erasure price, coverage or hardware claims")
        elif expected:
            require(
                "minimum" in claims
                and all(
                    f"{kind}-b{k}" in claims
                    for k, _ in expected
                    for kind in ("row", "price", "chosen", "step", "sampled")
                ),
                "Missing capacity, price or implementation statement",
            )
        else:
            require({"stale", "all-too-late"} <= claims, "Missing impossibility proof")
        print(name, len(claims), "selected dual-checked claims", flush=True)
    if prove:
        wd = out / "denied"
        subprocess.run(
            [
                sys.executable,
                "-B",
                ROOT / "tests/check_pipeline_rejections.py",
                wd / "inputs.json",
                wd / "curve",
                *(["--losses"] if losses else []),
            ],
            check=True,
            timeout=1200,
        )
        (out / "quotes.json").write_text(json.dumps(receipts, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="fresh working directory")
    p.add_argument("--prove", action="store_true", help="check AnTT terms and false variants")
    p.add_argument(
        "--losses", action="store_true", help="check redundant purchases with event-wise losses"
    )
    args = p.parse_args()
    check(args.out.resolve(), args.prove, args.losses)
