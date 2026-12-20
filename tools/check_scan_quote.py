#!/usr/bin/env python3
"""Check a ww scan bundle in AnTT. Without a bundle, check the four published AXI captures."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import tempfile
from pathlib import Path

from check_quote import recheck
from deps import ROOT, check_source
from scan_terms import advice, expect, machine, opposition, quote

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import Error, canonical, digest, parse_json
from wirewitness.engine import read_files, read_record

DIR = ROOT / "integration/axis_scan"
BUNDLES = ROOT / "docs/evidence/axis_scan"
sys.path.insert(0, str(DIR))

THEORY = Path(__file__).resolve().parents[1] / "theory/hindsight"
CASES = {"refill": "refill", "empty": "empty", "unresolved": "unresolved", "bad_refill": "conflict"}
LABELS = ["m_axis_tready", "m_axis_tvalid", "s_axis_tready", "s_axis_tvalid"]
SETTINGS = {
    "clock": "axis_bench.probe.clk",
    "reset": "axis_bench.probe.rst",
    "skip": 1,
    "map": {k: "axis_bench.probe." + k for k in LABELS},
}


def timeline(raw, capture, report):
    """Independently sample the bench VCD in the scan table's bit order."""
    from axis_scan import COLUMNS, sample

    samples = sample(capture, LABELS)
    reader = csv.DictReader(io.StringIO(raw.decode("ascii")), strict=True)
    expect(reader.fieldnames == [*COLUMNS, "known_mask", "observed_word"], "Wrong timeline header")
    rows = list(reader)
    expect(len(rows) == len(samples) == report["samples"] == 8, "Incomplete AXI capture")
    conflict = report["first_conflict"]
    expect(
        conflict is None or type(conflict) is int and 0 <= conflict < 8, "Invalid conflict position"
    )
    expect(report["status"] == ("compatible" if conflict is None else "inconsistent"), "Wrong status")
    words = []
    for i, ((at, pins), row) in enumerate(zip(samples, rows, strict=True)):
        mask = sum(1 << j for j, x in enumerate(pins) if x in "01")
        value = sum(1 << j for j, x in enumerate(pins) if x == "1")
        expect(
            None not in row
            and None not in row.values()
            and row["sample"] == str(i)
            and row["time"] == str(at)
            and (row["known_mask"], row["observed_word"]) == (hex(mask), hex(value)),
            f"Sample {i} does not match pre-edge VCD",
        )
        words.append((mask, value))
        verdict = row["verdict"]
        expect(
            {verdict, row["online"]} <= {"clear", "failure", "inconsistent", "ambiguous"},
            "Invalid verdict",
        )
        expect((verdict == "inconsistent") == (conflict is not None), "Wrong capture status")
        if verdict in ("clear", "failure"):
            expect(
                row["delay"] in map(str, range(8 - i))
                and row["decided_at"] == str(i + int(row["delay"])),
                "Decision and delay disagree",
            )
        else:
            expect(row["decided_at"] == row["delay"] == "", "Decision on undecided sample")
        for key in ("clear_end", "failure_end"):
            valid = row[key] in map(str, range(i, 9)) if conflict is None else row[key] == ""
            expect(valid, "Malformed exclusive horizon")
    focus = report["focus"]
    for key in COLUMNS[:6]:
        field = rows[2][key]
        value = field if key in ("online", "verdict") else (int(field) if field else None)
        expect(canonical(focus[key]) == canonical(value), f"Focus differs from timeline on {key}")
    return words, rows


