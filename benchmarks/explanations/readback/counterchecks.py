"""Independent Yosys check for the readback experiment. Run from the repository root."""

import hashlib
import subprocess
from itertools import combinations
from pathlib import Path

CASE = Path("benchmarks/explanations/readback")
PIN = "30a92199f7ba9afe79e3fdc4b745c9510ed9a8ea320c4c469cd3af7ca6aa6582"
# Registers retain the last four edges. Bit 3 of each log is the oldest.
RTL = """read_verilog -sv fifomem.v readback.sv
read_verilog -sv <<HDL
module review(input clk, rst, slot, mark, blocked,
              output reg [11:0] drive, output reg [3:0] v,
              output reg prior, output post, panel, shortcut, correct);
    wire seen, stored;
    readback dut(.*);
    reg [3:0] b, s, m;
    always @(posedge clk) begin
        drive <= {drive[8:0],blocked,slot,mark};
        b <= {b[2:0],blocked};
        s <= {s[2:0],slot};
        m <= {m[2:0],mark};
        v <= {v[2:0],seen};
        prior <= seen && stored;
    end
    wire a0 = !b[3] && (s[3]==s[0]);
    wire a1 = !b[2] && (s[2]==s[0]);
    wire a2 = !b[1] && (s[1]==s[0]);
    wire v1 = !b[3] && (s[3]==s[2]);
    wire v2 = (!b[3] && (s[3]==s[1])) || (!b[2] && (s[2]==s[1]));
    wire expected = a2 ? m[1] : a1 ? m[2] : a0 && m[3];
    assign post = seen && stored;
    assign panel = (b==4'b0010 && v==4'b0011);
    assign shortcut = !panel || (s[3]!=s[2] && prior==(s[0]==s[3] ? m[3] : m[2]));
    assign correct = (v=={1'b0,v1,v2,(a0||a1||a2)}) && (prior==expected)
                  && (panel==((b==4'b0010) && (s[3]!=s[2])))
                  && shortcut && ((slot!=s[0]) || post==(b[0] ? prior : m[0]));
endmodule
HDL
hierarchy -check -top review
proc -noopt
flatten
setattr -unset init w:*
memory_map
opt_clean
check -assert
"""


def check(ok, why):
    if not ok:
        raise ValueError(why)


def incident():
    """Read only the pinned scalar fixture. Take all levels before each rising tick."""
    manifest = (CASE / "SHA256SUMS").read_bytes()
    check(hashlib.sha256(manifest).hexdigest() == PIN, "Changed input manifest")
    for row in manifest.decode().splitlines():
        sha, name = row.split()
        check(hashlib.sha256((CASE / name).read_bytes()).hexdigest() == sha, name)
    ids, blocks = {}, {}
    for line in (CASE / "readback.vcd").read_text().splitlines():
        if line.startswith("$var "):
            _, _, width, code, pin, _ = line.split()
            check(width == "1", "Expected scalar")
            ids[code] = pin
        elif line.startswith("#"):
            changes = blocks.setdefault(int(line[1:]), {})
        elif line and line[0] in "01xz":
            changes[ids[line[1:]]] = line[0]
    state, edges = {}, []
    for at, changes in blocks.items():
        if state.get("clk") == "0" and changes.get("clk") == "1":
            edges.append((at, state, state | changes))
        state = state | changes
    check([t for t, _, _ in edges] == [5000, 15000, 25000, 35000, 45000], "Clock times")

    def levels(pin, k=1):
        return "".join(row[k][pin] for row in edges[1:])

    check(edges[0][1]["rst"] == "1" and levels("rst") == "0000", "Reset")
    check(levels("slot") == levels("slot", 2), "The slot must stay put across the rise")
    check((levels("blocked"), levels("seen"), levels("seen", 2)) == ("0010", "0011", "1111"), "Panel")
    bits = "".join(x[k] for _, x, _ in edges[1:] for k in ("blocked", "slot", "mark"))
    return int(bits, 2)


def row(d):
    """Mirror the independently checked prior-write expression in the SAT harness."""
    history, cells = {}, 0
    for t in range(4):
        triple = d >> (9 - 3 * t) & 7
        slot = triple >> 1 & 1
        cells = cells << 4 | triple << 1 | (slot in history)
        prior = history.get(slot, 0)
        if triple < 4:
            history[slot] = triple & 1
    return cells, prior


