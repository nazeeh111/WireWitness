"""Optional independent EDA checks. Run only freshly generated jobs and trusted sources."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import execute, tool
from .spec import require


def simulate(job, top, files, expect, timeout):
    execute([tool("iverilog"), "-g2012", "-s", top, "-o", "sim.out", *files], cwd=job, timeout=timeout)
    output = execute([tool("vvp"), "sim.out"], cwd=job, timeout=timeout)
    require(expect in output.splitlines(), f"{top} stopped without a passing replay")


def check_eda(files, sources, timeout=120):
    """Re-run, never merely parse the producer's logs or execute bundle scripts."""
    result = {}
    with TemporaryDirectory(prefix="ww-audit-") as directory:
        job = Path(directory)
        for k, v in files.items():
            (job / k).write_text(v)
        if "source_tb.sv" in files:
            paths = []
            for i, text in enumerate(sources.values()):
                paths.append(f"src{i}.sv")
                (job / paths[-1]).write_text(text)
            extra = ["monitor.sv", "instrumented.sv"] if "monitor.sv" in files else []
            simulate(
                job,
                "ww_source_replay",
                ["source_tb.sv", *paths, *extra],
                "WIREWITNESS SOURCE PASS",
                timeout,
            )
            if extra:
                result["integration_replay"] = True
            result["source_replay"] = True
        if "monitor.sv" in files or "guard.sv" in files:
            rtl = "guard.sv" if "guard.sv" in files else "monitor.sv"
            simulate(job, "ww_replay", [rtl, "replay_tb.sv"], "WIREWITNESS MONITOR PASS", timeout)
            result["guard_replay" if rtl == "guard.sv" else "monitor_replay"] = True
            execute(
                [
                    tool("iverilog"),
                    "-g2012",
                    "-s",
                    "ww_instrumented",
                    "-o",
                    "integrated.out",
                    rtl,
                    "instrumented.sv",
                ],
                cwd=job,
                timeout=timeout,
            )
            result["integration_elaborated"] = True
            log = execute([tool("yosys"), "-Q", "-s", "check.ys"], cwd=job, timeout=timeout)
            expected = files["check.ys"].count("sat -verify")
            require(
                expected > 0
                and log.count("SAT proof finished - no model found: SUCCESS!") == expected,
                "Yosys did not report every expected SAT proof",
            )
            result["yosys_sat_checks"] = expected
    return result


def ice40(text: str, *, top="ww_monitor", route=False, seed=1, timeout=180):
    """Map standalone RTL. Optional unconstrained-pin P&R estimates, never measurements on silicon."""
    with TemporaryDirectory(prefix="ww-ice-") as directory:
        wd = Path(directory)
        (wd / "top.sv").write_text(text)
        script = (
            f"read_verilog -sv top.sv; synth_ice40 -top {top} -json ice.json; "
            "tee -o stats.json stat -json"
        )
        execute([tool("yosys"), "-Q", "-p", script], cwd=wd, timeout=timeout)
        stats = json.loads((wd / "stats.json").read_text())["design"]["num_cells_by_type"]
        result = {
            "lut4": stats.get("SB_LUT4", 0),
            "ff": sum(v for k, v in stats.items() if k.startswith("SB_DFF")),
            "carry": stats.get("SB_CARRY", 0),
            "ram": sum(v for k, v in stats.items() if k.startswith("SB_RAM")),
            "cells": stats,
        }
        if route:
            execute(
                [
                    tool("nextpnr-ice40"),
                    "--hx8k",
                    "--package",
                    "ct256",
                    "--json",
                    "ice.json",
                    "--asc",
                    "layout.asc",
                    "--freq",
                    "48",
                    "--seed",
                    str(seed),
                    "--report",
                    "report.json",
                    "--pcf-allow-unconstrained",
                    "--timing-allow-fail",
                ],
                cwd=wd,
                timeout=timeout,
            )
            report = json.loads((wd / "report.json").read_text())
            result["route"] = {
                "part": "iCE40-HX8K-CT256",
                "target_mhz": 48,
                "seed": seed,
                "pin_constraints": False,
                "logic_cells": report["utilization"]["ICESTORM_LC"]["used"],
                "clock_mhz": {k: round(v["achieved"], 3) for k, v in report.get("fmax", {}).items()},
                "unconstrained_io": True,
            }
    return result
