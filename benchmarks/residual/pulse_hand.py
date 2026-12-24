#!/usr/bin/env python3
"""Measure hand and generated AXI-Lite reporters on the same iCE40 target.

Run on trusted local HDL only. This comparison does not check Rattle proofs.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
AXI = HERE.parents[1] / "integration/axil_write"
sys.path.insert(0, str(AXI))
import check_observer as check
import check_spaced
import mapped
from check_observer import DUT, MITER, TB, require, run, sha

ATTACHED = check_spaced.ATTACHED
SEEDS = (1, 7, 29)
HAND = [
    (d, ring, f"d{d}" + ("ring" if ring else "shift"))
    for d in (1, 2, 3, 4, 10, 64, 128)
    for ring in (False, True)
    if not ring or d > 2
]


def hand(delay, ring):
    """Specialize parameters for identical standalone and integrated input."""
    require(1 <= delay <= 128 and (not ring or delay >= 3), "Invalid delay")
    return (
        (HERE / "hand.sv")
        .read_text()
        .replace("integer D = 4", f"integer D = {delay}")
        .replace("integer RING = 0", f"integer RING = {int(ring)}")
    )


def fixture(wd, attached):
    for name in (DUT, MITER):
        shutil.copyfile(AXI / name, wd / name)
    require(sha(wd / DUT) == check.SOURCE, "DUT revision changed")
    shutil.copyfile(attached, wd / "attached.sv")
    require(sha(wd / "attached.sv") == ATTACHED, "Unexpected attachment")
    (wd / TB).write_text(stimulus())


def stimulus():
    # Exercise rollover at full throughput and after re-arm. The ordinary
    # testbench's short bursts may reset before any long-delay pulse arrives.
    before = (AXI / TB).read_text()
    mark = "        // Blocked offers"
    require(before.count(mark) == 1, "Changed testbench")
    return before.replace(
        mark,
        """        reset_all; target; repeat (D+1) tick(0);
        reset_all; target;
        repeat (D+3) begin tick(4); tick(16); tick(3); end
        repeat (D+3) tick(0);
