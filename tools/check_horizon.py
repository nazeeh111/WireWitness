#!/usr/bin/env python3
"""Reconstruct the public projects and recheck every embedded certificate."""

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

# Keep alternative time contracts on the same project bytes and taps.
# Names also serve as fresh --extract directory names.
CASES = (
    ("dispatch", "Dispatch · rejected offer", 4, True, None),
    ("skid", "AXI stream · skid buffer", 1, True, None),
    ("skid_hidden", "AXI stream · downstream only", 12, False, None),
    ("fifo", "FIFO · write while full", 0, True, None),
    ("bypass", "OpenTitan · input filter", 0, True, "finite"),
    ("alignment", "Pipeline · compare two samples", 1, True, "finite"),
    ("bypass-reset", "OpenTitan · input filter", 0, False, None),
    ("bypass-zero", "OpenTitan · input filter", 1, True, 0),
    ("skid-window", "AXI stream · skid buffer", 0, True, "finite"),
    ("fifo-window", "FIFO · write while full", 0, True, "finite"),
    ("serv", "SERV · response outside a request", 64, False, "finite"),
)
WINDOW = {
    "bypass": [[0, 6, 3], [1, 2, 0]],
    "bypass-zero": [[0, None, None], [1, 2, None]],
    "skid-window": [[0, 6, 0], [1, 2, 0]],
    "fifo-window": [[0, 3, 0]],
    "alignment": [[0, None, None], [1, 0, 1]],
    "serv": [[0, 3, 0], [1, 1, 0]],
}
PAGE = ROOT / "docs/horizon.html"
TIME = 480


def project_files(name, spec):
    cfg = spec["project"]
    path = ROOT / spec["file"] if name != "dispatch" else ROOT / "src/wirewitness/examples/dispatch.sv"
    files = {
        path.name: path.read_bytes(),
        "project.json": (json.dumps(cfg, indent=2) + "\n").encode(),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "NOTICE": (ROOT / "NOTICE").read_bytes(),
    }
    if name == "serv":
        files["SERV-LICENSE"] = (path.parent / "LICENSE").read_bytes()
    if name == "bypass":
        for suffix in ("LICENSE", "NOTICE"):
            files["OPENTITAN-" + suffix] = (path.parent / suffix).read_bytes()
    return path, files


def project(name, spec):
    path, files = project_files(name, spec)
    return Project(spec["project"], {path.name: files[path.name].decode()}, seconds=TIME), zip_files(
        files
    )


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


def check(build=None, *, eda=True, extract=None, refresh=False):
    plan = parse_json((ROOT / "benchmarks/horizon/protocol.json").read_text())["cases"]
    plan["alignment"] = {
        "project": parse_json((ROOT / "src/wirewitness/examples/alignment.json").read_text()),
        "file": "src/wirewitness/examples/pipeline.sv",
    }
    plan["serv"] = {
        "project": parse_json((ROOT / "integration/serv/stray.json").read_text()),
        "file": "integration/serv/serv_aligner.v",
    }
    if build is None:
        saved = PAGE.read_text().split('id="experiment">', 1)[1].split("</script>", 1)[0]
        items = parse_json(saved)["cases"]
        require(len(items) == len(CASES), "Missing public example")
        if refresh:
            # Re-render the interface and notices without replacing evidence.
            # A changed source or configuration requires an actual new build.
            for item, (name, *_) in zip(items, CASES, strict=True):
                base = name.partition("-")[0]
                _, files = project_files(base, plan[base])
                project_zip = item["downloads"]["project.zip"]
                raw = base64.b64decode(project_zip["data"], validate=True)
                require(digest(raw) == project_zip["sha256"], "Wrong project download hash")
                with zipfile.ZipFile(io.BytesIO(raw)) as z:
                    require(sorted(z.namelist()) == sorted(files), "Project layout changed")
                    for k, v in files.items():
                        require(k == "NOTICE" or z.read(k) == v, f"{k} changed. Rebuild the examples.")
                data = zip_files(files)
                project_zip.update(
                    data=base64.b64encode(data).decode(), bytes=len(data), sha256=digest(data)
                )
            PAGE.write_bytes(render(items))
            print(f"Rendered {len(items)} examples. Run without --render to verify the evidence.")
            return
    else:
        build.mkdir(parents=True)
    if extract:
        extract.mkdir(parents=True)
    checked = []
    with tempfile.TemporaryDirectory(prefix="ww-price-") as tmp:
        for i, (name, title, delay, compact, lookback) in enumerate(CASES):
            base = name.partition("-")[0]
            p, sources = project(base, plan[base])
            path = (build or extract or Path(tmp)) / name
            if build is not None:
                result = Horizon(
                    p,
                    implement=delay,
                    compact=compact,
                    delay_ram=name == "serv",
                    lookback=lookback,
                    timeout=TIME,
                )
                result.certify(timeout=TIME)
                if result.monitor:
                    result.validate(TIME)
                    result.mapping = ice40(result.hardware()["monitor.sv"], timeout=TIME)
                result.save(path)
            else:
                unpack(items[i]["downloads"]["evidence.zip"], path)
            out = Horizon.replay(p, path, timeout=TIME, eda=eda and build is None)
            actual = [[b["start"], b["cost"], b.get("minimum_history")] for b in out.intervals()]
            expected = (
                WINDOW[name]
                if lookback is not None
                else [[d, c, None] for d, c in plan[base]["prediction"]]
            )
            require(
                out.implement == delay
                and bool(out.tail) == compact
                and bool(out.ram) == (name == "serv")
                and out.lookback == lookback
                and actual == expected,
                f"Unexpected delayed plan for {name}",
            )
            files = read_files(path, p.binding)
            if name == "serv":
                from check_serv_quote import proof_inputs, source

                text, inputs = source(path)
                receipt = parse_json((ROOT / "docs/evidence/serv-ram.json").read_text())
                require(
                    proof_inputs(inputs) == receipt["inputs"]
                    and digest(text.encode()) == receipt["source"],
                    "Displayed SERV export differs from the quoted hardware",
                )
                comparison = parse_json((ROOT / "integration/serv/coded.json").read_text())
                run = comparison["compiler"]["trials"]["stray-ram"]
                require(
                    all(digest(files[k]) == v for k, v in run["sha256"].items())
                    and out.report()["monitor"] == run["monitor"]
                    and out.ram.record["channel"] == comparison["channel"],
                    "Different SERV transcript, pin order, RAM or handoff",
                )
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
    mode.add_argument(
        "--render",
        action="store_true",
        help="refresh interface and project notices only, without replay",
    )
    args = parser.parse_args()
    check(args.build, eda=not args.no_eda, extract=args.extract, refresh=args.render)
