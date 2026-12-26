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


def inputs():
    cfg, sources = load_project(ROOT / "src/wirewitness/examples/denied.json")
    yield "denied", cfg, sources, 5, 2, [(2, 11), (3, 7), (5, 0)]
    late = {**cfg, "observed": ["stages[2]"], "candidates": []}
    yield "late", late, sources, 2, 2, []
    yield "zero", cfg, sources, 0, 0, [(0, 0)]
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
    yield "filter", c, sources, 2, 1, [(0, 8), (1, 3)]


def check(out, prove):
    out.mkdir(parents=True)
    receipts = {}
    for name, cfg, files, delay, prior, expected in inputs():
        wd = out / name
        wd.mkdir()
        config = wd / "inputs.json"
        config.write_text(json.dumps(cfg, indent=2) + "\n")
        for file, body in files.items():
            (wd / file).write_text(body)
        project = Project(*load_project(config), seconds=420)
        curve = Pipeline(project, delay=delay, history=prior, timeout=420)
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
                ROOT / "tools/check_pipeline_quote.py",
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
        if expected:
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
            ],
            check=True,
            timeout=1200,
        )
        (out / "quotes.json").write_text(json.dumps(receipts, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="fresh working directory")
    p.add_argument("--prove", action="store_true", help="check AnTT terms and ten false variants")
    args = p.parse_args()
    check(args.out.resolve(), args.prove)
