#!/usr/bin/env python3
"""Run a store/load sequence on PicoRV32 and re-diagnose the measured bus."""

import argparse
import json
import re
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from integrated import delta, measure
from run import HERE, ROOT, environment, obtain, save_project, usage

from wirewitness.attachment import check_attachment
from wirewitness.capture import options
from wirewitness.common import Budget, digest, execute, tool
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project, verify_bundle, write_bundle
from wirewitness.spec import require

PHASES = ("low_store", "high_store", "high_load", "immediate_store")


def simulate(sources, timeout):
    with TemporaryDirectory(prefix="ww-cpu-") as directory:
        wd = Path(directory)
        for name, data in sources.items():
            (wd / name).write_text(data)
        (wd / "pico_tb.sv").write_bytes((HERE / "pico_tb.sv").read_bytes())
        execute(
            [tool("iverilog"), "-g2012", "-s", "cpu_tb", "-o", "sim", *sources, "pico_tb.sv"],
            cwd=wd,
            timeout=timeout,
        )
        output = execute([tool("vvp"), "sim"], cwd=wd, timeout=timeout)
        raw = (wd / "bus.vcd").read_bytes()
    require("WIREWITNESS CPU PASS" in output.splitlines(), "Load/store sequence did not complete")
    # Remove only Icarus's wall-clock stamp. Keep transitions, Xs and timestamps.
    vcd = re.sub(rb"\A\$date\b.*?\$end\s*", b"", raw, count=1, flags=re.DOTALL)
    transfers = {name: [] for name in PHASES}
    for line in output.splitlines():
        if line.startswith("TRANSFER "):
            phase, cycle, ready, alarm = map(int, line.split()[1:])
            transfers[PHASES[phase]].append({"cycle": cycle, "ready": ready, "alarm": alarm})
    for name, rows in transfers.items():
        waits = 0 if name == "immediate_store" else 3
        require([r["ready"] for r in rows] == [0] * waits + [1], "Unexpected transfer length")
        require(
            [r["alarm"] for r in rows] == [int(name == "high_store")] * waits + [0],
            "Unexpected alarm sequence",
        )
    return vcd, transfers


def diagnose(project, vcd, transfers, pins, args):
    mapping = {p["net"]: "cpu_tb." + p["net"] for p in pins}
    rows = []
    for name, phase, channels, expected in [
        ("original", "high_store", None, "ambiguous"),
        ("target", "high_store", mapping, "failure"),
        ("other_region", "low_store", mapping, "clear"),
        ("read", "high_load", mapping, "clear"),
        ("ready", "immediate_store", mapping, "clear"),
    ]:
        cycle = transfers[phase][0]["cycle"]
        settings = options(project.spec, "cpu_tb", skip=cycle, reset="cpu_tb.resetn", mapping=channels)
        result = Diagnosis(project, vcd, settings, timeout=args.timeout)
        result.certify(args.timeout)
        directory = args.out / name
        result.save(directory)
        replay = Diagnosis.replay(project, vcd, settings, directory, args.timeout)
        require(replay.status == expected and replay.capture.unknown == 0, "Incorrect bus diagnosis")
        report = replay.report()
        rows.append(
            {
                "case": name,
                "cycle": cycle,
                "time": report["edge_times"][0],
                "channels": list(settings["map"]),
                "result": replay.status,
                "reason": report["reason"],
                "questions": report["questions"],
                "transcript_sha256": digest((directory / "closed.ww").read_bytes()),
                "replayed": True,
            }
        )
        print(name, cycle, replay.status, flush=True)
    return rows


def main():
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    parser.add_argument("--out", type=Path, default=ROOT / "build" / "pico")
    parser.add_argument("--bundle", type=Path, help="Recheck a completed picorv32 benchmark bundle")
    parser.add_argument("--route", action="store_true")
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    meta = json.loads((HERE / "sources.json").read_bytes())["picorv32"]
    cfg = json.loads((HERE / "cases/picorv32.json").read_bytes())
    require(not cfg["parameters"], "The memory-bus boundary requires the default CPU configuration")
    source = {"picorv32.v": obtain(meta, args.cache)}
    data = {
        "format": "wirewitness.pico/1",
        **environment(args.out, args.route),
        "source": meta,
        "timeout_s": args.timeout,
        "testbench_sha256": digest((HERE / "pico_tb.sv").read_bytes()),
        "bus_sha256": digest((HERE / "pico_bus.sv").read_bytes()),
    }
    where = args.bundle
    if where is None:
        print("Building the CPU trigger", flush=True)
        p = Project(cfg, source, seconds=args.timeout)
        trial = p.search(Budget(args.timeout))
        trial.certify(timeout=args.timeout)
        trial.validate(args.timeout)
        where = args.out / "trigger"
        write_bundle(where, trial)
    print("Replaying the CPU trigger", flush=True)
    project = Project(cfg, source, seconds=args.timeout)
    save_project(args.out / "project.wwproj", project)
    result = verify_bundle(project, where, eda=False, timeout=args.timeout)
    files = result.hardware()
    require("attached.sv" in files, "Expected a source-level CPU attachment")
    pins = result.report()["pins"]
    observer = files["monitor.sv"]
    attached = files["attached.sv"]
    data.update(
        {
            "binding": project.binding,
            "cost": result.cost,
            "pins": pins,
            "monitor_sha256": digest(observer.encode()),
            "attachment_sha256": digest(attached.encode()),
            "transcript_sha256": digest((where / "closed.ww").read_bytes()),
            "attachment_checks": check_attachment(
                project.circuit, pins, source, observer, attached, timeout=args.timeout
            ),
        }
    )
    sources = {
        **source,
        "monitor.sv": observer,
        "attached.sv": attached,
        "pico_bus.sv": (HERE / "pico_bus.sv").read_text(),
    }
    vcd, transfers = simulate(sources, args.timeout)
    (args.out / "bus.vcd").write_bytes(vcd)
    data.update({"capture_sha256": digest(vcd), "transfers": transfers})
    data["diagnoses"] = diagnose(project, vcd, transfers, pins, args)
    for kind, top in (("baseline", "pico_reference"), ("instrumented", "pico_observed")):
        print("Mapping", top, flush=True)
        data[kind] = measure("\n".join(sources.values()), top, args)
    data["delta"] = delta(data["baseline"], data["instrumented"])
    data.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
