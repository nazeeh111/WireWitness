"""Reproduce delayed sampling with known losses on the 128-cycle OpenTitan filter."""

from __future__ import annotations

import argparse
import json
import re
import resource
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILTERS = HERE.parents[1] / "filters"
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness.common import digest, execute, tool
from wirewitness.proof import executable
from wirewitness.spec import require
from wirewitness.validation import ice40

CURVES = (
    [(0, 4), (96, 1), (127, 0)],
    [(96, 5), (127, 1)],
    [(127, 5)],
    [],
)
# Each tuple fixes a distinct installation. Lane ages are LSB first.
INSTALLS = (("e1/b96", [127, 31]), ("e1/b127", [0, 31]), ("e2/b127", [0, 127, 31]))
AGES = {
    "filter_i": 0,
    "stored_vector_q[30]": 31,
    "stored_vector_q[126]": 127,
    "stored_vector_q[127]": 128,
}
BASELINE = """
module baseline(input wire clk_i, rst_ni, enable_i, filter_i, output wire filter_o);
    prim_filter #(.AsyncOn(0),.Cycles(128)) original (.*);
endmodule
"""


def prepare(wd):
    wd.mkdir(parents=True)
    upstream = json.loads((FILTERS / "protocol.json").read_bytes())["source"]
    files = {}
    for path in ("hw/ip/prim/rtl/prim_filter.sv", "LICENSE", "NOTICE"):
        name = Path(path).name
        data = (FILTERS / name).read_bytes()
        files[name] = digest(data)
        require(files[name] == upstream["files"][path], f"Unexpected upstream bytes in {name}")
        (wd / name).write_bytes(data)
    for name in ("project.json", "bench.sv", "invariant.sv"):
        shutil.copyfile(HERE / name, wd / name)
        files[name] = digest((wd / name).read_bytes())
    return files


def allocate(wd, e):
    name = f"e{e}"
    cli = [sys.executable, "-B", ROOT / "ww", "allocate", "project.json", "--timeout", "600", "--json"]
    build = ["--pipeline", "--delay", "127", "--history", "7", "--erasures", str(e), "-o", name]
    if CURVES[e]:
        build += ["--route"]
    report = json.loads(execute([*cli, *build], cwd=wd, timeout=2400))
    replay = ["--replay", name, "--no-eda", "--data-states", str((1 << 127) - 1)]
    again = json.loads(execute([*cli, *replay], cwd=wd, timeout=1200))
    require(
        again == {**report, "mapping": None, "eda": {}, "decision": again["decision"]}
        and again["decision"]["status"] == ("optimal", "optimal", "infeasible", "hidden")[e]
        and again["decision"].get("required_price") == (1, 5, None, None)[e],
        f"Wrong replay one code below 2^127 for {name}",
    )
    points = report["points"]
    require(
        report["proof"] == "rattle"
        and report["complete"]
        and report["control"]["ages"] == AGES
        and [(q["bits"], q["cost"]) for q in points] == CURVES[e]
        and report["minimum_states_lower"] == (1 << points[0]["bits"] if points else None),
        f"Wrong price curve for {name}",
    )
    if e == 3:
        require(report["cuts"][0]["erased"] == [0, 31, 127], "Unexpected hidden copies")
    for q in points:
        ages = [AGES[pin["net"]] for pin in q["pins"]]
        if e:
            require(ages == dict(INSTALLS)[f"{name}/{q['name']}"], "Unexpected bit order")
        info = report["mapping"][q["name"]]
        require(
            info["ff"] == q["bits"] + 9
            and info["ram"] == 0
            and q["states"] == (1 << q["bits"])
            and report["eda"][q["name"]]["yosys_step_checks"] == 2,
            "Unexpected storage or step check count",
        )
    print(name, report["status"], CURVES[e], flush=True)
    return {
        "proof": report["proof"],
        "kernel_sha256": json.loads((wd / name / "proof.json").read_bytes())["kernel_sha256"],
        "questions": report["questions"],
        "status": report["status"],
        "binding": report["binding"],
        "minimum_states": report["minimum_states_lower"],
        "points": points,
        "cuts": report["cuts"],
        "replay": again["decision"],
        "validation": report["eda"],
        "sha256": {
            f.name: digest(f.read_bytes())
            for f in (wd / name).iterdir()
            if f.suffix == ".sv" or f.name in ("allocation.json", "closed.ww")
        },
    }, report["mapping"]


def simulate(wd, prefix, plan, top):
    image = f"{top}-{plan}.vvp"
    execute(
        [
            tool("iverilog"),
            "-g2012",
            f"-DPLAN={plan}",
            "-s",
            top,
            "-o",
            image,
            "bench.sv",
            "prim_filter.sv",
            f"{prefix}-monitor.sv",
            f"{prefix}-instrumented.sv",
        ],
        cwd=wd,
        timeout=180,
    )
    out = execute([tool("vvp"), "-n", image], cwd=wd, timeout=1200)
    if top == "pulse":
        rows = [s for s in out.splitlines() if s.startswith("PULSE ")]
        require(len(rows) == 3, "Missing pulse control")
        return rows
    (line,) = (s for s in out.splitlines() if s.startswith("PASS "))
    return {k: int(n) for k, n in re.findall(r"(\w+)=(\d+)", line)}


