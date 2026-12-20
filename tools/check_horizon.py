#!/usr/bin/env python3
"""Reconstruct the four public projects and recheck every embedded certificate."""

import argparse
import base64
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from deps import ROOT

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import digest, parse_json
from wirewitness.engine import Project, read_files
from wirewitness.horizon import Horizon
from wirewitness.horizon_viewer import case, render
from wirewitness.spec import require
from wirewitness.validation import ice40
from wirewitness.viewer import zip_files

CASES = (
    ("dispatch", "Dispatch · rejected offer", 4, True),
    ("skid", "AXI stream · skid buffer", 1, True),
    ("skid_hidden", "AXI stream · downstream only", 12, False),
    ("fifo", "FIFO · write while full", 0, True),
)
PAGE = ROOT / "docs/horizon.html"
TIME = 480


def project(name, spec):
    cfg = spec["project"]
    path = ROOT / spec["file"] if name != "dispatch" else ROOT / "src/wirewitness/examples/dispatch.sv"
    p = Project(cfg, {path.name: path.read_text()}, seconds=TIME)
    files = {
        path.name: path.read_bytes(),
        "project.json": (json.dumps(cfg, indent=2) + "\n").encode(),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "NOTICE": (ROOT / "NOTICE").read_bytes(),
    }
    return p, zip_files(files)


def unpack(payload, path):
    raw = base64.b64decode(payload["data"], validate=True)
    require(digest(raw) == payload["sha256"], "Wrong download hash")
    path.mkdir()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        for info in z.infolist():
            name = info.filename
            require(
                Path(name).name == name
                and name not in ("", ".", "..")
                and not info.is_dir()
                and info.compress_type == zipfile.ZIP_STORED,
                "Unexpected evidence archive entry",
            )
            with (path / name).open("xb") as f:
                f.write(z.read(info))


def check(build=None, *, eda=True, extract=None):
    plan = parse_json((ROOT / "benchmarks/horizon/protocol.json").read_text())["cases"]
    if build is None:
        saved = PAGE.read_text().split('id="experiment">', 1)[1].split("</script>", 1)[0]
        items = parse_json(saved)["cases"]
        require(len(items) == len(CASES), "Missing public example")
    else:
        build.mkdir(parents=True)
    if extract:
        extract.mkdir(parents=True)
    checked = []
    with tempfile.TemporaryDirectory(prefix="ww-price-") as tmp:
        for i, (name, title, delay, compact) in enumerate(CASES):
            p, sources = project(name, plan[name])
            path = (build or extract or Path(tmp)) / name
            if build is not None:
                result = Horizon(p, implement=delay, compact=compact, timeout=TIME)
                result.certify(timeout=TIME)
                if result.monitor:
                    result.validate(TIME)
                    result.mapping = ice40(result.hardware()["monitor.sv"], timeout=TIME)
                result.save(path)
            else:
                unpack(items[i]["downloads"]["evidence.zip"], path)
            out = Horizon.replay(p, path, timeout=TIME, eda=eda and build is None)
            actual = [[row["start"], row["cost"]] for row in out.intervals()]
            require(
                out.implement == delay
                and bool(out.tail) == compact
                and actual == plan[name]["prediction"],
                f"Unexpected delayed plan for {name}",
            )
            files = read_files(path, p.binding)
            checked.append(case(files, label=title, sources=sources))
            print(name, actual, len(out.problems), "native obligations", flush=True)
    data = render(checked)
    if build is not None:
        PAGE.write_bytes(data)
    require(PAGE.read_bytes() == data, "Stale page, source or evidence bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--extract", type=Path, help="retain each checked bundle under a fresh directory"
    )
    mode.add_argument(
        "--build",
        type=Path,
        help="build new bundles in a fresh directory and replace docs/horizon.html",
    )
    parser.add_argument(
        "--no-eda", action="store_true", help="on replay skip rerunning external hardware checks"
    )
    args = parser.parse_args()
    check(args.build, eda=not args.no_eda, extract=args.extract)
