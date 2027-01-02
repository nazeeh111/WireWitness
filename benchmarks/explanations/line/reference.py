"""Independent Icarus oracle for the eight-edge Project F trace.

Run from the repository root. Inputs enumerate two bits per edge in temporal
order (req, oe), most significant pair first. Each path starts with reset.
We read only the five recorded pins. The simulator supplies x for scoring only.
"""

import json
import re
import subprocess
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from fixture import PINS, PROJECT, SETTINGS, stage

if not __debug__:
    raise SystemExit("Run the baseline without Python optimization flags")

WIRES = ("req", "oe", "drawing", "busy", "done")
CELLS = [f"{name}@{t}" for t in range(8) for name in WIRES]
SWEEP = """\x60timescale 1ns/1ps
module sweep;
    reg clk=0, rst, req, oe;
    wire signed [3:0] x;
    wire drawing, busy, done;
    line_source dut(.*);
    wire [4:0] pins = {req,oe,drawing,busy,done};
    wire event_bit = busy && !oe && (x == 4'd3);
    integer drive,t;
    reg [39:0] observed;
    reg [7:0] events;
    initial begin
        for (drive=0; drive<65536; drive=drive+1) begin
            rst=1; req=0; oe=0;
            #5 clk=1; #5 clk=0;
            rst=0;
            for (t=0; t<8; t=t+1) begin
                {req,oe}=drive[15-2*t -: 2];
                #5;
                if ((^{pins,event_bit}) === 1'bx) $fatal(1,"undefined sample");
                observed[39-5*t -: 5]=pins;
                events[7-t]=event_bit;
                clk=1; #5 clk=0;
            end
            $display("%04x %010x %02x",drive[15:0],observed,events);
        end
        $finish;
    end
endmodule
"""


def recorded(data):
    """Independent reader for this fixture's seven one-bit declarations."""
    head, body = data.decode("ascii").split("$enddefinitions $end")
    assert set(re.findall(r"\$scope module (\w+) \$end", head)) == {"bench"}
    keys = dict(re.findall(r"\$var (?:reg|wire) 1 (\S) (\w+) \$end", head))
    assert len(keys) == 7 and set(keys.values()) == {"clk", "rst", *WIRES}
    chunks = re.split(r"(?m)^#(\d+)$", body)[1:]
    samples, state = [], {}
    for tick, changes in zip(chunks[::2], chunks[1::2], strict=True):
        delta = {keys[k]: v for v, k in re.findall(r"(?m)^([01xz])(\S)$", changes)}
        if delta.get("clk") == "1":
            assert state["clk"] == "0" and state["rst"] == ("0" if samples else "1")
            assert int(tick) == 5000 + 10000 * len(samples)
            samples.append("".join(state[w] for w in WIRES))
        state.update(delta)
    assert len(samples) == 9
    return int("".join(samples[1:]), 2)


def paths(root, wd):
    capture = stage(root, wd).read_bytes()
    known = recorded(capture)
    (wd / "sweep.sv").write_text(SWEEP)
    cmd = ["iverilog", "-g2012", "-s", "sweep", "-o", "sweep.vvp", *PINS, "sweep.sv"]
    subprocess.run(cmd, cwd=wd, check=True, timeout=120)
    data = subprocess.check_output(["vvp", "sweep.vvp"], cwd=wd, timeout=120)
    rows = []
    digest = sha256()
    for line in data.splitlines():
        if b"$finish" in line:
            continue
        digest.update(line + b"\n")
        drive, pins, events = (int(x, 16) for x in line.split())
        assert drive == len(rows)
        assert drive == int("".join(f"{pins:040b}"[i : i + 2] for i in range(0, 40, 5)), 2)
        rows.append((pins ^ known, events))
    assert len(rows) == 65536
    summary = {
        "capture_sha256": sha256(capture).hexdigest(),
        "sweep_sha256": digest.hexdigest(),
        "readings": f"{known:040b}",
        "matching_drives": [f"{i:04x}" for i, (diff, _) in enumerate(rows) if not diff],
    }
    return rows, summary


def smallest(rows):
    # Every choice that rules out a smaller difference also rules out a
    # superset, even after a common loss. Only inclusion-minimal rows matter.
    keep = []
    for row in sorted(set(rows), key=int.bit_count):
        if all(row & old != old for old in keep):
            keep.append(row)
    return keep


def choices(opponents, loss):
    group = {"bit": lambda i: i, "edge": lambda i: i // 5, "wire": lambda i: i % 5}
    erasures = {None: 0}
    if loss != "none":
        for i in range(40):
            k = group[loss](i)
            erasures[k] = erasures.get(k, 0) | (1 << (39 - i))
    # Exhaustively try all subset sizes until the first feasible size.
    cuts = smallest(row & ~gone for row in opponents for gone in erasures.values())
    if 0 in cuts:
        return None
    useful = [i for i in range(40) if any(c & (1 << (39 - i)) for c in cuts)]
    for n in range(len(useful) + 1):
        answers = []
        for take in combinations(useful, n):
            kept = sum(1 << (39 - i) for i in take)
            if all(kept & row for row in cuts):
                answers.append([CELLS[i] for i in take])
        if answers:
            return answers
    raise AssertionError("full set should exclude every opponent")


def score(rows, t):
    mask = 128 >> t
    allowed = {bool(event & mask) for diff, event in rows if not diff}
    assert len(allowed) == 1
    result = allowed.pop()
    opponents = [diff for diff, event in rows if bool(event & mask) != result]
    minimal = smallest(opponents)
    return {
        "event": result,
        "opponents": len(opponents),
        "minimum_sets": {loss: choices(minimal, loss) for loss in ("none", "bit", "edge", "wire")},
    }


def main():
    assert PROJECT["event"] == "busy && !oe && (x == 4'd3)"
    assert PROJECT["start"] == "reset" and (PROJECT["history"], PROJECT["delay"]) == (5, 2)
    assert SETTINGS == {
        "clock": "bench.clk",
        "reset": "bench.rst",
        "skip": 1,
        "map": {w: "bench." + w for w in WIRES},
    }
    with TemporaryDirectory(prefix="line-oracle-") as tmp:
        rows, result = paths(Path.cwd(), Path(tmp) / "line")
    result["targets"] = [score(rows, t) for t in range(8)]
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
