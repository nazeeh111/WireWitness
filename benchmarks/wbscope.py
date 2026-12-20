#!/usr/bin/env python3
"""Exercise a generated trigger through real WBScope RTL and a Wishbone reader."""

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

from run import ROOT, environment, obtain, usage

BASE = ROOT / "integration" / "wbscope"
sys.path.insert(0, str(BASE))

import readback

from wirewitness.capture import options
from wirewitness.cli import EXAMPLES
from wirewitness.common import Budget, digest, execute, tool
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.spec import load_project, require
from wirewitness.validation import ice40

SOURCE = {
    "repo": "ZipCPU/wbscope",
    "rev": "999f35f445817f69be3cd826cc66287f4cc760f7",
    "file": "rtl/wbscope.v",
    "sha256": "7e2366383f8a3437d57c4005d0ef260725921989dc47af1ebec213a34739ce43",
}
TIME = 600


def simulate(sources):
    with tempfile.TemporaryDirectory(prefix="ww-scope-") as td:
        wd = Path(td)
        for key, src in sources.items():
            (wd / key).write_text(src)
        (wd / "readback_tb.sv").write_text((BASE / "readback_tb.sv").read_text())
        execute(
            [tool("iverilog"), "-g2012", "-s", "readback_tb", "-o", "sim", *sources, "readback_tb.sv"],
            cwd=wd,
            timeout=TIME,
        )
        result = execute([tool("vvp"), "sim"], cwd=wd, timeout=TIME)
    require(
        "WIREWITNESS SCOPE PASS" in result.splitlines(), "Missing trigger or Wishbone acknowledgement"
    )
    return readback.parse(result)


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "scope")
    p.add_argument("--route", action="store_true")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    machine = environment(args.out, args.route)
    scope = obtain(SOURCE, args.cache)
    cfg, source = load_project(EXAMPLES / "mailbox.json")
    cfg["delay"] = 1
    project = Project(cfg, source, seconds=TIME)
    monitor = project.search(Budget(TIME))
    monitor.certify(timeout=TIME)
    monitor.validate(TIME)
    require([p["net"] for p in monitor.report()["pins"]] == ["ack", "put"], "Bridge pin map differs")
    where = args.out / "monitor"
    write_bundle(where, monitor)
    verify_bundle(Project(cfg, source, seconds=TIME), where, timeout=TIME)
    template = (BASE / "bridge.sv").read_text()
    require(template.count("integer TRIGGER = 2") == 1, "Changed trigger parameter")
    results = {
        "format": "wirewitness.wbscope/1",
        **machine,
        "timeout_s": TIME,
        "binding": project.binding,
        "transcript_sha256": digest((where / "closed.ww").read_bytes()),
        "integration_sha256": {
            name: digest((BASE / name).read_bytes())
            for name in ("bridge.sv", "readback_tb.sv", "readback.py")
        },
        "upstream": SOURCE,
        "trigger_delay": 1,
        "scope_depth": 32,
        "monitor_sha256": digest(monitor.hardware()["monitor.sv"].encode()),
        "variants": {},
    }
    for k, name in [(2, "compiled"), (1, "manual"), (0, "any_write")]:
        bridge = template.replace("integer TRIGGER = 2", f"integer TRIGGER = {k}")
        sources = {
            **source,
            "monitor.sv": monitor.hardware()["monitor.sv"],
            "bridge.sv": bridge,
            "wbscope.v": scope,
        }
        if k in (1, 2):
            values = simulate(sources)
            data = readback.vcd(values)
            require(
                len(values) == 32 and data == (BASE / "readback.vcd").read_bytes(),
                "Scope recording changed",
            )
            print(name, "captured", len(values), "Wishbone data words", flush=True)
            if k == 2:
                (args.out / "readback.vcd").write_bytes(data)
                results.update(
                    {
                        "samples": len(values),
                        "input_sha256": digest(data),
                        "interrupts": 1,
                        "first_tag": values[0] >> 16,
                        "last_tag": values[-1] >> 16,
                        "trigger_tags": [v >> 16 for v in values if v >> 14 & 1],
                        "diagnoses": [],
                    }
                )
                for delay, expect in ((0, "ambiguous"), (1, "failure")):
                    q = Project({**cfg, "delay": delay}, source, seconds=TIME)
                    settings = options(q.spec, "scope", skip=17)
                    d = Diagnosis(q, data, settings, timeout=TIME)
                    d.certify(TIME)
                    directory = args.out / f"diagnosis-{delay}"
                    d.save(directory)
                    check = Diagnosis.replay(q, data, settings, directory, TIME)
                    require(check.status == expect, "Unexpected diagnosis")
                    results["diagnoses"].append(
                        {
                            "delay": delay,
                            "result": check.status,
                            "reason": check.report()["reason"],
                            "obligations": len(check.problems),
                            "transcript_sha256": digest((directory / "closed.ww").read_bytes()),
                        }
                    )
                    print(delay, check.status, flush=True)
        metric = ice40(
            "\n".join(sources.values()), top="mailbox_capture", route=args.route, timeout=TIME
        )
        results["variants"][name] = {**metric, "wishbone_readback": k in (1, 2)}
        print(name, "FF", metric["ff"], "LUT4", metric["lut4"], flush=True)
    results.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