"""
        + mark,
    )


def route(wd, seed):
    run(
        wd,
        "nextpnr-ice40",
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
    )
    report = json.loads((wd / "report.json").read_text())
    use = report["utilization"]
    clocks = report["fmax"]
    require(len(clocks) == 1, "Expected a single clock")
    return {
        "seed": seed,
        "logic_cells": use["ICESTORM_LC"]["used"],
        "ram": use["ICESTORM_RAM"]["used"],
        "io": use["SB_IO"]["used"],
        "mhz": round(next(iter(clocks.values()))["achieved"], 3),
    }


def measure(wd, scope, delay=None):
    top, files = {
        "before": ("axil_reg_if_wr", DUT),
        "standalone": ("ww_monitor", "monitor.sv"),
        "attached": ("ww_attached", f"{DUT} monitor.sv attached.sv"),
    }[scope]
    run(
        wd,
        "yosys",
        "-q",
        "-p",
        f"read_verilog -sv -noautowire {files}; synth_ice40 -top {top} -json ice.json; "
        "tee -o stats.json stat -json; write_verilog -noattr mapped.v",
    )
    cells = json.loads((wd / "stats.json").read_text())["design"]["num_cells_by_type"]
    rounds = [route(wd, s) for s in SEEDS]
    result = {
        "cells": cells,
        "ff": sum(v for k, v in cells.items() if k.startswith("SB_DFF")),
        "lut4": cells.get("SB_LUT4", 0),
        "ram": sum(v for k, v in cells.items() if k.startswith("SB_RAM")),
        "routes": rounds,
    }
    require(all(r["ram"] == result["ram"] for r in rounds), "Mismatch in physical RAM count")
    if delay is not None:
        mode = ["-DRESTART"] if scope == "standalone" else []
        inputs = [*mode, DUT, "cells_sim.v", "mapped.v"]
        simulation, _ = check.simulate(wd, delay, inputs)
        require(simulation["alarms"] >= delay, "Pressure loop missed")
        result["mapped_simulation"] = simulation
    print(scope, result["ff"], result["lut4"], result["ram"], rounds, flush=True)
    return result


def measurements(wd, delay, source, generated):
    (wd / "monitor.sv").write_text(source)
    result = {"monitor_sha256": sha(wd / "monitor.sv")}
    for scope in ("standalone", "attached"):
        result[scope] = measure(wd, scope, delay)
        if generated and scope == "standalone":
            # Check the very JSON routed above. Keep the attached and hand
            # paths on mapped simulation, including the physical RAM model.
            shutil.copyfile(wd / "monitor.sv", wd / "source.sv")
            gate = json.loads((wd / "ice.json").read_bytes())["modules"]["ww_monitor"]
            result["translation"] = mapped.verify(wd, "ww_monitor", gate, timeout=360, controls=True)
    return result


def miter(d, ring):
    a = (d - int(ring)).bit_length()
    pins = "w:both w:warmed w:cursor"
    ptr = "(warmed || cursor == age)" if ring else "(cursor == age)"
    extra = f"wire [{a - 1}:0] cursor;"
    joins = ""
    data = older = preservation = "1'b1"
    if ring:
        size = 1 << a
        pins += " w:*.memory* w:*.data"
        joins = "".join(f".\\genblk1.ring.memory[{k}] (store[{k}])," for k in range(size))
        joins += ".\\genblk1.ring.data (data),"
        extra += f"""
    wire [{size - 1}:0] store;
    wire data;
    reg [{a - 1}:0] address_q;
    always @(posedge clk) address_q <= address;
    // The resolved bit written last clock reports the event two clocks
    // ago. Test one universally quantified slot and the current read slot.
    function live(input [{a - 1}:0] index);
        reg [{a - 1}:0] distance;
        begin
            distance = cursor - index;
            live = distance == 0 || distance > D-2 || age <= distance
                || store[index] == events[distance];
        end
    endfunction
    wire [{a - 1}:0] read_slot = cursor - {a}'d{d - 2};"""
        data = "(!warmed || data == events[D-1])"
        older = "live(address) && live(read_slot)"
        preservation = "live(address_q)"
    elif d > 1:
        pins += " w:*.history"
        joins = ".\\genblk1.shift.history (history),"
        extra += """
    wire [D-2:0] history, correct;
    for (genvar i=1; i<D; i=i+1)
        assign correct[i-1] = age <= i || (history[i-1] == events[i]);"""
        data = "(&correct)"
    script = f"""read_verilog -sv -noautowire monitor.sv
proc
memory_map
opt_clean
select -assert-none ww_monitor/a:init
select -assert-none ww_monitor/t:*latch* ww_monitor/t:*ff* ww_monitor/t:$dff %d %u
select -assert-none ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %d ww_monitor/r:CLK_POLARITY=1 %d
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
select -module ww_monitor
expose {pins}
select -clear
read_verilog -sv -noautowire hand_miter.sv
prep -top hand_miter -flatten
check -assert
sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove now_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove step_ok 1
"""
    prop = f"""module hand_miter(input wire clk, clear, queued, input wire [2:0] probe,
        input wire [{a - 1}:0] address, output wire now_ok, step_ok);
    localparam integer D = {d};
    wire valid, sticky, alarm, both, warmed;
    reg [D-1:0] events;
    reg [$clog2(D+1)-1:0] age;
    reg applied, expected, previous;
    {extra}
    ww_monitor dut({joins}.*);
    wire ready = age == D && !clear;
    wire hit = ready && events[D-1];
    wire resolver = age == 0 || events[0] == (previous && !probe);
    wire inv = age <= D && warmed == (age == D) && {ptr}
        && (age == 0 || previous == both) && {data} && expected == sticky;
    wire assume_now = clear || (resolver && inv && {older});
    assign now_ok = !assume_now || (valid == ready && alarm == hit);
    always @(posedge clk) begin
        applied <= assume_now;
        previous <= &probe[2:1];
        expected <= !clear && (expected || hit);
        events <= clear ? 0 : (events << 1) | queued;
        if (clear) age <= 0;
        else if (age < D) age <= age + 1'b1;
    end
    assign step_ok = !applied || (inv && {preservation});
endmodule
"""
    return script, prop


