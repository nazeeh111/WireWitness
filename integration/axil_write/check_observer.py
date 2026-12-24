"""Check the actual AXI-Lite write observer against the unmodified controller.

No compiler imports, projected state tables, generated reference RTL or
decoded monitor equations enter this test. Inputs are trusted source files.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
DUT = "axil_reg_if_wr.v"
SOURCE = "ec2f3d3d97b694dd4ff046d791fc7a0f95856c41049a107eac1aa3b3daab7412"
MITER, TB = "observer_miter.sv", "observer_tb.sv"
AW, W, BR = "s_axil_awvalid", "s_axil_wvalid", "s_axil_bready"
AR, WR, BV, EN = "s_axil_awready", "s_axil_wready", "s_axil_bvalid", "reg_wr_en"
DRIVES = [AW, W, BR, "reg_wr_wait", "reg_wr_ack"]
READS = [AR, WR, BV, EN, "queued", "ww_valid", "ww_alarm", "ww_sticky"]
PAYLOAD = {"s_axil_awaddr": 32, "s_axil_awprot": 3, "s_axil_wdata": 32, "s_axil_wstrb": 4}
SCORES = [
    "edges",
    "queued",
    "alarms",
    "cancelled",
    "both_accepted",
    "both_blocked",
    "idle",
    "resets",
    "clears",
]


def require(test, message):
    if not test:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def run(wd, *args, fault=False):
    job = subprocess.run(
        args,
        cwd=wd,
        check=False,
        timeout=180,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env={**os.environ, "TMPDIR": "."},
    )
    if fault:
        ok = job.returncode != 0 and "edge mismatch at" in job.stdout
    else:
        ok = job.returncode == 0
    require(ok, f"Unexpected result for {args[0]}\n{job.stdout[-1000:]}")
    return job.stdout


def capture(output):
    """Six legal prefixes followed by the same menu readings on four clocks."""
    traces = [[] for _ in range(6)]
    payload = None
    post = [""] * 6
    for line in output.splitlines():
        if line.startswith("PAYLOAD "):
            values = line.split()[1:]
            payload = {
                k: format(int(h, 16), f"0{n}b")
                for (k, n), h in zip(PAYLOAD.items(), values, strict=True)
            }
        elif line.startswith("TRACE "):
            _, i, t, drive, bus, code, reads = line.split()
            require(int(t) == len(traces[int(i)]) and set(reads) <= set("01"), "Bad sample")
            sample = {k: str(int(drive) >> j & 1) for j, k in enumerate(DRIVES)}
            sample.update(zip(READS, reads, strict=True))
            require(bus == sample[WR] + sample[AR] + sample[EN], "Changed monitor wiring")
            traces[int(i)].append((sample, int(code)))
        elif line.startswith("POST "):
            _, i, t, sticky = line.split()
            require(int(t) == len(post[int(i)]), "Missing post-edge sample")
            post[int(i)] += sticky
    require(payload is not None and sum(map(len, payload.values())) == 71, "Missing payload")
    cases, suffixes = [], set()
    for rows, after, answer in zip(
        traces, post, ("0000", "1000", "0100", "0010", "0001", "1001"), strict=True
    ):
        require(len(rows) == len(after) == 10, "Missing trace data")
        waves = {k: "".join(row[k] for row, _ in rows) for k in DRIVES + READS}
        codes = [q for _, q in rows]
        require(waves["queued"] == "00" + answer + "0000", "Wrong raw event")
        require(waves["ww_valid"] == "0000111111", "Wrong startup")
        require(waves["ww_alarm"] == "000000" + answer, "Wrong reply")
        require(waves["ww_sticky"] == "0" + after[:-1] and after[:6] == "000000", "Sticky drift")
        suffixes.add(tuple(waves[k][6:] for k in [AW, W, BR, AR, WR, BV, EN]))
        cases.append({"signals": waves, "code": codes, "response": answer, "sticky_after": after})
    require(len(suffixes) == 1, "Different continuations")
    require(len({a["code"][6] for a in cases}) == 6, "State collision at the cut")
    return {
        "format": "wirewitness.axi-six/1",
        "cut": 6,
        "delay": 4,
        "samples": 10,
        "probe_lsb_first": [EN, AR, WR],
        "clock": "clk",
        "sampling": "Each trace begins after a rising edge with rst=1. Read left to right before rising edges with rst=0. Only sticky_after is read immediately after each edge.",
        "fixed_payload_msb_first": payload,
        "traces": cases,
    }


def simulate(wd, delay, names, fault=False):
    run(
        wd,
        "iverilog",
        "-g2012",
        "-s",
        "observer_tb",
        f"-Pobserver_tb.D={delay}",
        "-o",
        "test.vvp",
        *names,
        MITER,
        TB,
    )
    output = run(wd, "vvp", "test.vvp", fault=fault)
    if fault:
        return int(re.search(r"edge mismatch at (\d+)", output).group(1)), None
    counts = next(row.split()[1:] for row in output.splitlines() if row.startswith("PASS "))
    return dict(zip(SCORES, map(int, counts), strict=True)), capture(
        output
    ) if "-DRECORD" in names else None


def clocks(wd):
    # AIGER uses one implicit edge. Reject any device that needs a
    # different clock or a different edge, even in a negative example.
    top = json.loads((wd / "clocks.json").read_bytes())["modules"]["observer_miter"]
    clk = top["ports"]["clk"]["bits"]
    state = 0
    for cell in top["cells"].values():
        if "ff" in cell["type"].lower() or "latch" in cell["type"].lower():
            require(
                cell["type"] == "$dff"
                and cell["connections"]["CLK"] == clk
                and int(cell["parameters"]["CLK_POLARITY"], 2) == 1,
                "Unsupported clock",
            )
            state += len(cell["connections"]["Q"])
    require(state > 0, "Missing observer miter state")


def prove(wd, delay, names, *, fault=False, library=False, clock_only=False):
    # RESTART removes the source initial values before processing arbitrary
    # DUT states. The comparison begins at a sampled reset. The other proofs
    # compare against the initialized original, including pre-reset outputs.
    model = (
        "read_verilog -sv -defer -DNO_ICE40_DEFAULT_ASSIGNMENTS +/ice40/cells_sim.v" if library else ""
    )
    release = (
        "select -assert-any axil_reg_if_wr/a:init\n"
        "setattr -unset init axil_reg_if_wr/w:*\n"
        "select -assert-none axil_reg_if_wr/a:init\n"
        "select -assert-any observer_miter/a:init"
        if "-DRESTART" in names
        else ""
    )
    script = f"""{model}