def check_rtl(target, drives):
    # Step 1 samples reset with arbitrary other inputs. Steps 2..5 sample
    # active transfers. Inspect the logs at step 6, before a fifth transfer.
    base = "sat -seq 6 -set-init-def -set-def-inputs -set rst 0 "
    reset = base + "-set-at 1 rst 1 "
    commands = [
        RTL,
        reset + "-prove-skip 5 -prove correct 1 -verify",
        base + "-prove-skip 5 -prove shortcut 1 -verify",
    ]
    for d in drives:
        word, event = row(d)
        valid = sum((word >> (4 * t) & 1) << t for t in range(4))
        native = (
            "-set-at 2 stored 1 -set-at 3 stored 0 -set-at 4 stored " + str(event) + " "
            if d in (0x2FA, 0x2BA)
            else ""
        )
        commands.append(
            reset + f"-set-at 6 drive 12'h{d:03x} -set-at 6 prior {event} "
            f"-set-at 6 v {valid} -set-at 6 slot {(d >> 1) & 1} "
            + ("-set-at 6 post 0 " if d == target else "")
            + native
            + "-show drive"
        )
    log = subprocess.check_output(
        ["yosys", "-Q", "-"], cwd=CASE, input="\n".join(commands) + "\n", text=True, timeout=120
    )
    check(log.count("SAT proof finished - no model found: SUCCESS!") == 2, "Source equations")
    check(log.count("SAT solving finished - model found:") == len(drives), "Source witnesses")


def minimum(diffs, allowed, n):
    """All minimum hitting sets up through the claimed bound n."""
    for count in range(n + 1):
        cuts = set()
        for group in combinations([1 << i for i in range(16) if allowed >> i & 1], count):
            mask = sum(group)
            if all(mask & d for d in diffs):
                cuts.add(mask)
        if cuts:
            return cuts
    raise ValueError("No conclusive subset")


def main():
    target = incident()
    records = dict(row(d) for d in range(4096))
    here, event = row(target)
    check((target, here, event) == (0x0F2, 0x06D5, 1), "Captured incident")
    # Four-bit nibbles are blocked, slot, mark and seen in chronological order.
    panel = {k: v for k, v in records.items() if not (k ^ here) & 0x9999}
    yes = {k for k, v in panel.items() if v}
    no = panel.keys() - yes
    check(len(records) == 4096 and len(yes) == len(no) == 64, "Panel population")
    for k, v in panel.items():
        supplier = 1 if (k >> 10 & 1) == (k >> 2 & 1) else 0
        check(v == (k >> (13 - 4 * supplier) & 1), "Backwards scan")
    # Three disjoint changes force three adaptive readings on this incident.
    rivals = [0x0B2, 0x0F0, 0x472]
    diffs = []
    for d in rivals:
        other, ans = row(d)
        check(not ans and other in no and not (other ^ here) & sum(diffs), "Disjoint rival")
        diffs.append(other ^ here)
    check(minimum({here ^ k for k in no}, 0x6666, 3) == {0x4204, 0x0604}, "Incident minima")
    check(minimum({x ^ y for x in yes for y in no}, 0x6666, 4) == {0x6204, 0x2604}, "Fixed minima")
    check(
        minimum({here ^ k for k, v in records.items() if not v}, 0xFFFF, 5) == {0x4285, 0x0E84},
        "Paid panel",
    )
    # Hiding blocked@2 alone defeats even all eight auxiliary levels.
    check(row(0x0D2) == (here ^ 0x80, 0), "Unblocked replacement")
    # Without seen, the same slot0/slot3/mark1 path can point to an invalid word.
    cells, prior = row(0x072)
    check(not prior and not (cells ^ here) & (0x8888 | 0x4204) and not cells & 1, "Unseen word")
    # The native panel witnesses differ on mark1 alone. Constrain their
    # displayed initial RAM as well as the terminal pre-edge level above.
    check(row(0x2FA) == (0x26F5, 1) and row(0x2BA) == (0x24F5, 0), "Native witnesses")
    check_rtl(target, [target, *rivals, 0x2F0, 0x0D2, 0x072, 0x2FA, 0x2BA])
    print("128 compatible drives split 64/64. Incident 3, worst 3, fixed 4. All cells charged 5.")
    print("Pre-edge marker 1, same-slot post 0. Two SAT proofs and nine RTL witnesses passed.")


if __name__ == "__main__":
    main()
