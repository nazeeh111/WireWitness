#!/usr/bin/env python3
"""Replay every ZIP a visitor can download, including cross-platform exports."""

from __future__ import annotations

import base64
import io
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tour import CASES, EXAMPLES, READS, ROOT, STATIC, scope_rows

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.capture import options, sample
from wirewitness.common import canonical, parse_json
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project, verify_bundle
from wirewitness.resolution import Resolution
from wirewitness.spec import load_project, require
from wirewitness.viewer import archive, render

TIMEOUT = 300


def unpack(case, folder):
    encoded = base64.b64decode(case["bundle"], validate=True)
    data = {}
    with ZipFile(io.BytesIO(encoded)) as z:
        entries = z.infolist()
        require(
            len(entries) <= 24 and sum(x.file_size for x in entries) <= 256 * 1024 * 1024,
            "Gallery archive exceeds bundle limits",
        )
        for x in entries:
            name = x.filename
            require(
                name == Path(name).name and name not in {".", "..", ""} and name not in data,
                "Unsafe archive name",
            )
            blob = z.read(x)
            require(
                not any(
                    path in blob for path in (b"/Users/", b"/home/", b"/private/var/", b"/.work/")
                ),
                f"Found a local path in {name}",
            )
            data[name] = blob
            (folder / name).write_bytes(blob)
    require(archive(data) == encoded, "Noncanonical ZIP")
    require(data["report.json"] == canonical(case["report"]), "Visible report differs from ZIP")
    return data


def check():
    items = parse_json((STATIC / "tour.json").read_text())
    require(render(items) == (ROOT / "docs" / "demo.html").read_bytes(), "Stale HTML")
    for item, (name, delays) in zip(items, CASES, strict=True):
        cfg, src = load_project(EXAMPLES / (name + ".json"))
        require(cfg == item["config"] and src == item["sources"], f"Example {name} changed")
        for case, delay in zip(item["profiles"], delays, strict=True):
            print(f"Replaying {name} with delay {delay}", flush=True)
            p = Project({**cfg, "delay": delay}, src, seconds=TIMEOUT)
            require(item["nets"] == p.circuit.inventory(), "Stale inventory")
            with TemporaryDirectory() as wd:
                data = unpack(case, Path(wd))
                result = verify_bundle(p, Path(wd), timeout=TIMEOUT)
                require(result.record["detector"] == case["plan"], "Stale detector in studio")
                for field, filename in (
                    ("monitor", "monitor.sv"),
                    ("attachment", "attached.sv"),
                    ("vcd", "witnesses.vcd"),
                ):
                    require(case[field].encode() == data.get(filename, b""), f"Stale {field}")
            capture = case["capture"]
            raw = capture["input"].encode()
            if name == "mailbox":
                original = (ROOT / "integration/wbscope/readback.vcd").read_bytes()
                settings = options(p.spec, "scope", skip=17)
                require(capture["recording"] == scope_rows(original), "Stale scope words")
            elif name == "router":
                original = (ROOT / "integration/router/router.vcd").read_bytes()
                settings = options(p.spec, "router_tb", skip=1, reset="router_tb.rst")
            else:
                original = item["profiles"][-1]["vcd"].encode()
                settings = options(p.spec, "WireWitness.sample_bad", "WireWitness.clk")
            require(raw == original, "Stale input VCD")
            with TemporaryDirectory() as wd:
                data = unpack(capture, Path(wd))
                d = Diagnosis.replay(p, raw, settings, Path(wd), TIMEOUT)
                require(d.traces["signals"] == capture["signals"], "Stale capture lane labels")
                require(
                    capture["output"].encode() == data.get("compatible.vcd", b""), "Stale completions"
                )
            if name == "router":
                policy = capture["resolution"]
                with TemporaryDirectory() as wd:
                    data = unpack(policy, Path(wd))
                    r = Resolution.replay(p, raw, settings, READS, Path(wd), TIMEOUT)
                    model = ROOT / "docs/evidence/router/bundle/adversary.json"
                    require(
                        model.read_bytes() == data["adversary.json"], "Different direct AnTT model"
                    )
                    extra = {**settings, "map": {"full": "router_tb.full", "lane": "router_tb.lane"}}
                    values = {
                        (f.signal, f.cycle): int(f.value)
                        for f in sample(p.fresh().window, raw, extra).facts
                    }
                    require(
                        policy["recorded"] == [values[k, t] for k, t, _ in r.menu],
                        "Incorrect read demonstration",
                    )
    print("All gallery designs, captures and evidence bundles replayed.")


if __name__ == "__main__":
    check()
