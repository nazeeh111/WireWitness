#!/usr/bin/env python3
"""Make the six-history memory experiment and verify its downloadable project."""

from __future__ import annotations

import argparse
import base64
import csv
import io
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from deps import ROOT

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.capture import tap_bus
from wirewitness.common import canonical, digest, parse_json
from wirewitness.engine import Project, manifest, read_files
from wirewitness.horizon import Horizon
from wirewitness.scan import Scan
from wirewitness.spec import load_project, require
from wirewitness.viewer import STATIC, document, encoded

PAGE = ROOT / "docs/state.html"
AXI = ROOT / "integration/axil_write"
NAMES = "ABCDEF"
PROJECT = {"payload.json", "axil_reg_if_wr.v"}
FILES = {
    "report.json",
    "horizon.json",
    "proof.json",
    "closed.ww",
    "miter.json",
    "check.ys",
    "attached.sv",
    "check.sv",
    "monitor.sv",
    "instrumented.sv",
    "reference.sv",
    "relation.sv",
    "replay_tb.sv",
    *(f"pair-{k}.vcd" for k in range(1, 6)),
}


def read(p):
    return parse_json(p.read_text())


def waveform(example):
    """Pre-edge samples on a synthetic viewer timebase with one skipped reset edge."""
    lines = [
        "$timescale 1ns $end",
        "$comment Six separate simulations. 10 ns per sample is a display convention. $end",
    ]
    frames = [[] for _ in range(10)]
    edges = [[] for _ in range(10)]
    initial, rising = [], []
    fixed = example["fixed_payload_msb_first"]
    for label, trace in zip(NAMES, example["traces"], strict=True):
        lines.append(f"$scope module {label} $end")

        def register(name, width, label=label):
            ref = label + "_" + name
            suffix = "" if width == 1 else f" [{width - 1}:0]"
            lines.append(f"$var wire {width} {ref} {name}{suffix} $end")
            return ref

        clk, rst = register("clk", 1), register("rst", 1)
        initial += ["0" + clk, "1" + rst]
        rising.append("1" + clk)
        signals = trace["signals"]
        for name in signals:
            register(name, 1)
        for name, bits in fixed.items():
            initial.append(f"b{bits} {register(name, len(bits))}")
        code, bus = register("code", 3), register("probe", 3)
        lines.append("$upscope $end")
        for t, (frame, after) in enumerate(zip(frames, edges, strict=True)):
            frame.extend(["0" + clk, "0" + rst])
            frame.extend(bits[t] + label + "_" + name for name, bits in signals.items())
            pins = "".join(signals[name][t] for name in reversed(example["probe_lsb_first"]))
            frame += [f"b{trace['code'][t]:03b} {code}", f"b{pins} {bus}"]
            after += ["1" + clk, trace["sticky_after"][t] + label + "_ww_sticky"]
    lines.extend(["$enddefinitions $end", "#0", *initial, "#5", *rising])
    for t, (frame, after) in enumerate(zip(frames, edges, strict=True), start=1):
        lines.extend([f"#{10 * t}", *frame, f"#{10 * t + 5}", *after])
    return ("\n".join(lines) + "\n").encode()


def sources():
    return {
        **{f"project/{name}": (AXI / name).read_bytes() for name in PROJECT},
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "NOTICE": (ROOT / "docs/evidence/NOTICE").read_bytes(),
        "six.json": (AXI / "six.json").read_bytes(),
        "six.vcd": waveform(read(AXI / "six.json")),
    }


def scans(project, path, observer, data):
    """Diagnose using only the three bus bits, never the event column."""
    for name in NAMES:
        settings = {
            "clock": name + ".clk",
            "reset": name + ".rst",
            "skip": 1,
            "map": tap_bus(data, name + ".probe", observer.monitor.pins),
        }
        scan = Scan(project, data, settings, anchor="reset", target=5, horizon=path, timeout=480)
        scan.certify(timeout=480)
        report = scan.report()
        require(report["proof"] == "rattle" and report["known"] == 30, "Missing packed-bus check")
        print(name, report["questions"], "scan obligations accepted", flush=True)
        yield f"timelines/{name}.csv", scan.timeline()


def package(folder, binding):
    bundle = read_files(folder, binding)
    bundle.pop("report.html", None)
    require(set(bundle) == FILES, "Unexpected D4 bundle")
    bundle["manifest.json"] = canonical(manifest(binding, bundle))
    entries = {**sources(), **{f"evidence/{name}": data for name, data in bundle.items()}}
    project = Project(*load_project(AXI / "payload.json"), seconds=240)
    observer = Horizon.replay(project, folder, timeout=480)
    entries.update(scans(project, folder, observer, entries["six.vcd"]))
    out = io.BytesIO()
    with ZipFile(out, "w") as archive:
        for name, data in sorted(entries.items()):
            entry = ZipInfo(name)
            entry.compress_type = ZIP_DEFLATED
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    return out.getvalue()


