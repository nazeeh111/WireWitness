#!/usr/bin/env python3
"""Quote AXI-Lite D=4 legal memory and the optional D=128 bank and RAM after native replay."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import bank_terms
import ram_terms
from access_terms import PINS, emit
from check_quote import evidence_json, recheck
from check_residual_quote import LIBRARIES as RESIDUAL
from check_residual_quote import match
from deps import REVISION, ROOT, check_source
from scan_terms import expect

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import Error, canonical, digest, parse_json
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


def proof_report(raw):
    # Routed bundles carry decimal MHz estimates. Check unique keys and
    # finite values before omitting only the external mapping measurements.
    report = parse_json(raw.decode("utf-8"))
    expect(isinstance(report, dict), "Expected an AXI-Lite report")
    canonical(report.pop("mapping", None))
    return evidence_json(canonical(report))


def read(bundle, delay):
    manifest = bundle / "manifest.json"
    expect(
        not manifest.is_symlink() and manifest.is_file() and manifest.stat().st_size <= 65536,
        "Missing or invalid manifest",
    )
    raw = manifest.read_bytes()
    binding = evidence_json(raw)["binding"]
    files = read_files(bundle, binding)
    names = ["monitor.sv", "attached.sv", "horizon.json", "report.json", "closed.ww"]
    if delay == 4:
        names.append("miter.json")
    expect("proof.json" in files and set(names) <= files.keys(), "Missing proof or hardware")
    cfg = evidence_json((EXAMPLE / "payload.json").read_bytes())
    expect(
        digest(canonical(cfg)) == PROJECT
        and digest((EXAMPLE / "axil_reg_if_wr.v").read_bytes()) == SOURCE,
        "Changed AXI-Lite project or DUT",
    )
    match(binding, project=PROJECT, sources={"axil_reg_if_wr.v": SOURCE})
    expect(digest(files["attached.sv"]) == WRAPPER, "Changed AXI-Lite attachment or tap order")
    match(evidence_json(files["proof.json"]), transcript_sha256=digest(files["closed.ww"]))
    model = evidence_json(files["horizon.json"])
    report = proof_report(files["report.json"])
    match(model, format="wirewitness.horizon/2", lookback="finite", implement=delay)
    match(
        report,
        format=model["format"],
        binding=binding,
        lookback="finite",
        implement=delay,
        proof="rattle",
        semantics="sliding_window",
        sampling_phase="before_rising_edge",
        assume=[],
        **{k: cfg[k] for k in ("top", "event", "clock", "reset", "observed")},
    )
    return (
        model,
        report["monitor"],
        files,
        {
            "binding": binding,
            "manifest": digest(raw),
            **{key: digest(files[key]) for key in names},
        },
    )


def source(bundle, pulse=None, ram=None):
    expect(ram is None or pulse is not None, "RAM comparison requires a D=128 pulse bank")
    model, info, files, inputs = read(bundle, 4)
    graph = evidence_json(files["miter.json"])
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

    def companion(folder, key):
        # Both D128 variants use the D4 miter. Demand exactly the same
        # binding, plant, menu, source wrapper and flattened attachment.
        machine, monitor, hardware, hashes = read(folder, 128)
        expect(key in machine, f"Expected a D=128 {key} horizon certificate")
        match(hashes, binding=inputs["binding"])
        expect(
            files.get("instrumented.sv")
            and files["instrumented.sv"] == hardware.get("instrumented.sv"),
            "Different flattened AXI-Lite design or instrumentation wiring",
        )
        hashes["instrumented.sv"] = digest(hardware["instrumented.sv"])
        inputs[key] = hashes
        match(machine, **{k: model[k] for k in ("plant", "menu", "frontier")})
        return machine, monitor, hardware["monitor.sv"]

    if pulse is not None:
        machine, bank, raw = companion(pulse, "pulse")
        sizes = [1, 1] + [3] * 42
        witness = machine["pulse"]
        match(witness, cap=3, gap=3, candidate=[6, 7], confirm=[0], sizes=sizes)
        expect(
            len(witness["counts"]) == len(witness["potential"]) == 129
            and witness["potential"][-1] == 86,
            "Wrong pulse table shape or cost",
        )
        match(
            bank,
            kind="pulse",
            valid="warm",
            delay=128,
            data_bits=86,
            state_bits=95,
            startup_bits=8,
            sticky_bits=1,
            pulse_distance=3,
            pulse_scope="reportable_events",
            previous_samples=0,
            block_limit=3,
            block_lengths=sizes,
            candidate=[6, 7],
            confirm=[0],
            minimum_bits=71,
            minimum_states=str(witness["counts"][-1]),
            pins=[{"index": i, "oldest": 0, "net": name} for i, name in enumerate(PINS)],
        )
        text = bank_terms.emit(text, machine, raw)
    if ram is not None:
        machine, memory, raw = companion(ram, "ram")
        match(
            machine["ram"], address_bits=7, candidate=[6, 7], zero=[], one=[0], distance=126, stop=127
        )
        match(
            memory,
            kind="ram",
            valid="warm",
            delay=128,
            previous_samples=0,
            ram_bits=128,
            register_bits=11,
            state_bits=139,
            sticky_bits=1,
            address_bits=7,
            candidate=[6, 7],
            confirm_zero=[],
            confirm_one=[0],
            pins=[{"index": i, "oldest": 0, "net": name} for i, name in enumerate(PINS)],
        )
        text = ram_terms.emit(text, raw)
    return text, inputs


def subjects(*, include_bank, include_ram=False):
    if not include_bank:
        expect(not include_ram, "Missing D=128 pulse bank")
        return CLAIMS, LIBRARIES
    claims = CLAIMS + bank_terms.CLAIMS
    libraries = {**LIBRARIES, "potential/src/Lib.antt": "theory/potential/Lib.antt"}
    if include_ram:
        claims += ram_terms.CLAIMS
        libraries["ring/src/Lib.antt"] = "theory/ring/Lib.antt"
    return claims, libraries


def stage(folder, upstream, text, pulse=None, ram=None):
    _, libraries = subjects(include_bank=pulse is not None, include_ram=ram is not None)
    return stage_libraries(folder, upstream, text, libraries)


def stage_libraries(folder, upstream, text, libraries, *, extensions=()):
    project = folder / "certificate"
    contents = {folder / name: (ROOT / path).read_bytes() for name, path in libraries.items()}
    mounts = {"std": str(upstream / "antt/lib")}
    if extensions:
        mounts["native"] = str(upstream / "antt/lib/native")
    roots = dict.fromkeys(path.split("/", 1)[0] for path in libraries)
    for name in (*roots, "certificate"):
        settings = {"name": name, "mounts": mounts}
        if extensions:
            settings["native-extensions"] = list(extensions)
        contents[folder / name / "antt-project.json"] = canonical(settings)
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
    text, inputs = source(args.bundle, args.pulse, args.ram)
    claims, libraries = subjects(include_bank=args.pulse is not None, include_ram=args.ram is not None)
    project, contents = stage(folder, upstream, text, args.pulse, args.ram)
    cache = folder / "cache"
    cache.mkdir()
    report = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    expect(
        source(args.bundle, args.pulse, args.ram) == (text, inputs), "Changed AXI-Lite proof inputs"
    )
    expect(all(p.read_bytes() == b for p, b in contents.items()), "Changed AnTT stage")
    imports = {p: digest(contents[folder / name]) for name, p in libraries.items()}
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
    p.add_argument(
        "--pulse", type=Path, help="also quote --implement 128 --pulse-block 3 on the same design"
    )
    p.add_argument(
        "--ram", type=Path, help="also quote --implement 128 --delay-ram and compare with --pulse"
    )
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    targets = p.add_mutually_exclusive_group()
    targets.add_argument("--out", type=Path, help="fresh dual-kernel receipt")
    targets.add_argument("--emit", type=Path, help="only stage the unchecked AnTT sources")
    args = p.parse_args()
    if args.ram is not None and args.pulse is None:
        p.error("--ram requires --pulse on the same design")
    target = args.out or args.emit
    if target and (
        target.exists()
        or target.is_symlink()
        or any(
            target.resolve().is_relative_to(b.resolve())
            for b in (args.bundle, args.pulse, args.ram)
            if b is not None
        )
    ):
        p.error("Choose a fresh output outside the bundle")
    try:
        if args.emit:
            text, _ = source(args.bundle, args.pulse, args.ram)
            args.emit.mkdir(parents=True)
            claims, _ = subjects(include_bank=args.pulse is not None, include_ram=args.ram is not None)
            project, _ = stage(
                args.emit.resolve(), args.upstream.resolve(), text, args.pulse, args.ram
            )
            print(f"Staged {len(claims)} unchecked claims in {project}")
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