def prove(wd, prefix, plan, width, *, corrupt=False):
    """Read the exported monitor and wrapper verbatim. Expose internal nets after flattening."""
    tag = "negative" if corrupt else f"invariant-{plan}"
    installed = f"{prefix}-instrumented.sv"
    goal = "sat -verify -tempinduct -seq 1 -maxsteps 1 -prove ok 1"
    if corrupt:
        code = (wd / installed).read_text()
        require(code.count(".present(ww_present)") == 1, "Missing mask connection")
        installed = "inverted.sv"
        (wd / installed).write_text(code.replace(".present(ww_present)", ".present(~ww_present)"))
        goal = "sat -falsify -seq 3 -prove ok 1 -set-at 2 x 1 -set-at 2 present 1 -set clear 0"
    script = f"""read_verilog -sv -defer -noautowire -DW={width} -DSUBJECT prim_filter.sv {prefix}-monitor.sv {installed} invariant.sv
hierarchy -check -top subject
proc
flatten
expose subject/w:*stored_vector_q subject/w:*stored_value_q subject/w:*history subject/w:*phase
read_verilog -sv -noautowire -DW={width} -DPLAN={plan} invariant.sv
hierarchy -check -top invariant
proc
flatten
async2sync
opt_clean
check -assert
{goal}
"""
    (wd / f"{tag}.ys").write_text(script)
    log = execute([tool("yosys"), "-s", f"{tag}.ys"], cwd=wd, timeout=600, log=wd / f"{tag}.log")
    if corrupt:
        require("SAT proof finished - model found: FAIL!" in log, "Inverted presence went unnoticed")
    else:
        require(
            "Base case for induction length 1 proven." in log
            and "Induction step proven: SUCCESS!" in log,
            "Installation invariant was not established",
        )
    return {
        "result": "counterexample" if corrupt else "inductive",
        "script_sha256": digest(script.encode()),
    }


def experiment(wd):
    started = time.monotonic()
    files = prepare(wd)
    curves, standalone, installs = {}, {}, {}
    for e in range(4):
        curves[f"e{e}"], standalone[f"e{e}"] = allocate(wd, e)
    for i, (prefix, ages) in enumerate(INSTALLS):
        installs[prefix] = {
            "ages": ages,
            "simulation": simulate(wd, prefix, i, "exercise"),
            "yosys": prove(wd, prefix, i, len(ages)),
        }
        print(prefix, installs[prefix], flush=True)
    require(len({r["simulation"]["hits"] for r in installs.values()}) == 1, "Different stimuli")
    pulse = simulate(wd, "e1/b96", 0, "pulse")
    negative = prove(wd, "e2/b127", 2, 3, corrupt=True)
    installed = {
        "baseline": ice40(
            (wd / "prim_filter.sv").read_text() + BASELINE, top="baseline", route=True, timeout=600
        ),
    }
    for prefix, _ in INSTALLS:
        design = "".join((wd / f"{prefix}-{k}.sv").read_text() for k in ("monitor", "instrumented"))
        installed[prefix] = ice40(design, top="ww_instrumented", route=True, timeout=600)
        print(prefix, installed[prefix]["route"], flush=True)
    return {
        "input_sha256": files,
        "curves": curves,
        "installations": installs,
        "missed_reset": pulse,
        "inverted_presence": negative,
        "mapping": {"standalone": standalone, "installed": installed},
        "resources": {
            "wall_seconds": round(time.monotonic() - started, 3),
            "max_child_rss_bytes": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
            * (1 if sys.platform == "darwin" else 1024),
        },
    }


def compare(receipt, result, checker):
    """Allow separate checker builds, but bind both and compare the actual questions."""
    recorded = json.loads((ROOT / "docs/evidence/rattle.json").read_bytes())["steps"][-1]["sha256"]
    require(receipt["tools"]["checker_sha256"] == recorded, "Unexpected published checker")
    saved = receipt["data"]

    def logical(row, expected):
        comparable = {k: v for k, v in row.items() if k not in ("mapping", "resources", "curves")}
        curves = {}
        for name, curve in row["curves"].items():
            require(curve["kernel_sha256"] == expected, f"Unexpected checker in {name}")
            curves[name] = {k: v for k, v in curve.items() if k != "kernel_sha256"}
        return {**comparable, "curves": curves}

    require(
        logical(result, checker) == logical(saved, recorded), "Logical results or hardware changed"
    )
    print("Published checker", recorded, "local checker", checker)
    print("All logical results and hardware hashes matched")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new evidence directory")
    parser.add_argument("--compare", action="store_true", help="compare logical and RTL results")
    args = parser.parse_args()
    folder = args.out.resolve()
    binary = executable()
    require(binary is not None, "Install the Rattle checker first")
    checker = digest(binary.read_bytes())
    result = experiment(folder)
    require(digest(binary.read_bytes()) == checker, "Checker changed during the experiment")
    (folder / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    if args.compare:
        compare(json.loads((HERE / "results.json").read_bytes()), result, checker)
