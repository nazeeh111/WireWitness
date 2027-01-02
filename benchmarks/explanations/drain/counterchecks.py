"""Independent two-slot FIFO check on the original RTL. Run from the repository root."""

import hashlib
import subprocess
from collections import Counter
from pathlib import Path

FIFO = Path("integration/stream_fifo/sfifo.v")
CASE = Path("benchmarks/explanations/drain")
PREP = """read_verilog -sv integration/stream_fifo/sfifo.v benchmarks/explanations/drain/drain.sv
read_verilog -sv <<HDL
module review(input clk, rst, push, pop, mark,
              output empty, panel, answer, good, output reg [11:0] drive);
    wire full, head;
    drain dut(.clk(clk), .rst(rst), .push(push), .pop(pop), .mark(mark),
              .full(full), .empty(empty), .head(head));
    reg [3:0] empties, fulls;
    reg accepted;
    always @(posedge clk) begin
        empties <= {empties[2:0], empty};
        fulls <= {fulls[2:0], full};
        drive <= {drive[8:0], push, pop, mark};
        accepted <= pop && !empty && head;
    end
    assign panel = empties == 4'b1000 && fulls == 0;
    assign answer = accepted;
    wire fits_panel = drive[11] && (drive[8] == drive[7]) && (drive[5] == drive[4]);
    wire tag_value = drive[5] ? drive[3] : (drive[8] ? drive[6] : drive[9]);
    assign good = (panel == fits_panel)
        && (!panel || ((empty == (drive[1] && !drive[2]))
                   && (answer == (drive[1] && tag_value))));
endmodule
HDL
hierarchy -check -top review
proc
flatten
setattr -unset init w:*
memory_map
opt_clean
check -assert
"""

# Drive order is push, pop, mark at each of four successive rising edges.
INCIDENT = 0x9C2
NO_POP = 0x9C0
OPPOSITES = [0x982, 0x842, 0x9F2]
# The last two witnesses can instead be made positive by changing mark@0 or mark@2.
MARKER_PAIRS = [(0xA42, 0x842), (0x9FA, 0x9F2)]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_rtl(examples):
    """One synchronous reset, four active edges, then inspect without another transfer."""
    for file, sha in [
        (FIFO, "76a653781f1ecca1c1da92c4e5105ecd5d0f832b13cbfd31300ec88d9947e0c1"),
        (CASE / "drain.sv", "f3e6011340b64886889efc4b12255d2958c3f69dcdaaa6127859ecf54ad053fe"),
        (CASE / "drain.vcd", "11888ab0594102abd5a5c121831581357749b0b06079dd1e99ca482a042a5742"),
    ]:
        require(hashlib.sha256(file.read_bytes()).hexdigest() == sha, file)
    sat = "sat -seq 6 -set rst 0 "
    reset = sat + "-set-at 1 rst 1 "
    # Drop all init attributes, so this covers arbitrary initial bits including RAM.
    # No constraint on the post-edge push, pop or mark is necessary.
    commands = [PREP, reset + "-prove-skip 5 -prove good 1 -verify"]
    for drive, (post, event) in sorted(examples.items()):
        commands.append(
            reset + f"-set-at 6 drive 12'h{drive:03x} -set-at 6 panel 1 "
            f"-set-at 6 empty {post} -set-at 6 answer {event} -show drive"
        )
    # Negative control. The flags alone do not establish consistent pointers
    # if arbitrary, possibly unreachable, entry replaces the reset.
    commands.append(
        sat + "-set-at 2 dut.queue.rd_addr 1 -set-at 2 dut.queue.wr_addr 0 "
        "-set-at 2 dut.queue.o_fill 0 -set-at 6 drive 12'h9c2 -set-at 6 panel 1 "
        "-set-at 6 empty 1 -set-at 6 answer 0 -show drive"
    )
    check = subprocess.run(
        ["yosys", "-Q", "-"],
        input="\n".join(commands) + "\n",
        stdout=subprocess.PIPE,
        text=True,
        timeout=120,
        check=True,
    )
    require(check.stdout.count("SAT proof finished - no model found: SUCCESS!") == 1, "FIFO relation")
    require(
        check.stdout.count("SAT solving finished - model found:") == len(examples) + 1, "SAT witnesses"
    )
    print(
        "Yosys proved the panel, post level and delivery relations and confirmed",
        len(examples),
        "witnesses plus one arbitrary-entry counterexample",
    )


