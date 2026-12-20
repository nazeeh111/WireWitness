#!/usr/bin/env python3
"""Same-run adaptive readback on the FIFO. Compare with all original RTL executions."""

import argparse
import itertools
import json
import time
from pathlib import Path

from holdout import HERE, SOURCE, simulate
from run import ROOT, environment, obtain, save_project, usage

from wirewitness.capture import options
from wirewitness.common import Error, digest
from wirewitness.engine import Project
from wirewitness.resolution import Resolution
from wirewitness.spec import require

# The event is the expected head marker after two accepted writes.
# The source testbench separately observes the actual RAM output.
EVENT = (
    "!o_empty && past(w_wr,2) && past(w_wr) && "
    "((past(w_rd) && past(i_data)) || (!past(w_rd) && past(i_data,2)))"
)
OFFERS = ["i_rd@1=1", "i_data@0=1", "i_data@1=1"]
PROBE = """
module read_marker #(parameter DELAY = 0, WRITE_ON_FULL = 0);
    enumerate_fifo #(.DELAY(DELAY), .WRITE_ON_FULL(WRITE_ON_FULL)) trial();
    always @(posedge trial.clk)
        if (!trial.rst && trial.sample == 2)
            $display("HEAD %0d %b %b", trial.run, trial.empty, trial.value);
endmodule
"""


def direct_output(project):
    """Record whether the same import admits a query on the actual RAM data."""
    event = "!o_empty && o_data"
    try:
        Project({**project.cfg, "event": event}, project.sources, design=project.design)
    except Error as exc:
        if "Unknown or high-impedance constant" not in str(exc):
            raise
        return {"event": event, "status": "unsupported", "reason": str(exc)}
    return {"event": event, "status": "imported"}


def original(source, write, timeout):
    """Select precisely the six retained readings of the supplied VCD."""
    sources = {"sfifo.v": source, "read_marker.sv": PROBE}
    flags = ["-DHIDDEN", f"-Pread_marker.WRITE_ON_FULL={write}"]
    output = simulate("read_marker", 0, sources, flags, timeout)
    lines = output.splitlines()
    require(len(lines) == 2 * 4096, "Incomplete FIFO simulation")
    table = {}
    matches = 0
    for i in range(4096):
        tag, run, empty, head = lines[2 * i].split()
        label, index, sample, _ = lines[2 * i + 1].split()
        require((tag, label, int(run), int(index)) == ("HEAD", "RUN", i, i), "Misaligned samples")
        data = format(int(sample, 16), "018b")
        # Each frame starts with i_wr and o_full. The VCD has 110 and 000.
        if data[0:2] + data[6:8] + data[12:14] != "101000":
            continue
        matches += 1
        word = data[8] + data[5] + data[11]  # read@1, payload@0, payload@1
        require(empty == "0" and head == word[1 + int(word[0])], "Expected and actual heads differ")
        require(table.setdefault(word, head) == head, "Hidden input affects head")
    require(matches and set(table.values()) == {"0", "1"}, "No ambiguous observation")
    return matches, table


def compare(table, result):
    """Try every fixed subset and every branching order for three unit-price readings."""

    def decision_depth(rows):
        if len(set(rows.values())) == 1:
            return 0
        costs = []
        for i in range(3):
            children = [{w: y for w, y in rows.items() if w[i] == bit} for bit in "01"]
            if all(children):
                costs.append(1 + max(map(decision_depth, children)))
        return min(costs)

    good = []
    for size in range(4):
        for ids in itertools.combinations(range(3), size):
            groups = {}
            if all(groups.setdefault(tuple(w[i] for i in ids), y) == y for w, y in table.items()):
                good.append(list(ids))
    report = result.report()
    fixed = len(good[0])
    require(
        report["fixed_readings"] in good
        and len(report["fixed_readings"]) == fixed == report["fixed_cost"],
        "Fixed plan differs",
    )
    depths = []
    for word, hit in table.items():
        answers = ""
        step = result.follow()
        while step["status"] == "ask":
            require(len(answers) < 3, "Read policy did not finish")
            answers += word[step["next"]]
            step = result.follow(answers)
        require(step["status"] == ("failure" if hit == "1" else "clear"), "Wrong readback")
        require(step["spent"] == len(answers), "Price differs from the number of reads")
        depths.append(step["spent"])
    require(max(depths) == decision_depth(table) == report["worst_cost"], "Worst cost differs")
    return report


def projection(where, count, table):
    """Compare the NAND problem supplied to AnTT with the original RAM simulation."""
    raw = (where / "adversary.json").read_bytes()
    model = json.loads(raw)
    free = model["ninputs"] - 2
    require(0 <= free <= 12, "Unexpected number of independent FIFO inputs")
    observed = {}
    matches = 0
    for values in itertools.product((0, 1), repeat=free):
        bits = [0, 1, *values]
        for a, b in model["gates"]:
            bits.append(1 - bits[a] * bits[b])
        if not bits[model["legal"]]:
            continue
        matches += 1
        word = "".join(str(bits[q]) for q, _ in model["queries"])
        bit = str(bits[model["event"]])
        require(observed.setdefault(word, bit) == bit, "Different outcomes for one full word")
    # Icarus drives three bits at each of four edges, including reset.
    # The compiler can omit inputs that affect none of the model outputs.
    require(observed == table, "The projected model differs from the original RAM output")
    require(matches * 2 ** (12 - free) == count, "Different number of compatible inputs")
    return {
        "adversary_sha256": digest(raw),
        "gates": len(model["gates"]),
        "assignments": 2**free,
        "compatible": matches,
    }


def main():
    started = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "reads")
    p.add_argument("--timeout", type=int, default=600)
    args = p.parse_args()
    args.out.mkdir(parents=True)
    raw = (HERE / "sfifo_head.vcd").read_bytes()
    src = obtain(SOURCE, args.cache)
    inputs = {"sfifo.v": src}
    summary = {
        "format": "wirewitness.readback/1",
        "source": SOURCE,
        "timeout_s": args.timeout,
        **environment(args.out),
        "event": EVENT,
        "offers": OFFERS,
        "rows": [],
    }
    for write in (0, 1):
        cfg = json.loads((HERE / "cases/sfifo.json").read_text())
        cfg["parameters"]["OPT_WRITE_ON_FULL"] = write
        cfg.update(event=EVENT, candidates=[])
        del cfg["budget"]
        count, table = original(src, write, args.timeout)
        project = Project(cfg, inputs, seconds=args.timeout)
        settings = options(project.spec, "shelf", skip=1, reset="shelf.i_reset")
        where = args.out / f"write-{write}"
        save_project(args.out / f"write-{write}.wwproj", project)
        result = Resolution(project, raw, settings, OFFERS, timeout=args.timeout)
        result.certify(timeout=args.timeout)
        result.save(where)
        fresh = Project(cfg, inputs, seconds=args.timeout)
        checked = Resolution.replay(fresh, raw, settings, OFFERS, where, timeout=args.timeout)
        report = compare(table, checked)
        print(
            "Write on full",
            write,
            "fixed",
            report["fixed_cost"],
            "adaptive",
            report["worst_cost"],
            flush=True,
        )
        summary["rows"].append(
            {
                "write_on_full": write,
                "matching_sequences": count,
                "direct_output": direct_output(project),
                "observed_head": table,
                "projection": projection(where, count, table),
                "replayed": True,
                "report": report,
                "transcript_sha256": digest((where / "closed.ww").read_bytes()),
            }
        )
    summary.update(usage(started))
    (args.out / "results.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()
