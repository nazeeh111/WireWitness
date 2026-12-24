#!/usr/bin/env python3
"""Quote one AXI-Lite D=4 legal-memory bundle in AnTT after native replay."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from access_terms import PINS, emit
from check_quote import evidence_json, recheck
from check_residual_quote import LIBRARIES as RESIDUAL
from check_residual_quote import match
from deps import REVISION, ROOT, check_source
from scan_terms import expect

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import Error, canonical, digest
from wirewitness.engine import read_files

CLAIMS = [
    "realized",
    "complete",
    "independent",
    "reset-covered",
    "reset-image",
    "silent",
    "separation",
    "lower",
    "state-lower",
    "bit-lower",
    "step",
    "invariant",
    "queue-invariant",
    "when-ready",
    "original-correct",
    "compact-correct",
    "upper",
    "widths",
    "optimum",
    "simulated",
    "projected",
    "match-label",
    "induced",
    "concrete-lower",
    "menu-states",
    "direct",
    "installed-driver",
    "possible",
    "minimum",
    "register-widths",
    "wired",
    "installed",
    "armed",
    "sampled-reset",
    "sticky-law",
    "counter",
    "registers",
    "pre-edge",
    "timed",
    "rtl-exact",
    "reset-exact",
    "reset-independent",
    "reset-sufficient",
    "fixed-states",
    "fixed-width",
    "mode-law",
    "resolve-pair",
    "refractory",
    "resolver",
    "recurrence-cycle",
    "transfer",
    "family-feedback",
    "family-states",
    "family-bits",
    "all-entries",
    "all-resets",
    "family-upper",
    "family-width",
    "family-reset",
    "fixed-delay-states",
    "fixed-delay-width",
    "family-bank",
    "family-layout",
]
LIBRARIES = {
    **{"residual/src/" + name: src for name, src in RESIDUAL.items()},
    "access/src/Lib.antt": "theory/access/Lib.antt",
    "spacing/src/Lib.antt": "theory/spacing/Lib.antt",
}
EXAMPLE = ROOT / "integration/axil_write"
PROJECT = "b9c4c63cca70e6ff410ed4b1b49ec5c0a012cc35597abac6746f0967b41cd776"
SOURCE = "ec2f3d3d97b694dd4ff046d791fc7a0f95856c41049a107eac1aa3b3daab7412"
# Exact wrapper. clk/rst drive both instances. Probe zero is reg_wr_en.
WRAPPER = "c077db2742ea47ceb7462664064d6107559b33873cde75ce85fcb6c244c573b2"


def source(bundle):
    manifest = bundle / "manifest.json"
    expect(
        not manifest.is_symlink() and manifest.is_file() and manifest.stat().st_size <= 65536,
        "Missing or invalid manifest",
    )
    raw = manifest.read_bytes()
    binding = evidence_json(raw)["binding"]
    files = read_files(bundle, binding)
    names = ["monitor.sv", "attached.sv", "horizon.json", "report.json", "miter.json", "closed.ww"]
    expect("proof.json" in files and set(names) <= files.keys(), "Missing proof or hardware")
    cfg = evidence_json((EXAMPLE / "payload.json").read_bytes())
    expect(
        digest(canonical(cfg)) == PROJECT
        and digest((EXAMPLE / "axil_reg_if_wr.v").read_bytes()) == SOURCE,
        "Changed AXI-Lite project or DUT",
    )
    match(binding, project=PROJECT, sources={"axil_reg_if_wr.v": SOURCE})
    expect(digest(files["attached.sv"]) == WRAPPER, "Changed AXI-Lite attachment or tap order")
    model, report, graph = (
        evidence_json(files[k]) for k in ("horizon.json", "report.json", "miter.json")
    )
    match(model, format="wirewitness.horizon/2", lookback="finite", implement=4)
    match(
        report,
        format=model["format"],
        binding=binding,
        lookback="finite",
        implement=4,
        proof="rattle",
        semantics="sliding_window",
        sampling_phase="before_rising_edge",
        assume=[],
        **{k: cfg[k] for k in ("top", "event", "clock", "reset", "observed")},
    )
    info = report["monitor"]
    match(
        info,
        kind="window",
        valid="warm",
        delay=4,
        data_bits=3,
        data_states=6,
        state_bits=7,
        startup_bits=3,
        sticky_bits=1,
        history_bits=11,
        pins=[
            {"net": n, "oldest": d, "index": i}
            for i, (n, d) in enumerate(zip(PINS, (3, 4, 4), strict=True))
        ],
    )
    match(
        info["legal_data"],
        all_menu=True,
        cut=6,
        pairs=15,
        data_states_lower=6,
        data_states_upper=6,
        data_bits_lower=3,
        data_bits_upper=3,
    )
    expect(set(graph["modules"]) == {"ww_exposed"}, "Unexpected netlist hierarchy")
    text = emit(model, info, files["monitor.sv"], graph["modules"]["ww_exposed"])
    return text, {
        "binding": binding,
        "manifest": digest(raw),
        **{key: digest(files[key]) for key in names},
    }


def stage(folder, upstream, text):
    project = folder / "certificate"
    contents = {folder / name: (ROOT / path).read_bytes() for name, path in LIBRARIES.items()}
    mounts = {"std": str(upstream / "antt/lib")}
    for name in ("residual", "access", "spacing", "certificate"):
        contents[folder / name / "antt-project.json"] = canonical({"name": name, "mounts": mounts})
        mounts[name] = str(folder / name)
    contents[project / "src/Lib.antt"] = text.encode()
    for path, body in contents.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(body)
    return project, contents


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, inputs = source(args.bundle)
    project, contents = stage(folder, upstream, text)
    cache = folder / "cache"
    cache.mkdir()
    report = recheck(project, cache, args.antt, args.core, args.runner, CLAIMS, extensions=())
    expect(source(args.bundle) == (text, inputs), "Changed AXI-Lite proof inputs")
    expect(all(p.read_bytes() == b for p, b in contents.items()), "Changed AnTT stage")
    imports = {p: digest(contents[folder / name]) for name, p in LIBRARIES.items()}
    expect(
        all(digest((ROOT / k).read_bytes()) == v for k, v in imports.items()), "Changed AnTT imports"
    )
    return {**report, "inputs": inputs, "imports": imports, "upstream": REVISION}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "bundle",
        type=Path,
        help="AXI-Lite payload horizon with --lookback finite --implement 4 --legal-data",
    )
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    targets = p.add_mutually_exclusive_group()
    targets.add_argument("--out", type=Path, help="fresh dual-kernel receipt")
    targets.add_argument("--emit", type=Path, help="only stage the unchecked AnTT sources")
    args = p.parse_args()
    target = args.out or args.emit
    if target and (
        target.exists()
        or target.is_symlink()
        or target.resolve().is_relative_to(args.bundle.resolve())
    ):
        p.error("Choose a fresh output outside the bundle")
    try:
        if args.emit:
            text, _ = source(args.bundle)
            args.emit.mkdir(parents=True)
            project, _ = stage(args.emit.resolve(), args.upstream.resolve(), text)
            print(f"Staged {len(CLAIMS)} unchecked claims in {project}")
            return
        with tempfile.TemporaryDirectory(prefix="ww-access-") as folder:
            result = check(args, Path(folder))
        text = json.dumps(result, sort_keys=True, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (Error, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise SystemExit(f"Cannot quote AXI-Lite legal memory. {exc}") from exc


if __name__ == "__main__":
    main()
