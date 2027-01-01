"""Check the 23-clock broadcaster lab against the frozen RTL and issued files."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from recovery_lab import ROOT, check_page, run, simulate

sys.path.insert(0, str(ROOT))
from integration.fanout.refine import prove
from integration.fanout.study import HERE, stage
from wirewitness.common import canonical
from wirewitness.engine import read_files, write_files
from wirewitness.spec import require
from wirewitness.trial_viewer import _graph

PAGE = ROOT / "docs/phase.html"
WW = (sys.executable, "-B", ROOT / "ww")


def replay(work, args, name):
    """Even when the optimizer cannot run, replay must regenerate the price task."""
    sentinel = work / "z3"
    sentinel.write_text("#!/bin/sh\ntouch unexpected-search\nexit 1\n")
    sentinel.chmod(0o755)
    return json.loads(
        subprocess.check_output(
            [*args, "--replay", name],
            cwd=work,
            timeout=300,
            env={**os.environ, "PATH": str(work) + os.pathsep + os.environ["PATH"]},
        )
    )


def altered(work, args, report):
    """Rehash a different fee and a matching total. Replaying the old proof must fail."""
    binding = report["binding"]
    files = read_files(work / "learned", binding)
    record = json.loads(files["tighten.json"])
    cert = record["certificate"]
    cert["prices"][0][1] -= 1
    cert["lower"] -= 1
    write_files(work / "altered", binding, {**files, "tighten.json": canonical(record)})
    result = subprocess.run(
        [*args, "--replay", "altered"], cwd=work, timeout=300, capture_output=True, check=False
    )
    require(
        result.returncode == 2 and b"Proof obligations differ" in result.stderr,
        "Changed and rehashed price should invalidate the saved questions",
    )


def generate(work):
    stage(work)
    original = json.loads(
        run(
            work,
            *WW,
            "trial",
            "project.json",
            "--keep-pins",
            "--drive-limit",
            "0",
            "--experiment",
            "capture",
            "--only",
            "sticky@39",
            "-o",
            "evidence",
            "--json",
        )
    )
    trial = json.loads((work / "evidence/trial.json").read_bytes())
    graph = _graph(trial, original, lambda v, n: format(v, f"0{n}b"))
    require(
        graph == json.loads((HERE / "graph.json").read_bytes())
        and original["legal_words"] == list(range(16))
        and original["pins_lsb"] == ["ready0", "ready1", "valid0", "valid1"],
        "Different graph or probe order",
    )
    monitor = "capture/fault.sv"
    wave = HERE / "capture.vcd"
    log = simulate(work, "ww_trial", monitor, "capture/experiment.sv", "+waves")
    require(b"EXPERIMENT MATCH steps=54 reads=1" in log, "Unexpected comparison")
    fresh = (work / "trial.vcd").read_bytes()
    require(re.sub(rb"^\$date\n[^\n]*\n\$end\n", b"", fresh) == wave.read_bytes(), "Changed capture")
    args = (*WW, "trial-diagnose", "project.json", "evidence", wave, "--json")
    issue = json.loads(run(work, *args, "--tighten", "-o", "next"))
    require(issue == replay(work, args, "next"), "Changed plan on replay")
    price = issue["recovery"]
    require(
        issue["proof"] == "rattle"
        and issue["matching_tables"] == "49152"
        and price["direct_readings"] == price["minimum_direct"] == 12
        and price["prior_lower"] == 20
        and price["prior_clocks"] == 25
        and price["clocks"] == price["clock_lower"] == 23,
        "Unexpected price or schedule",
    )
    observed = HERE / "readings.txt"
    drive = "next/readback.sv"
    reply = simulate(work, "ww_readback", monitor, drive)
    require(reply == observed.read_bytes(), "Changed measurement")
    # No planner flag here. The header identifies the issued test.
    answers = (*args, "--readback", observed)
    learned = json.loads(run(work, *answers, "-o", "learned"))
    require(
        learned == replay(work, answers, "learned")
        and not (work / "unexpected-search").exists()
        and learned["alarm_words"] == [7, 13]
        and learned["recovery"] == price
        and (work / drive).read_bytes() == (work / "learned/readback.sv").read_bytes()
        and simulate(work, "ww_readback", "learned/recovered.sv", drive) == reply,
        "Recovered behavior or repeated measurement changed",
    )
    altered(work, answers, learned)
    print(
        "Rebuilt all 188 moves, priced 23 edges, recovered words 7 and 13 and rejected a changed price."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pdr", action="store_true", help="also check all post-reset continuations in ABC"
    )
    parser.add_argument("--render", action="store_true", help="update docs/phase.html")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ww price ") as tmp:
        work = Path(tmp) / "run"
        generate(work)
        page = (work / "learned/report.html").read_bytes() if args.render else PAGE.read_bytes()
        check_page(work, page, example=HERE, prices="tighten.json")
        if args.pdr:
            prove(work)
    if args.render:
        require(not PAGE.is_symlink(), "Refusing to replace a linked report")
        PAGE.write_bytes(page)


if __name__ == "__main__":
    main()
