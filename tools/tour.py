#!/usr/bin/env python3
"""Generate the offline studio from source, native evidence and EDA checks."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness.capture import options
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, canonical
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.spec import load_project
from wirewitness.viewer import STATIC, capture_case, case, entry, render

TIMEOUT = 300
CASES = (("mailbox", (0, 1, 2)), ("stream", (0,)), ("hidden", (1,)))


def scope_rows(raw):
    # Retain every scope sample in the UI, including channels deliberately
    # left out of the diagnosis. Never promote the trigger itself to evidence.
    from wirewitness.capture import changes, header

    tokens = iter(raw.decode().split())
    _, widths = header(tokens)
    values = {}
    rows = []
    for at, updates in changes(tokens, widths, set(widths)):
        if updates.get("c") == ["1"]:
            rows.append({k: int(values[k], 2) for k in ("t", "d", "p", "a", "v", "g", "s")})
        values.update({k: v[-1] for k, v in updates.items()})
    return rows


def compile_examples(folder):
    folder.mkdir(parents=True, exist_ok=False)
    for name, delays in CASES:
        cfg, sources = load_project(EXAMPLES / (name + ".json"))
        for delay in delays:
            out = folder / (name + str(delay))
            print("Building", out, flush=True)
            result = Project({**cfg, "delay": delay}, sources, seconds=TIMEOUT).search(Budget(TIMEOUT))
            result.certify(timeout=TIMEOUT)
            result.validate(TIMEOUT)
            result.synth(route=True, timeout=TIMEOUT)
            write_bundle(out, result)


def make(folder):
    items = []
    for name, delays in CASES:
        cfg, sources = load_project(EXAMPLES / (name + ".json"))
        profiles = []
        # Delay comparisons inspect prefixes of one and the same VCD.
        is_scope = name == "mailbox"
        if is_scope:
            raw = (ROOT / "integration" / "wbscope" / "readback.vcd").read_bytes()
        else:
            raw = (folder / (name + str(max(delays))) / "witnesses.vcd").read_bytes()
        for delay in delays:
            path = folder / (name + str(delay))
            print("Replaying", path, flush=True)
            p = Project({**cfg, "delay": delay}, sources, seconds=TIMEOUT)
            verify_bundle(p, path, timeout=TIMEOUT)
            inventory = p.circuit.inventory()
            profile = case({f.name: f.read_bytes() for f in path.iterdir() if f.is_file()})
            settings = (
                options(p.spec, "scope", skip=17)
                if is_scope
                else options(p.spec, "WireWitness.sample_bad", "WireWitness.clk")
            )
            where = folder / "diagnoses" / path.name
            if not where.exists():
                diagnosis = Diagnosis(p, raw, settings, timeout=TIMEOUT)
                diagnosis.certify(TIMEOUT)
                diagnosis.save(where)
            checked = Diagnosis.replay(p, raw, settings, where, TIMEOUT)
            print("  Capture", checked.status, checked.report()["reason"], flush=True)
            profile["capture"] = capture_case(checked, raw)
            if is_scope:
                profile["capture"]["source"] = "WBScope simulation · 32 words read over Wishbone"
                profile["capture"]["recording"] = scope_rows(raw)
            profiles.append(profile)
        items.append(entry(cfg, profiles, sources, inventory))
    (STATIC / "tour.json").write_bytes(canonical(items))
    (ROOT / "docs" / "demo.html").write_bytes(render(items))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=ROOT / "build" / "tour")
    parser.add_argument(
        "--build", action="store_true", help="compile trusted examples into a fresh folder first"
    )
    parser.add_argument(
        "--render", action="store_true", help="re-render the checked-in snapshot after a UI change"
    )
    args = parser.parse_args()
    if args.render:
        if args.build:
            parser.error("--render and --build cannot be combined")
        (ROOT / "docs" / "demo.html").write_bytes(
            render(json.loads((STATIC / "tour.json").read_bytes()))
        )
    else:
        if args.build:
            compile_examples(args.folder)
        make(args.folder)