def verify(wd, source, delay, ring, *, mutation=False):
    script, prop = miter(delay, ring)
    if mutation:
        old, new = ("A'(D-2);", "A'(D-1);") if ring else ("!(|probe)", "(|probe)")
        if source.count(old) != 1:
            raise ValueError("Wrong mutation site")
        source = source.replace(old, new)
    (wd / "monitor.sv").write_text(source)
    (wd / "hand_miter.sv").write_text(prop)
    (wd / "hand.ys").write_text(script)
    sub = subprocess.run(
        ["yosys", "-Q", "-s", "hand.ys"],
        text=True,
        cwd=wd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env={**os.environ, "TMPDIR": "."},
        timeout=240,
        check=False,
    )
    success = sub.stdout.count("SAT proof finished - no model found: SUCCESS!")
    if mutation:
        ok = sub.returncode != 0 and "proof did fail" in sub.stdout
    else:
        ok = sub.returncode == 0 and success == 2 and "Resizing cell port" not in sub.stdout
    if not ok:
        raise ValueError(sub.stdout[-1200:])
    return {
        "sha256": hashlib.sha256(prop.encode()).hexdigest(),
        "outcome": "counterexample" if mutation else "proved",
    }


def verify_hand(wd, delay, ring):
    source = hand(delay, ring)
    # The only RTL premise used here is that the next sample resolves the
    # preceding candidate. We need neither the pulse spacing nor the graph.
    run(
        wd,
        "verilator",
        "--lint-only",
        "--top-module",
        "ww_monitor",
        f"-GD={delay}",
        f"-GRING={int(ring)}",
        "hand.sv",
    )
    result = {
        "monitor_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "induction": verify(wd, source, delay, ring),
        "fault": verify(wd, source, delay, ring, mutation=True),
    }
    if delay in (1, 4):
        (wd / "monitor.sv").write_text(source)
        result["pdr"] = {
            "attached": check.prove(wd, delay, [DUT, "monitor.sv", "attached.sv"]),
            "independent_clear": check.prove(wd, delay, ["-DRESTART", DUT, "monitor.sv"]),
        }
    return result


def audit(data, pulse):
    """Compare source identities with the separate native pulse study."""
    hashes = data["sha256"]
    require(
        hashes[DUT] == check.SOURCE == sha(AXI / DUT)
        and hashes[MITER] == sha(AXI / MITER)
        and hashes[TB] == hashlib.sha256(stimulus().encode()).hexdigest()
        and hashes["hand.sv"] == sha(HERE / "hand.sv")
        and hashes["mapped.py"] == sha(Path(mapped.__file__))
        and hashes["attached.sv"] == ATTACHED
        and data["protocol_sha256"] == hashlib.sha256(check_spaced.PROTOCOL.encode()).hexdigest()
        and data["protocol_pdr"] == "proved",
        "Changed controller, protocol, testbench or hand design",
    )
    for d, r, label in HAND:
        record = data["hand"][label]
        sig = hashlib.sha256(miter(d, r)[1].encode()).hexdigest()
        require(
            record["monitor_sha256"] == hashlib.sha256(hand(d, r).encode()).hexdigest()
            and record["induction"] == {"sha256": sig, "outcome": "proved"}
            and record["fault"] == {"sha256": sig, "outcome": "counterexample"},
            f"Changed induction at {label}",
        )
        if d in (1, 4):
            require(
                record["pdr"] == {"attached": "proved", "independent_clear": "proved"},
                f"Missing direct checks at {label}",
            )
    for d in (64, 128):
        for kind in ("shift", "ring", "cap1", "cap3"):
            label = f"d{d}{kind}"
            row = data["profiles"][label]
            if kind.startswith("cap"):
                native = pulse["profiles"][label]
                require(
                    native["delay"] == d
                    and native["cap"] == int(kind[-1])
                    and native["sha256"]["attached.sv"] == ATTACHED
                    and row["standalone"]["cells"] == native["mapping"]["cells"],
                    f"Different generated hardware at {label}",
                )
                expected = native["sha256"]["monitor.sv"]
                proof = row["translation"]
                require(
                    proof["source_sha256"] == expected
                    and proof["cells"] == row["standalone"]["cells"]
                    and proof["cells_sim_sha256"] == hashes["cells_sim.v"]
                    and proof["after_sampled_clear"] == "inductive"
                    and proof["detected_faults"] == ["frozen_sticky", "valid_1", "alarm_0", "alarm_x"],
                    f"Missing translation check at {label}",
                )
            else:
                expected = data["hand"][label]["monitor_sha256"]
            require(row["monitor_sha256"] == expected, f"Measured different source at {label}")
            for scope in ("standalone", "attached"):
                r = row[scope]
                sample = r["mapped_simulation"]
                require(
                    sample == data["profiles"][f"d{d}shift"][scope]["mapped_simulation"]
                    and sample["alarms"] >= d
                    and sample["cancelled"] > 0
                    and r["ram"] == int(kind == "ring"),
                    f"Incomplete {scope} comparison at {label}",
                )
    designs = [data["before"]] + [
        case[scope] for case in data["profiles"].values() for scope in ("standalone", "attached")
    ]
    require(len(designs) == 17, "Unexpected set of implementations")
    for r in designs:
        cells = r["cells"]
        require(
            r["ff"] == sum(v for k, v in cells.items() if k.startswith("SB_DFF"))
            and r["lut4"] == cells.get("SB_LUT4", 0)
            and r["ram"] == cells.get("SB_RAM40_4K", 0)
            and [v["seed"] for v in r["routes"]] == list(SEEDS)
            and all(
                v["ram"] == r["ram"] and v["logic_cells"] > 0 and v["mhz"] > 0 for v in r["routes"]
            ),
            "Missing placement or inconsistent utilization",
        )


