#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Price mailbox debug probes by reporting delay and replay the monitors in Icarus Verilog.

A single-slot mailbox drops a write when it is full and nobody reads. To flag
that event, a debug monitor can either tap internal signals right away or wait
a cycle and infer the drop from ports the design already exposes.

This script runs WireWitness across reporting delays 0 through 3 on the bundled
mailbox RTL, builds the delay-0 and delay-1 monitors, simulates both under the
same 24-cycle stimulus in Icarus Verilog, and verifies every valid alarm
against the mailbox's own dropped-write signal.

Requires yosys and iverilog/vvp on PATH. Builds pass --explore so the native
Rattle checker is not required; output plans are marked unchecked.

Run from the repository root:

    python3 examples/mailbox_probe_delay_replay.py
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "src" / "wirewitness" / "examples"
PROJECT = EXAMPLES / "mailbox.json"
DELAYS = (0, 1)

# (put, take) per cycle; cycle 0 holds reset.
STIMULUS = [
    (0, 0), (1, 0), (1, 0), (0, 0), (0, 1), (1, 0), (1, 1), (1, 0),
    (1, 0), (0, 1), (0, 0), (1, 0), (1, 0), (1, 0), (0, 1), (1, 0),
    (0, 0), (1, 0), (1, 1), (1, 0), (0, 0), (0, 1), (1, 0), (1, 0),
]

TESTBENCH = """`timescale 1ns/1ps
module tb;
  reg clk = 0, rst = 1, put = 0, take = 0;
  reg [7:0] payload = 0;
  wire full, lost, valid, alarm;
  wire [7:0] data;
  mailbox dut(.clk(clk), .rst(rst), .put(put), .take(take), .payload(payload),
              .data(data), .full(full));
  assign lost = put && !(!full || take);
  ww_attached mon(.clk(clk), .rst(rst), .put(put), .take(take), .payload(payload),
                  .ww_valid(valid), .ww_alarm(alarm));
  reg [1:0] stim [0:%(last)d];
  integer i;
  initial begin
%(init)s
    for (i = 0; i <= %(last)d; i = i + 1) begin
      rst = (i == 0);
      {put, take} = stim[i];
      payload = i;
      #4;
      $display("SAMPLE %%0d %%b %%b %%b %%b %%b", i, put, take, lost, valid, alarm);
      #1 clk = 1; #5 clk = 0;
    end
    $finish;
  end
endmodule
"""


def run(cmd):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout + proc.stderr)
        raise SystemExit("command failed: " + " ".join(map(str, cmd)))
    return proc.stdout


def ww(*args):
    return run([sys.executable, str(ROOT / "ww"), *map(str, args)])


def probe_bits(attached):
    match = re.search(r"\.probe\(\s*\{([^}]*)\}", attached.read_text())
    if not match:
        raise SystemExit(f"no probe list in {attached.name}")
    return [bit.strip() for bit in match.group(1).split(",")]


def simulate(bundle, work, delay):
    bench = work / f"tb_delay{delay}.sv"
    init = "\n".join(
        f"    stim[{i}] = 2'b{put}{take};" for i, (put, take) in enumerate(STIMULUS)
    )
    bench.write_text(TESTBENCH % {"last": len(STIMULUS) - 1, "init": init})
    image = work / f"tb_delay{delay}.vvp"
    run([
        "iverilog", "-g2012", "-o", str(image), "-s", "tb", str(bench),
        str(EXAMPLES / "mailbox.sv"), str(bundle / "attached.sv"),
        str(bundle / "monitor.sv"),
    ])
    rows = []
    for line in run(["vvp", "-n", str(image)]).splitlines():
        if line.startswith("SAMPLE "):
            _, cycle, put, take, lost, valid, alarm = line.split()
            rows.append({
                "cycle": int(cycle), "put": int(put), "take": int(take),
                "lost": int(lost), "valid": int(valid), "alarm": int(alarm),
            })
    if len(rows) != len(STIMULUS):
        raise SystemExit(f"delay {delay}: expected {len(STIMULUS)} samples, got {len(rows)}")
    return rows


def cycles(values):
    return ", ".join(map(str, values)) or "none"


def main():
    for tool in ("yosys", "iverilog", "vvp"):
        if shutil.which(tool) is None:
            raise SystemExit(f"{tool} is not on PATH")
    if not PROJECT.exists():
        raise SystemExit("missing src/wirewitness/examples/mailbox.json")

    sweep = json.loads(ww("sweep", PROJECT, "--through", 3, "--explore", "--json"))
    print("mailbox dropped-write trigger, probe price by reporting delay (unchecked plan)")
    print("delay  cost  extra probes")
    for row in sweep:
        probes = ", ".join(row["probes"]) if row["probes"] else "none"
        cost = "-" if row["cost"] is None else row["cost"]
        print(f"{row['delay']:>5}  {str(cost):>4}  {probes}")

    with tempfile.TemporaryDirectory(prefix="ww-mailbox-") as tmp:
        work = Path(tmp)
        results = {}
        for delay in DELAYS:
            bundle = work / f"delay{delay}"
            ww("build", PROJECT, "--explore", "--delay", delay, "-o", bundle)
            results[delay] = (probe_bits(bundle / "attached.sv"), simulate(bundle, work, delay))

    lost = [r["cycle"] for r in results[0][1] if r["lost"]]
    print()
    print(f"stimulus: {len(STIMULUS)} cycles, reset on cycle 0, dropped writes on cycles "
          + cycles(lost))

    ok = True
    for delay in DELAYS:
        bits, rows = results[delay]
        checked = [r for r in rows if r["valid"]]
        mismatches = []
        for r in checked:
            source = r["cycle"] - delay
            expected = rows[source]["lost"] if source >= 0 else 0
            if r["alarm"] != expected:
                mismatches.append(r["cycle"])
        alarms = [r["cycle"] for r in rows if r["alarm"]]
        first_valid = checked[0]["cycle"] if checked else None
        print()
        print(f"delay {delay}: monitor probes {', '.join(bits)}")
        print(f"  valid from cycle {first_valid}, alarms on cycles {cycles(alarms)}")
        if mismatches:
            ok = False
            print("  alarm disagrees with the dropped-write signal on cycles " + cycles(mismatches))
        else:
            target = "dropped write" if delay == 0 else f"dropped write {delay} cycle earlier"
            print(f"  every valid alarm matches the {target} ({len(checked)} samples checked)")

    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