read_verilog -sv -noautowire {" ".join(names)} {MITER}
hierarchy -check -top observer_miter -chparam D {delay}
proc
{release}
flatten; memory_map; opt_clean; check -assert
write_json clocks.json
formalff -clk2ff -ff2anyinit
opt; techmap; opt; dffunmap; aigmap; setundef -anyseq; opt_clean
formalff -anyinit2ff -fine
check -assert
write_aiger -zinit -map miter.map miter.aig
"""
    if clock_only:
        script = script.split("formalff", 1)[0]
    (wd / "pdr.ys").write_text(script)
    run(wd, "yosys", "-q", "-s", "pdr.ys")
    clocks(wd)
    if clock_only:
        return
    symbols = (wd / "miter.map").read_text().splitlines()
    inputs = {**PAYLOAD, **dict.fromkeys(["clk", "rst", "rearm", *DRIVES], 1)}
    expected = {(k, j) for k, n in inputs.items() for j in range(n)}
    actual = {(r.split()[3], int(r.split()[2])) for r in symbols if r.startswith("input ")}
    require(
        actual == expected
        and [r.split()[3] for r in symbols if r.startswith("output ")] == ["mismatch"],
        "Wrong AIG interface",
    )
    header = (wd / "miter.aig").read_bytes().split(b"\n", 1)[0].decode().split()
    require(len(header) == 6 and header[0] == "aig" and header[4] == "1", "Unexpected AIG constraints")
    log = run(wd, "yosys-abc", "-s", "-c", "read_aiger miter.aig; pdr")
    if fault:
        failure = re.search(r"asserted in frame (\d+)", log)
        require(failure and "Property proved." not in log, f"Missing counterexample\n{log}")
        return int(failure[1])
    require("Property proved." in log and "Verification of invariant" in log, log)
    return "proved"


def map_device(wd, names, top):
    # Read back and prove exactly this generated top. Every primitive must
    # have a model in the pinned iCE40 library for the PDR stage.
    run(
        wd,
        "yosys",
        "-q",
        "-p",
        f"read_verilog -sv -noautowire {' '.join(names)}; synth_ice40 -top {top} -json netlist.json; "
        "write_verilog -noattr mapped.v",
    )
    gate = json.loads((wd / "netlist.json").read_bytes())["modules"][top]
    cells = Counter(c["type"] for c in gate["cells"].values() if c["type"] != "$scopeinfo")
    require(
        all(k.startswith(("SB_DFF", "SB_LUT4", "SB_CARRY")) for k in cells), "Unsupported primitive"
    )
    return dict(cells)


def family(wd):
    """Construct all spaced words for D=1 through 20 on original RTL."""
    name = "family_tb.sv"
    shutil.copyfile(HERE / name, wd / name)
    run(wd, "iverilog", "-g2012", "-s", "family_tb", "-o", "family.vvp", DUT, name)
    log = run(wd, "vvp", "family.vvp")
    count = [1, 2, 3]
    for d in range(3, 21):
        count.append(count[d - 1] + count[d - 3])
    expected = [f"ROW {d} {count[d]}" for d in range(1, 21)]
    edges = sum(count[d] * (2 * d + 4) for d in range(1, 21))
    rows = [r for r in log.splitlines() if r.startswith(("ROW ", "EDGES "))]
    require(rows == expected + [f"EDGES {edges}"], "Incorrect delayed word family")
    return {
        "source": sha(wd / name),
        "states_d1_to_d20": count[1:],
        "histories": sum(count[1:]),
        "edges": edges,
    }


def evaluate(wd, source, bundle, delay, out):
    names = [DUT, "monitor.sv", "attached.sv"]
    files = names + ["instrumented.sv"]
    for name in files:
        shutil.copyfile(source if name == DUT else bundle / name, wd / name)
    for name in (MITER, TB):
        shutil.copyfile(HERE / name, wd / name)
    require(sha(wd / DUT) == SOURCE, "DUT revision changed")
    result = {
        "delay": delay,
        "sha256": {n: sha(wd / n) for n in [*files, MITER, TB]},
        "simulation": {},
        "pdr": {},
        "controls": {},
    }
    modes = {
        "attached": names,
        "flattened": ["-DFLAT", DUT, "monitor.sv", "instrumented.sv"],
        "independent_clear": ["-DRESTART", DUT, "monitor.sv"],
    }
    for label, inputs in modes.items():
        print(f"D{delay} {label}", flush=True)
        record = ["-DRECORD"] if delay == 4 and label == "attached" else []
        sim, recording = simulate(wd, delay, record + inputs)
        result["simulation"][label] = sim
        if recording:
            recording["sha256"] = {n: sha(wd / n) for n in names}
            save(out / "six.json", recording)
        result["pdr"][label] = prove(wd, delay, inputs)
    require(
        result["simulation"]["flattened"] == result["simulation"]["attached"],
        "Different wrapper behavior",
    )
    print(f"D{delay} iCE40", flush=True)
    result["bare"] = map_device(wd, [DUT], "axil_reg_if_wr")
    result["mapped"] = map_device(wd, names, "ww_attached")
    result["pdr"]["mapped"] = prove(wd, delay, [DUT, "mapped.v"], library=True)
    # Mutate one wire, issuing control, storage update or clock at a time.
    faults = {
        "write_data": ("attached.sv", ".s_axil_wdata(s_axil_wdata)", ".s_axil_wdata(~s_axil_wdata)"),
        "probe": ("attached.sv", "s_axil_awready, reg_wr_en}", "s_axil_awready, s_axil_awready}"),
        "sticky": ("monitor.sv", "if (alarm) sticky <= 1'b1", "if (alarm) sticky <= 1'b0"),
        "clock": ("monitor.sv", "always @(posedge clk) code", "always @(negedge clk) code"),
    }
    if delay == 4:
        faults["code"] = ("monitor.sv", "3'd5: update = choice_13;", "3'd5: update = choice_3;")
    for name, (path, old, new) in faults.items():
        original = (wd / path).read_text()
        require(original.count(old) == 1, f"Fault site changed {name}")
        (wd / path).write_text(original.replace(old, new))
        try:
            if name == "clock":
                try:
                    prove(wd, delay, names, clock_only=True)
                except ValueError as exc:
                    require(str(exc) == "Unsupported clock", str(exc))
                    result["controls"][name] = "rejected before PDR"
                else:
                    raise AssertionError("Clock polarity fault escaped")
            else:
                step, _ = simulate(wd, delay, names, fault=True)
                frame = prove(wd, delay, names, fault=True)
                result["controls"][name] = {"simulation": step, "pdr_frame": frame}
        finally:
            (wd / path).write_text(original)
    if delay == 4:
        print("D1 to D20 legal histories", flush=True)
        result["family"] = family(wd)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("--delay", required=True, type=int, choices=(1, 4))
    parser.add_argument("--dut", type=Path, default=HERE / DUT)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    with TemporaryDirectory(dir=args.out, ignore_cleanup_errors=True) as root:
        result = evaluate(Path(root), args.dut, args.bundle, args.delay, args.out)
    require(not any(p.is_file() for p in Path(root).rglob("*")), "Temporary files remain")
    save(args.out / "results.json", result)
    print("All observer proofs, simulations and negative controls passed.")


if __name__ == "__main__":
    main()
