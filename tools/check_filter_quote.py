#!/usr/bin/env python3
"""Check a pair of compact OpenTitan prim_filter sliding-window bundles.

Choose a directory containing bypass0 and bypass1 from the bypass benchmark.
Recheck the native transcripts separately with ww horizon --replay. Here the
two AnTT kernels use the literal tables, paired paths and hardware equations.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from check_quote import evidence_json, recheck
from deps import REVISION, ROOT, check_source
from filter_terms import controls, prices, table, witnesses
from scan_terms import expect

sys.path.insert(0, str(ROOT / "src"))
from filter_rtl_terms import detector, exposed, monitor

from wirewitness.common import Error, canonical, digest
from wirewitness.engine import read_files

TEMPLATE = Path(__file__).resolve().parents[1] / "theory/horizon/Filter.antt"
CHAIN = ("horizon", "window", "terminal", "interval")
LIBRARIES = {f"{lib}/src/Lib.antt": f"theory/{lib}/Lib.antt" for lib in CHAIN}
LIBRARIES["horizon/src/History.antt"] = "theory/hindsight/Lib.antt"
PINS = ["enable_i", "filter_i", "filter_o", "stored_value_q"]
CLAIMS = [
    "table-bound",
    "includes",
    "faithful",
    "reachable",
    "domain",
    "without-store",
    "without-input",
    "free-loop",
    "short",
    "free-start",
    "store-start",
    "dut-reset",
    "exposed",
    "preservation",
    "four-high",
    "rise",
    "circuit-binding",
    "fast-logic",
    "lag-logic",
    "monitor-reset",
    "fast-target",
    "lag-target",
    "fast-exact",
    "lag-exact",
    "stored-required",
    "immediate-required",
    "previous-two-fail",
    "prices",
    "eligible",
    "window-iff",
    "price-iff",
    "optimum",
    "raw-target",
    "reset-sufficient",
    "reset-optimum",
    "connected",
    "aligned",
    "immediate",
    "delayed",
    "pre-edge",
    "sticky-exact",
    "synchronized",
    "installed",
    "reset-gap",
    "unsampled",
    "count-update",
    "count-alarm",
    "count-initial",
    "count-exact",
    "four-distinct",
    "lag-separation",
    "lag-bit-needed",
    "two-needed",
]


def match(actual, **fields):
    for key, value in fields.items():
        expect(canonical(actual[key]) == canonical(value), f"Unexpected filter field {key}")


def profile(model, report, binding, delay):
    """Bind the proof to the study's source, event, register order, menu and pin map."""
    cases = evidence_json((ROOT / "benchmarks/horizon/protocol.json").read_bytes())["cases"]
    design = cases["bypass"]["project"]
    rtl = ROOT / "integration/filters/prim_filter.sv"
    # The hand model in Filter.antt and its port map refer to this exact source and project.
    match(
        binding,
        project="2e2394d905415abf6798db68c2e95135e02335ecce8d4efe61fea11595af69dc",
        sources={"prim_filter.sv": "a93454041ca882103395f8b1ce418591368de67b6e60edd395a8a158494c554a"},
    )
    netlist = binding["netlist"]
    expect(
        isinstance(netlist, str) and len(netlist) == 64 and set(netlist) <= set("0123456789abcdef"),
        "Invalid netlist digest",
    )
    match(binding, project=digest(canonical(design)), sources={rtl.name: digest(rtl.read_bytes())})
    match(
        model,
        format="wirewitness.horizon/1",
        implement=delay,
        lookback="finite",
        menu={"signals": PINS, "free": 5, "groups": [8, 2], "prices": [2, 4]},
    )
    match(
        report,
        format=model["format"],
        binding=binding,
        proof="rattle",
        assume=[],
        implement=delay,
        lookback="finite",
        semantics="sliding_window",
        sampling_phase="before_rising_edge",
        last_possible_sample=None,
        last_eligible_delay=None,
        actions=[{**a, "depth": 0} for a in design["candidates"]],
        **{k: design[k] for k in ("top", "event", "clock", "reset", "observed")},
    )
    plant = model["plant"]
    match(plant, inputs=["in:0:enable_i", "in:0:filter_i"])
    match(plant["domain"], registers=[7, 8, 9, 12])
    match(
        report["control"],
        signals=PINS,
        inputs=plant["inputs"],
        states=16,
        reset_states=1,
        terminal_states=0,
        moves=64,
        registers=[f"stored_vector_d[{i}]" for i in (1, 2, 3)] + ["stored_value_q"],
    )
    data, pins = (
        (1, [("stored_value_q", 1)]) if delay else (3, [("filter_i", 3), ("stored_value_q", 0)])
    )
    match(model["compact"]["detector"], method="on-cover")
    match(model["compact"], format="wirewitness.experiment/3", selected=[5] if delay else [7, 12])
    match(
        report["compact"],
        possible=True,
        joint_certificate=True,
        pin_count=len(pins),
        history_bits=data,
    )
    match(
        report,
        monitor={
            "band": delay,
            "delay": delay,
            "kind": "window",
            "history_bits": data,
            "pins": [{"index": i, "net": name, "oldest": age} for i, (name, age) in enumerate(pins)],
            "startup_bits": 2 - delay,
            "state_bits": 6 - 3 * delay,
            "sticky_bits": 1,
            "valid": "warm",
            **({} if delay else {"previous_samples": 3}),
        },
    )


