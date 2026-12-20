"""A real RTL example that needs more distinct post answers than the local budget.

The selected requester is one-hot and every state can choose any requester.
A sampled zero excludes that winner. Every other requester remains possible.
Distinct partial words make distinct successor masks. No universal question
with fixed outputs can cover calls with different successor masks.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from wirewitness import scan
from wirewitness.capture import options
from wirewitness.common import Budget, Limit
from wirewitness.engine import Project
from wirewitness.hindsight import Sweep
from wirewitness.plant import Plant
from wirewitness.scan_transfer import MAX_TRANSFERS, Transfers

src = """module sticky(input clk, rst, input [3:0] sel, output [13:0] request,output same);
reg [3:0] held;
wire [3:0] winner = sel<14 ? sel : 4'd0;
assign request = 14'b1 << winner;
assign same = held == winner;
always @(posedge clk) if(rst) held<=0; else held<=winner;
endmodule
"""
cfg = {
    "top": "sticky",
    "clock": "clk",
    "sources": ["sticky.sv"],
    "event": "same",
    "reset": {"signal": "rst", "active": 1},
    "observed": ["request"],
    "start": "reachable",
}
p = Project(cfg, {"sticky.sv": src}, seconds=120)
raw = """$var wire 1 a clk $end
$var wire 1 b rst $end
$var wire 14 c request [13:0] $end
$enddefinitions $end
#0
0a
1b
#1
1a
#2
0b
"""
raw += "".join(
    f"#{2 * i + 3}\n0a\nb{format(i, '014b').replace('0', 'x').replace('1', '0')} c\n#{2 * i + 4}\n1a\n"
    for i in range(8193)
)
cfg = options(p.spec, skip=1, reset="rst")
times, patterns, channels = scan.sample_words(p.window, raw.encode(), cfg, "reset")
assert len(set(patterns)) == len(patterns) == 8193 > MAX_TRANSFERS and all(
    v == 0 and k < 16383 for k, v in patterns
)
plant = Plant(p, budget=Budget(120))
print(
    "actual states",
    len(plant.states),
    "moves",
    len(plant.moves),
    "channels",
    channels,
    "known patterns",
    len(patterns),
    flush=True,
)
assert len(plant.states) == 14 and len(plant.moves) == 196
by_dst = {d: w for s, w, e, d, _ in plant.moves}
assert set(by_dst.values()) == {1 << i for i in range(14)}
assert {(s, w, e, d) for s, w, e, d, _ in plant.moves} == {
    (s, by_dst[d], int(s == d), d) for s in range(14) for d in range(14)
}
t = Transfers(plant)
try:
    Sweep(t, patterns, sum(1 << i for i in plant.initial))
    raise AssertionError("must stop on certificate budget")
except Limit as exc:
    assert "distinct capture" in str(exc)
    print("expected limit", len(t.problems), t.words, exc)
