"""The 0.13 default and tighter SPI drives must both read the same alarm."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / d) for d in ("src", "tools", ".")]
from recovery_lab import run, simulate

from integration.admission import oracle as admission
from wirewitness.spec import require


def check(work):
    admission.stage(work)
    ww = (sys.executable, "-B", ROOT / "ww")
    run(
        work,
        *ww,
        "trial",
        "project.json",
        "--keep-pins",
        "--drive-limit",
        "0",
        "-o",
        "evidence",
        "--experiment",
        "capture",
        "--only",
        "sticky@143",
    )
    dut = "evidence/monitor.sv"
    log = simulate(work, "ww_trial", dut, "capture/experiment.sv", "+waves")
    require(b"EXPERIMENT MATCH steps=155 reads=1" in log, "Changed SPI capture")
    cmd = (
        *ww,
        "trial-diagnose",
        "project.json",
        "evidence",
        "trial.vcd",
        "--raw-budget",
        "5",
        "--json",
    )

    def issue(name, *extra):
        report = json.loads(run(work, *cmd, *extra, "-o", name))
        replay = json.loads(run(work, *cmd, *extra, "--replay", name))
        require(report == replay and report["proof"] == "rattle", "Changed diagnosis replay")
        return report

    for mode, clocks, bound in (("default", 146, 21), ("short", 144, 144)):
        flag = ["--tighten"] if mode == "short" else []
        first = issue(mode, *flag)
        plan = first["recovery"]
        require(
            first["matching_tables"] == "1024"
            and plan["direct_readings"] == 5
            and (plan["clocks"], plan["clock_lower"]) == (clocks, bound),
            "Unexpected SPI plan",
        )
        bench = mode + "/readback.sv"
        data = simulate(work, "ww_readback", dut, bench)
        answer = mode + ".txt"
        (work / answer).write_bytes(data)
        # Returning answers without a route flag must select the issued test.
        known = issue(mode + "-learned", "--readback", answer)
        result = mode + "-learned/recovered.sv"
        require(
            known["alarm_words"] == [10]
            and known["recovery"]["test_sha256"] == plan["test_sha256"]
            and simulate(work, "ww_readback", result, bench) == data,
            "SPI result changed",
        )
    # Preserve the exact header and footer. Shift one sample's edge only.
    require(data.count(b"WW_READ 138 alarm 1010 1") == 1, "Missing SPI direct reading")
    (work / "late.txt").write_bytes(data.replace(b"WW_READ 138 ", b"WW_READ 139 "))
    bad = subprocess.run(
        [*cmd, "--readback", "late.txt", "-o", "bad"],
        capture_output=True,
        timeout=300,
        cwd=work,
        check=False,
    )
    require(
        bad.returncode == 2
        and b"changed reading at edge 138" in bad.stderr
        and not (work / "bad").exists(),
        "Shifted sample not rejected at its edge",
    )
    run(
        work,
        "yosys",
        "-q",
        "-p",
        "read_verilog -sv evidence/monitor.sv; rename ww_monitor ref_monitor; "
        "read_verilog -sv short-learned/recovered.sv; "
        "proc; miter -equiv -flatten ref_monitor ww_monitor spi_check; prep -top spi_check; "
        "sat -verify -seq 2 -set-def-inputs -set-at 1 in_clear 1 -prove-skip 1 -prove trigger 0",
    )
    print("SPI readback, plan recovery, shifted sample and post-reset miter passed.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="ww spi phase ") as d:
        check(Path(d) / "design")
