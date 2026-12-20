#!/usr/bin/env python3
"""Derive the shared-bus demonstration from recorded, independently replayable samples."""

from __future__ import annotations

import argparse
import base64
import sys

from deps import ROOT

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.channel_viewer import case, render
from wirewitness.common import parse_json
from wirewitness.engine import read_files
from wirewitness.spec import require
from wirewitness.viewer import archive

PAGE = ROOT / "docs/channel.html"


def replay_hidden():
    from wirewitness.channel import Channel
    from wirewitness.engine import Project
    from wirewitness.spec import load_project

    project = Project(*load_project(ROOT / "src/wirewitness/examples/requests.json"))
    bundle = ROOT / "docs/evidence/channel/hidden/bundle"
    events = parse_json((bundle / "channel.json").read_text())["events"]
    channel = Channel.replay(project, ["mem_wstrb"], events[1:], bundle, timeout=420)
    require(channel.hidden, "Expected conflicting CPU requests")


def published():
    records = parse_json((ROOT / "integration/channel/results.json").read_text())
    require(records["native_replay"] is True, "The CPU recording needs a checked channel replay")
    examples = []
    for name, label in (
        ("requests", "PicoRV32 · memory bus"),
        ("axis", "AXI stream · from reset"),
        ("any", "AXI stream · any state"),
        ("hidden", "Missing address bit"),
    ):
        path = ROOT / "docs/evidence/channel" / name / "bundle"
        report = parse_json((path / "report.json").read_text())
        files = read_files(path, report["binding"])
        hidden = name == "hidden"
        log = {} if hidden else records["experiments"][name]
        cpu = name in ("requests", "hidden")
        names = (
            ["Stalled load", "Stalled store", "Partial store accepted"]
            if cpu
            else ["Spill to temporary slot", "Refill output"]
        )
        item = case(
            files,
            ["mem_wstrb"] if hidden else ["high", "mem_wstrb"] if cpu else report["sender"],
            label=label,
            event_names=names,
            samples=log.get("cpu_samples", ()),
        )
        if hidden:
            require(
                item["hidden"] == [0, 1]
                and item["events"] == examples[0]["events"]
                and item["changes"] == [["in:0:high", 0, 1]]
                and "channel.sv" not in item["files"],
                "Expected one missing address bit and no generated RTL",
            )
        else:
            require(
                item["sha"] == log["inputs"]
                and item["files"]["channel.sv"]["sha"] == log["channel_sv"],
                "Simulation inputs changed",
            )
        require(
            base64.b64decode(item["files"]["evidence.zip"]["data"]) == archive(files),
            "Changed channel archive",
        )
        if cpu and not hidden:
            require(
                len(item["samples"]) == 18 and item["samples"][6][0] == 33, "Missing processor samples"
            )
        examples.append(item)
    return render(examples)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true", help="regenerate the offline channel display")
    parser.add_argument("--replay", action="store_true", help="replay the hidden CPU case natively")
    args = parser.parse_args()
    if args.replay:
        replay_hidden()
    page = published()
    if args.render:
        PAGE.write_bytes(page)
    require(page == PAGE.read_bytes(), "Regenerate the channel demonstration with --render")
    print("Observation channel page matches four archived bundles and the CPU samples.")