def sweep():
    """Check both hand designs at every admissible integer delay."""
    print("AXI-Lite protocol", check_spaced.protocol(), flush=True)
    digests = {}
    with TemporaryDirectory() as tmp:
        wd = Path(tmp)
        for d in range(1, 129):
            for r in (False, True) if d > 2 else (False,):
                source = hand(d, r)
                verify(wd, source, d, r)
                script, prop = miter(d, r)
                label = f"{d}" + ("ring" if r else "shift")
                digests[label] = hashlib.sha256((source + script + prop).encode()).hexdigest()
            if d % 16 == 0:
                print(f"Checked through D={d}", flush=True)
    digest = hashlib.sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()
    print(f"{len(digests)} queue refinements proved. Input SHA-256 {digest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--sweep", action="store_true", help="Prove all hand delays without routing")
    mode.add_argument("--out", type=Path, help="Run the study and write its JSON to a new file")
    mode.add_argument("--audit", type=Path, help="Check a saved study without running EDA tools")
    parser.add_argument(
        "--root", type=Path, default=Path("build/pulse"), help="Folder of generated monitors"
    )
    parser.add_argument("--pulse", type=Path, help="pulse.py results (default <root>/results.json)")
    args = parser.parse_args()
    if args.sweep:
        sweep()
        return
    pulse = json.loads((args.pulse or args.root / "results.json").read_bytes())
    if args.audit:
        audit(json.loads(args.audit.read_bytes()), pulse)
        print("Checked hand implementations, native study identities and 51 placement records.")
        return
    require(not args.out.exists(), "Choose a new output file")
    with TemporaryDirectory() as tmp:
        wd = Path(tmp)
        fixture(wd, args.root / "d64cap1" / "attached.sv")
        models = Path(run(wd, "yosys-config", "--datdir").strip()) / "ice40/cells_sim.v"
        shutil.copyfile(models, wd / "cells_sim.v")
        shutil.copyfile(HERE / "hand.sv", wd / "hand.sv")
        result = {
            "target": {"device": "iCE40-HX8K-CT256", "mhz": 48, "pin_constraints": False},
            "tools": {
                k: run(wd, k, flag).splitlines()[0]
                for k, flag in (
                    ("yosys", "-V"),
                    ("nextpnr-ice40", "--version"),
                    ("iverilog", "-V"),
                    ("verilator", "--version"),
                )
            },
            "sha256": {
                f: sha(wd / f) for f in (DUT, MITER, TB, "hand.sv", "cells_sim.v", "attached.sv")
            },
            "protocol_sha256": hashlib.sha256(check_spaced.PROTOCOL.encode()).hexdigest(),
            "protocol_pdr": check_spaced.protocol(),
            "hand": {},
            "profiles": {},
        }
        result["sha256"]["mapped.py"] = sha(Path(mapped.__file__))
        for d, ring, key in HAND:
            print("Prove", key, flush=True)
            result["hand"][key] = verify_hand(wd, d, ring)
        result["before"] = measure(wd, "before")
        rows = result["profiles"]
        for d in (64, 128):
            for name in ("shift", "ring", "cap1", "cap3"):
                key = f"d{d}{name}"
                print("Measure", key, flush=True)
                if name.startswith("cap"):
                    bundle = args.root / key
                    require(sha(bundle / "attached.sv") == ATTACHED, "Attachment changed")
                    data = (bundle / "monitor.sv").read_text()
                else:
                    data = hand(d, name == "ring")
                rows[key] = measurements(wd, d, data, name.startswith("cap"))
        audit(result, pulse)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x") as f:
            print(json.dumps(result, sort_keys=True, indent=2), file=f)


if __name__ == "__main__":
    main()