def bands(frontier, report):
    """The proof constructs a decoder directly, independently of the search ranks."""
    expect(len(frontier["bands"]) == 2, "Expected the two filter deadline bands")
    for i, (band, shown) in enumerate(zip(frontier["bands"], report["bands"], strict=True)):
        ids = [0] if i else [0, 1]
        match(
            band,
            start=i,
            selected=ids,
            pairs=ids,
            charges=[[j, report["actions"][j]["cost"]] for j in ids],
        )
        ranks = band["ranks"]
        match(
            shown,
            start=i,
            end=None if i else 0,
            selected=ids,
            proof_pairs=ids,
            charges=band["charges"],
            separators=[[j] for j in ids],
            pins=[PINS[0], *PINS[2:]] if i else PINS,
            induction="rank",
            past_rank_rows=len(ranks["past"]),
            rank_rows=len(ranks["future"]),
        )
        if i == 0:
            match(band, shorter={"charges": None, "hidden": True, "pairs": [2]})
            match(shown["shorter"], history=2, hidden=True, proof_pairs=[2], separators=[[]])
        else:
            expect("shorter" not in band and "shorter" not in shown, "Unexpected history witness")
    expect(len(frontier["witnesses"]) == 3, "Expected three filter conflicts")
    for pair, shown in zip(frontier["witnesses"], report["witnesses"], strict=True):
        match(shown, target=pair["mark"], loop=pair["loop"], past_loop_end=pair["past_loop_end"])
        for key, outcome, path in zip(
            ("bad", "clear"), ("failure", "clear"), shown["paths"], strict=True
        ):
            match(path, outcome=outcome, moves=pair[key], first_sample=0)


def source(bundles):
    slots, inputs = {}, {}
    for delay in (0, 1):
        name = f"bypass{delay}"
        bundle = bundles / name
        manifest = bundle / "manifest.json"
        expect(
            not manifest.is_symlink() and manifest.is_file() and manifest.stat().st_size <= 65536,
            "Missing or invalid manifest",
        )
        raw = manifest.read_bytes()
        binding = evidence_json(raw)["binding"]
        files = read_files(bundle, binding)
        expect({"proof.json", "closed.ww"} <= files.keys(), "Expected a native proof bundle")
        model, report = (evidence_json(files[k]) for k in ("horizon.json", "report.json"))
        profile(model, report, binding, delay)
        frontier, plant = model["frontier"], model["plant"]
        bands(frontier, report)
        if delay == 0:
            common = {k: model[k] for k in ("plant", "menu", "frontier")}
            inputs["binding"] = binding
            first = report
            state_defs, arrived = controls()
            slots["table"] = state_defs + "\n\n" + table(plant)
            slots["states"] = arrived
            slots["witnesses"] = witnesses(plant, frontier["witnesses"])
            slots["prices"] = prices(model, report)
        else:
            match(model, **common)
            match(
                report, binding=inputs["binding"], bands=first["bands"], witnesses=first["witnesses"]
            )
        slots[f"net{delay}"] = exposed(files["instrumented.sv"], delay)
        slots[f"monitor{delay}"] = monitor(files["monitor.sv"], delay)
        slots[f"detector{delay}"] = detector(model["compact"]["detector"], delay)
        inputs[name] = {
            "manifest": digest(raw),
            **{
                f: digest(files[f])
                for f in ("horizon.json", "report.json", "monitor.sv", "instrumented.sv")
            },
        }
    text = TEMPLATE.read_text()
    for name, value in slots.items():
        tag = "-- @" + name
        expect(text.count(tag) == 1, "Missing or duplicate quotation slot")
        text = text.replace(tag, value.rstrip())
    return text, CLAIMS, inputs


def stage(folder, upstream, text):
    """Use the same nominal row type and dependency chain as tools/check_antt.py."""
    contents = {folder / name: (ROOT / path).read_bytes() for name, path in LIBRARIES.items()}
    mounts = {"std": str(upstream / "antt/lib")}
    for name in (*CHAIN, "certificate"):
        project = folder / name
        contents[project / "antt-project.json"] = canonical({"name": name, "mounts": mounts})
        mounts[name] = str(project)
    contents[project / "src/Lib.antt"] = text.encode()
    for path, body in contents.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(body)
    return project, contents


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, claims, inputs = source(args.bundle)
    project, contents = stage(folder, upstream, text)
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    expect(source(args.bundle) == (text, claims, inputs), "Changed quotation inputs")
    expect(all(path.read_bytes() == body for path, body in contents.items()), "Changed AnTT sources")
    imports = {path: digest(contents[folder / name]) for name, path in LIBRARIES.items()}
    expect(
        all(digest((ROOT / path).read_bytes()) == sha for path, sha in imports.items()),
        "Changed theory imports",
    )
    return {**receipt, "inputs": inputs, "imports": imports, "upstream": REVISION}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument("--out", type=Path, help="fresh two-kernel receipt")
    p.add_argument("--emit", type=Path, help="only stage unchecked AnTT projects in a fresh directory")
    args = p.parse_args()
    if args.out and args.emit:
        p.error("Choose either --out or --emit")
    path = args.out or args.emit
    if path and (
        path.exists() or path.is_symlink() or path.resolve().is_relative_to(args.bundle.resolve())
    ):
        p.error("Choose a fresh output outside the bundle")
    try:
        if args.emit:
            text, claims, _ = source(args.bundle)
            args.emit.mkdir(parents=True)
            project, _ = stage(args.emit.resolve(), args.upstream.resolve(), text)
            print(f"Staged {len(claims)} unchecked AnTT claims in {project}")
            return
        with tempfile.TemporaryDirectory(prefix="ww-filter-") as folder:
            result = check(args, Path(folder))
        text = json.dumps(result, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (Error, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise SystemExit(f"Cannot quote filter windows. {exc}") from exc


if __name__ == "__main__":
    main()
