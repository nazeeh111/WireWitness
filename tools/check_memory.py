#!/usr/bin/env python3
"""Replay the published FIFO project and verify the exact downloadable evidence."""

from __future__ import annotations

import argparse
import sys

from deps import ROOT

sys.path.insert(0, str(ROOT / "src"))

from wirewitness.common import parse_json
from wirewitness.engine import Project, read_files
from wirewitness.spec import load_project, require
from wirewitness.tracking import Tracker
from wirewitness.viewer import archive, encoded

PROJECT = ROOT / "integration/stream_fifo/project.json"
BUNDLE = ROOT / "docs/evidence/stream_fifo/bundle"
PAGE = ROOT / "docs/memory.html"


def check(render=False):
    project = Project(*load_project(PROJECT), seconds=420)
    files = read_files(BUNDLE, project.binding)
    result = Tracker.replay(project, BUNDLE, timeout=420)
    report = result.report()
    require(
        report["cost"] == 1
        and report["memory"]["states"] == 9
        and report["memory"]["minimal_for_pins"]
        and not report["lookback"]["finite"],
        "Unexpected FIFO result",
    )
    page = result.render(files)
    if render:
        PAGE.write_bytes(page)
    require(PAGE.read_bytes() == page, "Regenerate the continuous-observer demo with --render")
    payload = parse_json(page.decode().split('id="experiment">')[1].split("</script>")[0])
    require(
        payload["downloads"]["evidence.zip"]["data"] == encoded(archive(files)),
        "The evidence download changed",
    )
    require(payload["report"]["control"] == report["control"], "Wrong control model in report")
    print(
        "FIFO replay passed: continuous observer, original attachment, paired histories and downloads."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--render", action="store_true", help="update the local, self-contained page after replay"
    )
    check(parser.parse_args().render)
