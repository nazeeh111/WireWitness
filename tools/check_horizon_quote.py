#!/usr/bin/env python3
"""Check the fixed-delay AXI skid frontier from a WireWitness horizon bundle.

Optionally quote the compact monitor's synchronous one-bit equations.
Use ww horizon --replay separately for the native checks against the RTL.
Checking these claims never runs candidate search.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from check_quote import evidence_json, recheck
from deps import REVISION, ROOT, check_source
from horizon_terms import citation, samples, tables
from scan_terms import expect

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import Error, canonical, digest
from wirewitness.engine import read_files

PROFILE = ROOT / "integration/axis_scan"
TEMPLATE = Path(__file__).resolve().parents[1] / "theory/horizon/Skid.antt"
LIBRARIES = {"Lib.antt": "theory/horizon/Lib.antt", "History.antt": "theory/hindsight/Lib.antt"}
CLAIMS = [
    "rank-domain",
    "rank-accepted",
    "exact-observer",
    "conflict",
    "ready-needs-clock",
    "forever",
    "free-never",
    "ready-iff",
    "first-differences",
    "separates-next",
    "budget-iff",
    "skid-optimum",
    "skid-prices",
    "covered-captures",
    "missing-reading",
    "missing-answer",
    "compact-exact",
    "prior-spill",
    "history-needed",
]
PINS = ["m_axis_tready", "m_axis_tvalid", "s_axis_tready", "s_axis_tvalid"]


def match(actual, **fields):
    for key, expected in fields.items():
        expect(canonical(actual[key]) == canonical(expected), f"Unexpected AXI field {key}")


def profile(model, report, binding):
    """Check the scope and report agreement. AnTT checks the proof itself."""
    design = evidence_json((PROFILE / "project.json").read_bytes())
    del design["history"], design["delay"]
    actions = [
        {"name": name, "signals": [name], "cost": cost}
        for name, cost in zip(PINS[2:], (2, 4), strict=True)
    ]
    design.update(observed=PINS[:2], candidates=actions)
    match(
        binding,
        project=digest(canonical(design)),
        sources={"axis_register.v": digest((PROFILE / "axis_register.v").read_bytes())},
    )
    match(
        model,
        format="wirewitness.horizon/1",
        menu={"signals": PINS, "free": 3, "groups": [4, 8], "prices": [2, 4]},
    )
    match(
        report,
        format=model["format"],
        binding=binding,
        proof="rattle",
        assume=[],
        semantics="fixed_delay_from_reset",
        sampling_phase="before_rising_edge",
        observed=PINS[:2],
        actions=[{**a, "depth": 0} for a in actions],
        **{k: design[k] for k in ("top", "event", "clock", "reset")},
    )
    plant = model["plant"]
    match(plant, inputs=["in:0:m_axis_tready", "in:0:s_axis_tvalid"])
    match(
        report["control"],
        signals=PINS,
        inputs=plant["inputs"],
        states=4,
        reset_states=1,
        terminal_states=0,
        moves=16,
    )
    parents = [x["parent"] for x in plant["domain"]["rows"]]
    expect(canonical(parents) == canonical([None, 0, 1, 2]), "Unexpected AXI control domain")
    bands = model["frontier"]["bands"]
    expect(len(bands) == 2, "Expected the two AXI deadline bands")
    for i, (band, info) in enumerate(zip(bands, report["bands"], strict=True)):
        ranks = band["ranks"]
        expect(isinstance(ranks, list) and 0 < len(ranks) <= 16, "Expected explicit ranks")
        match(band, start=i, selected=[1 - i], pairs=[0], charges=[[0, info["cost"]]])
        match(
            info,
            start=band["start"],
            end=None if i else 0,
            selected=band["selected"],
            pins=PINS[:2] + [PINS[3 - i]],
            induction="rank",
            rank_rows=len(ranks),
            proof_pairs=[0],
            charges=band["charges"],
            separators=[[0, 1]] if i else [[1]],
        )
    (pair,) = model["frontier"]["witnesses"]
    (shown,) = report["witnesses"]
    match(pair, mark=2, loop=3)
    match(shown, target=pair["mark"], loop=pair["loop"], last_delay=None, first_difference=[3, 2])
    for key, outcome, path in zip(("bad", "clear"), ("failure", "clear"), shown["paths"], strict=True):
        expect(isinstance(pair[key], list) and len(pair[key]) == 4, "Expected one loop step")
        match(path, outcome=outcome, moves=pair[key], first_sample=0)


def captures(model, binding):
    """Bind to the same table and timed VCD samples used by the existing scan proof."""
    from check_scan_quote import BUNDLES, DIR, SETTINGS, timeline

    spec = evidence_json((PROFILE / "project.json").read_bytes())
    common, hashes = None, {}
    for name in ("refill", "empty", "unresolved"):
        folder = BUNDLES / name
        vcd = (DIR / f"{name}.vcd").read_bytes()
        manifest = (folder / "manifest.json").read_bytes()
        observed = evidence_json(manifest)["binding"]
        files = read_files(folder, observed)
        scan = evidence_json(files["scan.json"])
        report = evidence_json(files["report.json"])
        match(
            observed,
            project=digest(canonical(spec)),
            netlist=binding["netlist"],
            sources=binding["sources"],
            capture=digest(vcd),
        )
        match(
            report,
            binding=observed,
            event=spec["event"],
            assume=[],
            signals=PINS,
            settings=SETTINGS,
            anchor="reset",
        )
        match(scan, format="wirewitness.scan/1", initial=1)
        # The historical assignments inside the reachability proof may differ.
        # Compare the ordered transition table that both quotations actually use.
        match(scan["plant"], moves=model["plant"]["moves"], inputs=model["plant"]["inputs"])
        prefix = timeline(files["timeline.csv"], vcd, report)[0][:4]
        if common is None:
            common = prefix
        expect(common == prefix, "AXI captures have different prefixes")
        hashes[name] = digest(manifest)
    expect(common[3][0] == 0xB, "Expected s_axis_tready missing at sample 3")
    return common, hashes


def render(model, report, prefix):
    text = TEMPLATE.read_text()
    for key, value in {
        "capture": samples(prefix),
        "axis": (ROOT / "theory/hindsight/Axis.antt").read_text(),
        "tables": tables(model, report),
        "witness": citation(model["frontier"]["witnesses"][0]),
    }.items():
        tag = "-- @" + key
        expect(text.count(tag) == 1, "Missing or duplicate quotation slot")
        text = text.replace(tag, value.rstrip())
    return text


def source(bundle, *, rtl=False):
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
    profile(model, report, binding)
    prefix, manifests = captures(model, binding)
    inputs = {
        "scan_manifests": manifests,
        "binding": binding,
        "manifest": digest(raw),
        "horizon": digest(files["horizon.json"]),
        "report": digest(files["report.json"]),
    }
    text = render(model, report, prefix)
    if not rtl:
        return text, CLAIMS, inputs
    import horizon_rtl_terms as hardware

    expect({"monitor.sv", "attached.sv"} <= files.keys(), "Missing compact monitor or attachment")
    extra = hardware.extension(model, report, files, match)
    inputs["monitor"] = digest(files["monitor.sv"])
    inputs["attachment"] = digest(files["attached.sv"])
    return text + "\n" + extra, [*CLAIMS, *hardware.CLAIMS], inputs


def stage(folder, upstream, text):
    """Use the exact same modules and mount names as tools/check_antt.py."""
    base, project = folder / "horizon", folder / "skid"
    std = str(upstream / "antt/lib")
    contents = {base / "src" / name: (ROOT / path).read_bytes() for name, path in LIBRARIES.items()}
    contents[project / "src/Lib.antt"] = text.encode()
    for path, name, mounts in (
        (base, "horizon", {}),
        (project, "certificate", {"horizon": str(base)}),
    ):
        contents[path / "antt-project.json"] = canonical(
            {"name": name, "mounts": {"std": std, **mounts}}
        )
    for path, body in contents.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(body)
    return project, contents


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, claims, inputs = source(args.bundle, rtl=args.rtl)
    project, contents = stage(folder, upstream, text)
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    expect(source(args.bundle, rtl=args.rtl) == (text, claims, inputs), "Changed quotation inputs")
    expect(all(path.read_bytes() == body for path, body in contents.items()), "Changed AnTT sources")
    imports = {
        path: digest(contents[folder / "horizon/src" / name]) for name, path in LIBRARIES.items()
    }
    expect(
        all(digest((ROOT / path).read_bytes()) == sha for path, sha in imports.items()),
        "Changed theory imports",
    )
    return {**receipt, "inputs": inputs, "imports": imports, "upstream": REVISION}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    p.add_argument(
        "--rtl",
        action="store_true",
        help="also require and check the one-bit --compact --implement 1 AXI monitor",
    )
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
            text, claims, _ = source(args.bundle, rtl=args.rtl)
            args.emit.mkdir(parents=True)
            project, _ = stage(args.emit.resolve(), args.upstream.resolve(), text)
            print(f"Staged {len(claims)} unchecked AnTT claims in {project}")
            return
        with tempfile.TemporaryDirectory(prefix="ww-horizon-") as folder:
            result = check(args, Path(folder))
        text = json.dumps(result, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (Error, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise SystemExit(f"Cannot quote AXI horizon. {exc}") from exc


if __name__ == "__main__":
    main()
