#!/usr/bin/env python3
"""Build the probe planner from the actual filter design and its checked observer bundle."""

from __future__ import annotations

import argparse
import io
import sys
import tempfile
from base64 import b64decode
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from wirewitness import allocation_viewer
from wirewitness.allocation import MAX_FILES, Allocation
from wirewitness.capture import tap_bus
from wirewitness.common import canonical, digest, parse_json
from wirewitness.engine import Project, manifest, read_files
from wirewitness.scan import Scan
from wirewitness.spec import load_project, require

HERE = ROOT / "integration/filters"
PAGE = ROOT / "docs/allocation.html"
EXPERIMENT = "near-miss.zip"
SUBJECTS = ("s1", "s2", "s3", "s5")
CAPTURES = ("s3", "s5")
FILES = {"allocation.json", "closed.ww", "proof.json", "report.json", "s5-attached.sv"}
FILES.update(f"{s}-{name}.sv" for s in SUBJECTS for name in ("monitor", "instrumented"))


def sources():
    return {
        "project.json": (HERE / "marginal.json").read_bytes(),
        "README.md": (HERE / "near-miss.md").read_bytes(),
        **{
            name: (HERE / name).read_bytes()
            for name in [
                "LICENSE",
                "NOTICE",
                "prim_filter.sv",
                *(f"near-miss-{s}.vcd" for s in CAPTURES),
            ]
        },
        "WIREWITNESS-LICENSE.txt": (ROOT / "LICENSE").read_bytes(),
        "WIREWITNESS-NOTICE.txt": (ROOT / "docs/evidence/NOTICE").read_bytes(),
    }


def captures(study):
    result = {key: study["checks"][key]["capture"] for key in SUBJECTS}
    for key, item in result.items():
        focus = item["focus"]
        require(
            item["samples"] == len(item["bus"]) == 16
            and focus["sample"] == 4
            and focus["verdict"] == ("ambiguous" if key == "s5" else "failure")
            and "".join(item["bus"]).count("x") == 1
            and item["bus"][1][-2] == "x",
            f"Wrong capture or lost bit at {key}",
        )
        if key in CAPTURES:
            require(
                digest((HERE / f"near-miss-{key}.vcd").read_bytes()) == item["vcd_sha256"],
                f"Capture has changed at {key}",
            )
    return result


def verify(files, study):
    require(
        set(files) == FILES
        and parse_json(files["report.json"].decode()) == study["report"]
        and digest(files["closed.ww"]) == study["closed"]
        and digest(files["allocation.json"]) == study["record"],
        "Different filter subject",
    )
    for key in SUBJECTS:
        for name, sha in study["checks"][key]["sha256"].items():
            if name in ("monitor.sv", "instrumented.sv", "attached.sv"):
                require(digest(files[f"{key}-{name}"]) == sha, "Hardware differs from PDR inputs")


def build(folder, study):
    project = Project(*load_project(HERE / "marginal.json"), seconds=420)
    obj = Allocation.replay(project, folder, timeout=480)
    files = read_files(folder, project.binding, max_files=MAX_FILES)
    verify({k: v for k, v in files.items() if k != "report.html"}, study)
    return allocation_viewer.render(obj, files, project=sources(), captures=captures(study))


def unpack(page, experiment, entries, files, *, extra=()):
    """Inspect every member before reading it into a work directory."""
    payload = page.read_bytes().split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0]
    data = parse_json(payload.decode())
    offer = data["downloads"][experiment]
    raw = b64decode(offer["data"], validate=True)
    require(
        len(raw) == offer["bytes"] and digest(raw) == offer["sha256"] and len(raw) <= 5 * 1024**2,
        "Unexpected experiment archive",
    )
    keys = entries.keys() | set(extra) | {"evidence/" + name for name in files | {"manifest.json"}}
    with ZipFile(io.BytesIO(raw)) as archive:
        records = archive.infolist()
        require(
            len(records) == len(keys)
            and set(archive.namelist()) == keys
            and sum(r.file_size for r in records) <= 5 * 1024**2,
            "Unexpected project layout",
        )
        items = {k: archive.read(k) for k in keys}
    require(all(items[k] == body for k, body in entries.items()), "Different public sources")
    return data, items


def extract(study):
    data, items = unpack(PAGE, EXPERIMENT, sources(), FILES)
    files = {k: items["evidence/" + k] for k in FILES}
    verify(files, study)
    require(
        items["evidence/manifest.json"] == canonical(manifest(study["report"]["binding"], files)),
        "Different evidence manifest",
    )
    require(
        data["report"] == study["report"]
        and data["captures"] == captures(study)
        and data["transcript"] == study["closed"],
        "Different displayed results",
    )
    for key in SUBJECTS:
        name = key + "-monitor.sv"
        require(
            data["downloads"][name] == allocation_viewer._download(files[name]),
            "Wrong standalone monitor",
        )
    return data, items


def materialize(base, items):
    for name, value in items.items():
        path = base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(value)


def replay(study, items):
    with tempfile.TemporaryDirectory(prefix="ww-filter-lab ") as tmp:
        base = Path(tmp)
        materialize(base, items)
        path = base / "evidence"
        require(build(path, study) == PAGE.read_bytes(), "Generated page differs from the download")
        project = Project(*load_project(base / "project.json"), seconds=420)
        for name in CAPTURES:
            data = items[f"near-miss-{name}.vcd"]
            point = next(p for p in study["report"]["points"] if p["name"] == name)
            settings = {
                "clock": "near_miss.clk_i",
                "reset": "near_miss.rst_ni",
                "skip": 1,
                "map": tap_bus(data, "near_miss.captured", point["pins"]),
            }
            scan = Scan(
                project, data, settings, anchor="reset", target=4, allocation=path, timeout=420
            )
            scan.certify(timeout=420)
            r = scan.report()
            example = study["checks"][name]["capture"]
            require(
                r["focus"] == example["focus"]
                and r["unknown"] == 1
                and digest(scan.files()["closed.ww"]) == example["transcript"],
                f"Different diagnosis at {name}",
            )
            print(name, r["questions"], r["focus"]["verdict"], flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", type=Path, help="verified allocation to package")
    mode.add_argument(
        "--replay", action="store_true", help="recheck the published hardware and recordings"
    )
    mode.add_argument(
        "--render", action="store_true", help="rebuild the HTML from recorded data, offline"
    )
    args = p.parse_args()
    study = parse_json((HERE / "marginal-results.json").read_text())
    if args.build:
        PAGE.write_bytes(build(args.build, study))
    data, items = extract(study)
    if args.replay:
        replay(study, items)
    elif args.render:
        PAGE.write_bytes(allocation_viewer.page(data))
    print(PAGE.name, len(items), "files,", data["downloads"][EXPERIMENT]["sha256"])


if __name__ == "__main__":
    main()