def pins(d):
    return [int(v) for v in f"{d:012b}"]


def domains():
    # Enumerate the proven relation, without reading a sweep or a compiler report.
    for d in range(4096):
        row = pins(d)
        push, pop, mark = row[::3], row[1::3], row[2::3]
        if push[0] and push[1:3] == pop[1:3]:
            origin = 2 if push[2] else 1 if push[1] else 0
            yield d, (pop[3] * (1 - push[3]), pop[3] * mark[origin])


def engineer(d, forced_pop):
    """Interrogate pop unless forced, then trace backwards to the latest insertion."""
    row = pins(d)
    if not forced_pop and not row[10]:
        return 0, 1
    cost = 0 if forced_pop else 1
    for t in (2, 1, 0):
        cost += int(t > 0)
        if t == 0 or row[3 * t]:
            return row[3 * t + 2], cost + 1
    raise ValueError("No source")


def check_case(rows, post, here, rivals, marker_pairs):
    # Each disjoint difference forces at least one question along the positive path.
    # Every fixed choice must also distinguish the two other marker pairs.
    seen = 0
    for positive, negative in [(here, d) for d in rivals] + marker_pairs:
        require(rows[positive] == 1 and rows[negative] == 0, "Wrong rival")
        mask = positive ^ negative
        require(not seen & mask, "Overlapping differences")
        seen |= mask
    # A fixed set reaching this bound uses pop@3 (unless forced), the three
    # marks and push or pop at each middle edge. Test all four equivalent sets.
    for i in (3, 4):
        for j in (6, 7):
            chosen = [2, 5, 8, i, j] + ([] if post == 1 else [10])
            values = {}
            for d, event in rows.items():
                word = pins(d)
                obs = tuple(word[k] for k in chosen)
                require(values.setdefault(obs, event) == event, "Insufficient fixed set")
            require(len(chosen) == len(rivals) + len(marker_pairs), "Wrong fixed cost")
    costs = Counter()
    for d, event in rows.items():
        prediction, cost = engineer(d, post == 1)
        require(event == prediction, "Engineer disagreement")
        costs[cost] += 1
    require(max(costs) == len(rivals) == engineer(here, post == 1)[1], "Adaptive bound")
    print(
        "post",
        post,
        "drives",
        len(rows),
        "deliveries",
        sum(rows.values()),
        "fixed",
        len(rivals) + len(marker_pairs),
        "adaptive histogram",
        dict(sorted(costs.items())),
    )
    return set(rivals + [here] + [d for pair in marker_pairs for d in pair])


def main():
    data = dict(domains())

    def group(post):
        return {d: e for d, (p, e) in data.items() if post is None or p == post}

    whole = group(None)
    need = check_case(whole, None, INCIDENT, [NO_POP, *OPPOSITES], MARKER_PAIRS)
    need |= check_case(group(1), 1, INCIDENT, OPPOSITES, MARKER_PAIRS)
    # If the paid status question comes first, consider the other possible answer too.
    need |= check_case(
        group(0), 0, 0x9C6, [0x9C4, 0x986, 0x846, 0x9F6], [(0xA46, 0x846), (0x9FE, 0x9F6)]
    )
    check_rtl({d: data[d] for d in need})
    # Compare full policies before knowing the extra level. Charge one
    # read for that level on both branches of the second policy.
    direct = [engineer(d, False)[1] for d in whole]
    first = [1 + engineer(d, bool(data[d][0]))[1] for d in whole]
    for method, costs in (("pop first", direct), ("post first", first)):
        print(method, "worst", max(costs), "uniform mean", sum(costs) / len(costs))


if __name__ == "__main__":
    main()