def contents(data, subject):
    expected = sources()
    keys = (
        set(expected)
        | {f"timelines/{x}.csv" for x in NAMES}
        | {"evidence/manifest.json", *(f"evidence/{k}" for k in FILES)}
    )
    with ZipFile(io.BytesIO(data)) as z:
        info = z.infolist()
        require(
            len(info) == len(keys)
            and set(z.namelist()) == keys
            and sum(item.file_size for item in info) <= 8 * 1024 * 1024
            and all(
                item.compress_type == ZIP_DEFLATED and item.external_attr == 0o100644 << 16
                for item in info
            ),
            "Invalid D4 project archive",
        )
        files = {name: z.read(name) for name in keys}
    require(all(files[k] == v for k, v in expected.items()), "Changed project or traces")
    evidence = {name: files["evidence/" + name] for name in FILES}
    require(
        files["evidence/manifest.json"] == canonical(manifest(subject["binding"], evidence)),
        "Inconsistent evidence manifest",
    )
    for name in subject.keys() - {"binding", "manifest"}:
        require(digest(evidence[name]) == subject[name], f"Different quotation subject {name}")
    traces = read(AXI / "six.json")
    for name, sha in traces["sha256"].items():
        require(
            digest(evidence.get(name) or expected["project/" + name]) == sha,
            f"Wrong trace input {name}",
        )
    report = parse_json(evidence["report.json"].decode())
    require(
        report["proof"] == "rattle"
        and report["binding"] == subject["binding"]
        and report["monitor"]["legal_data"]["all_menu"],
        "Missing full-menu result",
    )
    return files


def decisions(files):
    result = []
    for name, t in zip(NAMES, read(AXI / "six.json")["traces"], strict=True):
        rows = list(csv.DictReader(io.StringIO(files[f"timelines/{name}.csv"].decode())))
        require(len(rows) == 10, "Wrong scan length")
        times = []
        for i, r in enumerate(rows):
            bit = t["signals"]["queued"][i]
            decided = int(r["decided_at"])
            require(
                int(r["sample"]) == i
                and r["verdict"] == ("failure" if bit == "1" else "clear")
                and i <= decided <= min(i + 1, 9),
                "Wrong packed-bus decision",
            )
            times.append(decided)
        result.append(times)
    return result


def placement():
    profiles = read(ROOT / "benchmarks/residual/pulse-results.json")["profiles"]
    result = {}
    for d in (64, 128):
        rows = result[str(d)] = []
        for k in (1, 3, 8, 10):
            p = profiles[f"d{d}cap{k}"]
            routes = p["routes"]
            cells = {r["logic_cells"] for r in routes}
            require(
                [r["seed"] for r in routes] == [1, 7, 29] and len(cells) == 1,
                "Expected three equal areas",
            )
            rows.append(
                {
                    "cap": k,
                    "data": p["data_bits"],
                    "ff": p["mapping"]["ff"],
                    "lut": p["mapping"]["lut4"],
                    "cells": cells.pop(),
                }
            )
    return result


def build_page(data, files):
    config = {
        "placement": placement(),
        "decisions": decisions(files),
        "archive": encoded(data),
        "sha256": digest(data),
        "simulation": read(AXI / "six.json"),
        "monitor": files["evidence/monitor.sv"].decode(),
        "waveform": files["six.vcd"].decode(),
        "questions": parse_json(files["evidence/report.json"].decode())["questions"],
        "transcript": digest(files["evidence/closed.ww"]),
    }
    return document(
        "state.html", (STATIC / "state.css").read_text(), (STATIC / "state.js").read_text(), config
    )


def unpack(files, target):
    for name, raw in files.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--build", type=Path, help="create the lab from a checked D4 --legal-data export"
    )
    mode.add_argument(
        "--render", action="store_true", help="keep the published ZIP and refresh the view"
    )
    mode.add_argument(
        "--replay", action="store_true", help="replay evidence and EDA checks from the page"
    )
    args = parser.parse_args()
    subject = read(ROOT / "docs/evidence/axi-spacing.json")["inputs"]
    if args.build:
        data = package(args.build, subject["binding"])
    else:
        payload = parse_json(PAGE.read_text().split('id="experiment">', 1)[1].split("</script>", 1)[0])
        data = base64.b64decode(payload["archive"], validate=True)
        require(digest(data) == payload["sha256"], "Changed archive checksum")
    files = contents(data, subject)
    html = build_page(data, files)
    if args.replay:
        with tempfile.TemporaryDirectory() as td:
            target = Path(td)
            unpack(files, target)
            project = Project(*load_project(target / "project/payload.json"), seconds=240)
            observer = Horizon.replay(project, target / "evidence", timeout=480)
            require(observer.report()["monitor"]["data_states"] == 6, "Wrong D4 monitor")
            for name, timeline in scans(project, target / "evidence", observer, files["six.vcd"]):
                require(files[name] == timeline, f"Different replay for {name}")
            print("Native replay and EDA checks passed for the downloadable D4 project.")
    if args.replay:
        require(PAGE.read_bytes() == html, "Page differs from checked sources")
    else:
        PAGE.write_bytes(html)
    print(f"{len(html):,} bytes, ZIP SHA-256 {digest(data)}")


if __name__ == "__main__":
    main()
