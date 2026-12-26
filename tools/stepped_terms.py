"""Read the exported PipelineRTL template, then bind one stepped proof per point.

Call after manifest and native allocation replay. Only bounded integers and
fixed terms enter the quotation. The reader and RTL lowering remain trusted.
"""

from __future__ import annotations

import re

from residual_terms import named
from scan_terms import expect

from wirewitness.pipeline import menu

# Fixed grammar. Every D and Q expression, sensitivity list, output, alias
# and slice is consumed. Comments carry no proof data.
SHAPE = re.compile(
    r"""module ww_monitor \(
    input wire clk, clear,
    input wire \[0:0\] probe,
    output wire valid, alarm,
    output reg sticky
\);
(?:    localparam \[(?P<p>[0-9]{1,2}):0\] LAST = (?P<width>[0-9]{1,2})'d(?P<last>[0-9]{1,2});
    reg \[(?P=p):0\] phase;
    always @\(posedge clk\)
        if \(clear\) phase <= 0;
        else if \(phase != LAST\) phase <= phase \+ 1'b1;
)?(?:    reg \[(?P<r>[0-9]{1,2}):0\] history;
    always @\(posedge clk\)
        if \(clear\) history <= 0;
        else history <= (?P<next>probe\[0\]|\{history\[[0-9]{1,2}:0\], probe\[0\]\});
)?    assign valid = !clear(?P<gate> && \(phase == LAST\))?;
    assign alarm = valid && (?P<bit>probe\[0\]|history\[[0-9]{1,2}\]);
    always @\(posedge clk\)
        if \(clear\) sticky <= 0;
        else if \(alarm\) sticky <= 1;
endmodule
"""
)


def decode(raw):
    expect(isinstance(raw, bytes) and len(raw) <= 8192, "Invalid pipeline monitor size")
    lines = raw.decode("utf-8").split("\n", 4)
    expect(
        len(lines) == 5
        and all(
            s.startswith("// ") and "\r" not in s and "\0" not in s and "\\" not in s
            for s in lines[:4]
        ),
        "Unexpected monitor header",
    )
    match = SHAPE.fullmatch(lines[4])
    expect(match is not None, "Unexpected pipeline monitor body")
    p = int(match["p"]) + 1 if match["p"] is not None else 0
    last = int(match["last"] or "0")
    r = int(match["r"]) + 1 if match["r"] is not None else 0
    expect(
        p == last.bit_length() == int(match["width"] or "0")
        and last <= 48
        and bool(match["gate"]) == bool(p),
        "Phase storage or qualification changed",
    )
    expect(
        r <= 24 and match["bit"] == (f"history[{r - 1}]" if r else "probe[0]"), "Wrong report source"
    )
    if r:
        shift = "probe[0]" if r == 1 else f"{{history[{r - 2}:0], probe[0]}}"
        expect(match["next"] == shift, "Wrong residual shift")
    return p, r, last


def terms(name, index, p, r, last):
    reduce_zero = "unfolding std.Nat.ℕ_discrete\n" if p == 0 else ""
    ready = f"R.full {p} {last} q.0" if p else "true"
    phase = f"R.following {p} {last} q.0" if p else "tt"
    bit = f"lag {r} q.1 probe" if r else "probe"
    data = f"push {r} q.1 probe" if r else "tt"
    pick = f"(G.pins n m p a circuit menu {index})"
    room = f"(le-add_right {last + 1} {(1 << p) - last - 1})"
    return f"""
-- Q before the edge, clear, and probe in. Valid, alarm, old sticky,
-- and the D registers out. Omitted zero-width fields use Unit.
abbrev pub device-{name} : R.Machine {p} {r}
device-{name} q true probe = ((false, false), q.2, R.empty {p} {r})
device-{name} q false probe =
    let valid = {ready} in
    let alarm = valid && {bit} in
    ((valid, alarm), q.2, ({phase}, {data}, cond alarm true q.2))

pub step-{name} : R.Matches {p} {r} (d + h) device-{name}
{reduce_zero}step-{name} q true probe = refl
step-{name} q false probe = R.compared {p} {r} (d + h) q false probe

pub sampled-{name} :
    (G.mask n m p a circuit menu buy-{name} {index} ≡ true) ×
    R.Correct {p} {r} d (d + h) (W.hit n m circuit) {pick}
        (R.rearmed (W.plant n m circuit)) device-{name}
sampled-{name} = (refl, R.every-clock (R.rearmed (W.plant n m circuit)) (W.hit n m circuit)
    (W.held n m circuit stage) n
    (R.rearm-chain (W.plant n m circuit) (W.hit n m circuit) (W.held n m circuit stage) n
        (W.chain n m circuit stage n linked))
    (age {index}) {r} h (fits {index}) {pick}
    (λ e ok t. G.binding n m p a circuit menu checked t {index} e)
    {p} {room} device-{name} step-{name})
"""


def hardware(result, files, source, names):
    """Append to the source and unqualified names from pipeline_terms.emit(result)."""
    if not result.points:
        return source, names
    imports = """use grouped as G
use wires as W
use stepped as R
from std.Nat use ◌+◌
from std.Bool use cond, ◌&&◌
from residual use lag, push"""
    expect(source.count("use grouped as G") == 1, "Unexpected pipeline template")
    source = source.replace("use grouped as G", imports)
    names = list(names)
    free, groups = menu(result.plant.w)
    slots = [(i, None) for i in free] + [(i, j) for j, group in enumerate(groups) for i in group]
    for point in result.points:
        key = point.name
        p, r, last = decode(files[key + "-monitor.sv"])
        expect(r == point.bits and last == result.time.fill, "Monitor timing differs from the plan")
        slot = slots.index((point.tail.chosen[0], point.offers[0] if point.offers else None))
        source += terms(key, named(slot), p, r, last)
        names.extend((f"step-{key}", f"sampled-{key}"))
    expect(len(source.encode()) <= 160000, "Oversized stepped pipeline quotation")
    return source, names