def source(bundles=BUNDLES, directory=DIR):
    from axis_scan import PROJECT

    project = (directory / "project.json").read_bytes()
    expect(digest(project) == PROJECT, "Different AXI experiment")
    spec = parse_json(project.decode())
    rtl = digest((directory / "axis_register.v").read_bytes())
    # These pieces preserve the published AXI source byte for byte.
    base = (ROOT / "theory/hindsight/Lib.antt").read_text()
    axis = "\n".join((THEORY / file).read_text() for file in ("Axis.antt", "Steps.antt", "Quote.antt"))
    parts = [base, axis]
    claims = []
    inputs = {}
    table = None
    for case, name in CASES.items():
        capture = (directory / (case + ".vcd")).read_bytes()
        path = bundles / case
        manifest = (path / "manifest.json").read_bytes()
        binding = parse_json(manifest.decode())["binding"]
        files = read_files(path, binding)
        report = read_record(files, "report.json")
        scan = read_record(files, "scan.json")
        expect(
            binding == report["binding"]
            and binding["capture"] == digest(capture)
            and binding["project"] == digest(canonical(spec))
            and binding["sources"] == {"axis_register.v": rtl}
            and binding["scan"] == digest(canonical([SETTINGS, "reset", 2])),
            "Different AXI capture, sampling or design",
        )
        expect(
            scan["format"] == report["format"] == "wirewitness.scan/1"
            and report["signals"] == scan["signals"] == LABELS
            and canonical(report["settings"]) == canonical(SETTINGS)
            and report["anchor"] == "reset"
            and report["event"] == spec["event"]
            and report["assume"] == [],
            "Unexpected signal order or capture semantics",
        )
        plant = scan["plant"]
        initial = scan["initial"]
        states = plant["domain"]["rows"]
        reset = sum(1 << i for i, s in enumerate(states) if s["parent"] is None)
        expect(
            type(initial) is int and len(states) == 4 and reset == initial == 1,
            "Different reset image",
        )
        key = canonical([plant, initial, binding["netlist"]])
        moves = plant["moves"]
        if table is None:
            table = key
            parts.append(machine(moves, initial))
        expect(table == key, "Four bundles must use the same AXI machine")
        samples, rows = timeline(files["timeline.csv"], capture, report)
        parts.append(quote(name, moves, initial, samples, rows, report["first_conflict"]))
        claims.extend(name + "-" + key for key in ("timeline", "focus", "boundary"))
        if report["first_conflict"] is None:
            parts.append(opposition(name, scan["detail"], report["focus"]))
            claims.append(name + "-opposition")
            parts.append(advice(name, scan["detail"], report["focus"], LABELS))
            claims.append(name + "-advice")
        else:
            expect(
                scan["detail"] is None and report["focus"]["opposed_through"] is None,
                "Unexpected paths on incompatible capture",
            )
        inputs[case] = {
            "capture": digest(capture),
            "manifest": digest(manifest),
            "scan": digest(files["scan.json"]),
            "timeline": digest(files["timeline.csv"]),
        }
    return "\n\n".join(parts) + "\n", claims, inputs


def selected(path):
    if path is None:
        return source()
    from scan_bundle import source as bundle_source

    try:
        return bundle_source(path)
    except (Error, ValueError, OSError, RecursionError) as exc:
        raise SystemExit(f"Cannot quote scan bundle. {exc}") from exc


def check(args, folder):
    upstream = args.upstream.resolve()
    text, claims, inputs = selected(args.bundle)
    check_source(upstream)
    project = folder / "scan"
    (project / "src").mkdir(parents=True)
    (project / "src/Lib.antt").write_text(text)
    config = {"name": "certificate", "mounts": {"std": str(upstream / "antt/lib")}}
    (project / "antt-project.json").write_text(json.dumps(config))
    cache = folder / "cache"
    cache.mkdir()
    receipt = recheck(project, cache, args.antt, args.core, args.runner, claims, extensions=())
    if selected(args.bundle) != (text, claims, inputs):
        raise SystemExit("Changed inputs during scan replay")
    return {**receipt, "inputs": inputs}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path, nargs="?", help="directory produced by ww scan -o")
    p.add_argument(
        "--emit", type=Path, help="write just the AnTT source to a new file without checking"
    )
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument("--out", type=Path, help="save a fresh two-kernel receipt")
    p.add_argument("--keep", type=Path, help="new directory for inspecting proof source")
    args = p.parse_args()
    for path in (args.out, args.keep, args.emit):
        if path is None:
            continue
        if args.bundle and path.resolve().is_relative_to(args.bundle.resolve()):
            p.error("Write outside the scan bundle to preserve its file manifest")
        if path.exists() or path.is_symlink():
            p.error(f"Choose a fresh output path. {path} already exists")
    if args.emit:
        if args.out or args.keep:
            p.error("--emit writes source alone and cannot accompany --out or --keep")
        text, claims, _ = selected(args.bundle)
        args.emit.parent.mkdir(parents=True, exist_ok=True)
        with args.emit.open("x", encoding="utf-8") as stream:
            stream.write(text)
        print(f"Wrote {len(claims)} unchecked AnTT claims to {args.emit}")
        return
    if args.keep:
        args.keep.mkdir(exist_ok=False, parents=True)
        result = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-scan-") as folder:
            result = check(args, Path(folder))
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.out:
        args.out.parent.mkdir(exist_ok=True, parents=True)
        with args.out.open("x", encoding="utf-8") as file:
            file.write(text + "\n")
    print(text)
    replay = "ww scan --replay" if args.bundle else "tools/check_scan.py"
    print(f"AnTT checks the quoted edges, masks and answers. Use {replay} for native replay.")


if __name__ == "__main__":
    main()
