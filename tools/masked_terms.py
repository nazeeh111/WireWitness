"""Decode the small redundant reporter independently from its purchase.

The physical bus and the timing of each lane come from the checked menu.
The register widths, shift slots and multiplexer select indices come from
the HDL. Shared indices in the two sides are compared in AnTT.
"""

from __future__ import annotations

import re
from pathlib import Path

from residual_terms import at, cardinal, named, tape
from scan_terms import expect

from wirewitness.pipeline import menu

TEMPLATE = Path(__file__).resolve().parents[1] / "theory/masked/Quote.antt"

SHAPE = re.compile(
    r"""module ww_monitor \(
    input wire clk, clear,
    input wire \[(?P<e>[12]):0\] probe, present,
    output wire valid, alarm,
    output reg sticky
\);
    localparam \[(?P<p>[0-4]):0\] LAST = (?P<width>[1-5])'d(?P<last>[1-9]|1[0-6]);
    reg \[(?P=p):0\] phase;
    always @\(posedge clk\)
        if \(clear\) phase <= 0;
        else if \(phase != LAST\) phase <= phase \+ 1'b1;
    reg \[(?P<h>[0-7]):0\] history;
    // Combinational\. The last slot is due now\.
    wire \[(?P<r>[1-8]):0\] carried = \{history, 1'b0\};
    wire \[(?P=r):0\] slots;
(?P<assignments>(?:    assign slots\[[^\n]+\n){1,9})    always @\(posedge clk\)
        if \(clear\) history <= 0;
        else history <= slots\[(?P=h):0\];
    assign valid = !clear && \(phase == LAST\);
    assign alarm = valid && slots\[(?P=r)\];
    always @\(posedge clk\)
        if \(clear\) sticky <= 0;
        else if \(alarm\) sticky <= 1;
endmodule
"""
)
MUX = re.compile(r"    assign slots\[([0-8])\] = present\[([0-2])\] \? probe\[\2\] : carried\[\1\];")
COPY = re.compile(r"    assign slots\[([0-8]):([0-8])\] = carried\[\1:\2\];")


def decode(raw):
    expect(isinstance(raw, bytes) and len(raw) <= 8192, "Invalid redundant monitor size")
    prefix, separator, body = raw.decode("utf-8").partition("\nmodule ")
    lines = prefix.split("\n")
    expect(
        separator
        and all(
            s.startswith("// ") and "\r" not in s and "\0" not in s and "\\" not in s for s in lines
        ),
        "Invalid redundant monitor header",
    )
    shape = SHAPE.fullmatch("module " + body)
    expect(shape is not None, "Unknown redundant monitor template")
    p, last = int(shape["p"]) + 1, int(shape["last"])
    r, count = int(shape["r"]), int(shape["e"]) + 1
    expect(
        p == last.bit_length() == int(shape["width"])
        and int(shape["h"]) + 1 == r
        and len(lines) == count + 6,
        "Redundant monitor widths or header changed",
    )
    # Expand each copy slice and require a single driver for every slot.
    slots = []
    for line in shape["assignments"].rstrip("\n").split("\n"):
        if mux := MUX.fullmatch(line):
            expect(int(mux[1]) == len(slots), "Missing or repeated overwrite slot")
            slots.append(int(mux[2]))
        else:
            span = COPY.fullmatch(line)
            expect(span and int(span[1]) >= int(span[2]) == len(slots), "Invalid carry slice")
            slots += [None] * (int(span[1]) + 1 - len(slots))
    lanes = [i for i in slots if i is not None]
    expect(len(slots) == r + 1 and sorted(lanes) == list(range(count)), "Bad redundant slot coverage")
    return p, last, slots


def layout(result, pt):
    # Derive bus order from the signal labels, independently of the HDL.
    line = result.plant
    free, groups = menu(line.w)
    slots = [(i, None) for i in free] + [(i, j) for j, g in enumerate(groups) for i in g]
    signals = sorted((line.w.all_taps[i].label, i) for i in pt.tail.chosen)
    expected = [{"index": j, "net": name, "oldest": 0} for j, (name, _) in enumerate(signals)]
    expect(pt.tail.pins == expected, "Changed physical pin map")
    by_age = {}
    for lane, (_, pin) in enumerate(signals):
        at_slot = next(
            i
            for i, (occ, owner) in enumerate(slots)
            if occ == pin and (owner is None or owner in pt.offers)
        )
        by_age[line.model["ages"][pin]] = lane, named(at_slot)
    expect(len(by_age) == len(signals), "Repeated physical age")
    return by_age


def wiring(key, by_age):
    # Generate finite age patterns plus an explicit all-later clause.
    terms = []
    requirements = [None] * len(by_age)
    for lane, index in by_age.values():
        requirements[lane] = (
            f"((w {lane}).0 ≡ true → (w {lane}).1 ≡ G.pins n m p a circuit menu {index} x)"
        )
    terms.append(f"abbrev wires-{key} : Wiring\nwires-{key} x w = " + " ×\n    ".join(requirements))
    addresses = [cardinal(j) for j in range(max(by_age) + 1)]
    addresses.append(cardinal(len(addresses)).replace("zero", "j"))
    used, read, subset, sound = [], [], [], []
    for j, pat in enumerate(addresses):
        valid, value = "false", "(false, false)"
        offered = reported = "absurd (false≢true ok)"
        if j in by_age:
            lane, index = by_age[j]
            valid, value, offered = "true", f"w {lane}", "refl"
            reported = (
                f"(refl, good.{lane} ok ∙ (λ t. G.binding n m p a circuit menu checked t {index} x))"
            )
        used.append(f"used-{key} {pat} = {valid}")
        read.append(f"read-{key} w {pat} = {value}")
        subset.append(f"offered-{key} {pat} ok = {offered}")
        sound.append(f"sound-{key} x w good {pat} ok = {reported}")
    terms.extend(
        [
            f"abbrev used-{key} : E.Ages\n" + "\n".join(used),
            f"abbrev read-{key} : K.Bus → E.View\n" + "\n".join(read),
            f"pub offered-{key} : (j : ℕ) → used-{key} j ≡ true → selected buy-{key} j ≡ true\n"
            + "\n".join(subset),
            f"pub sound-{key} : (x : W.Move n m) (w : K.Bus) → wires-{key} x w →\n"
            f"    E.Sound (R.rearmed plant) target held used-{key} x (read-{key} w)\n"
            + "\n".join(sound),
        ]
    )
    return "\n\n".join(terms)


def monitor(key, k, p, last, slots):
    r = len(slots) - 1
    equations = []
    for j, lane in enumerate(slots):
        carry = at("q.1", j - 1) if j else "false"
        expr = carry if lane is None else f"cond (w {lane}).0 (w {lane}).1 {carry}"
        equations.append(f"    let bit-{j} = {expr} in")
    logic = "\n".join(equations)
    next_word = tape(f"bit-{i}" for i in range(r))
    room = f"(le-add_right {last + 1} {(1 << p) - last - 1})"
    return f"""
abbrev device-{key} : K.Machine {p} {r}
device-{key} q true w = ((false, false), q.2, R.empty {p} {r})
device-{key} q false w =
{logic}
    let valid = R.full {p} {last} q.0 in
    let alarm = valid && bit-{r} in
    ((valid, alarm), q.2, (R.following {p} {last} q.0, {next_word}, cond alarm true q.2))

pub step-{key} : K.Matches {p} {k} {r} (d + h) read-{key} device-{key}
step-{key} q true w = refl
step-{key} q false w = refl

pub sampled-{key} : Installed wires-{key} used-{key} read-{key} {p} {k} {r} device-{key}
sampled-{key} initial bus cs s xs x w legal wiring budget =
    K.every-clock (R.rearmed plant) target held n
        (R.rearm-chain plant target held n moves) used-{key}
        (λ j ok. bounded buy-{key} j (offered-{key} j ok))
        {k} {r} h loss refl (le_refl loss) {p} {room} read-{key} device-{key} step-{key}
        initial bus cs s xs x w legal
        (trace wires-{key} used-{key} read-{key} sound-{key} (x ∷ xs) (w ∷ K.epoch cs) wiring)
        budget
"""


def hardware(result, files, source, names):
    if not result.points:
        return source, names
    imports = """use market as M
use masked as K
use stepped as R
from std.List use map
from access use Legal"""
    expect(source.count("use market as M") == 1, "Unknown purchase quotation")
    source = source.replace("use market as M", imports)
    source += "\n" + TEMPLATE.read_text(encoding="utf-8")
    names = [*names, "trace"]
    for pt in result.points:
        key = pt.name
        p, last, slots = decode(files[f"{key}-monitor.sv"])
        mapping = layout(result, pt)
        k = min(mapping)
        expect(len(slots) == pt.bits + 1 and last == result.time.fill, "Changed reporter timing")
        expect(
            {k + j: lane for j, lane in enumerate(slots) if lane is not None}
            == {a: v[0] for a, v in mapping.items()},
            "Wrong physical lane for this slot",
        )
        source += "\n" + wiring(key, mapping) + "\n" + monitor(key, k, p, last, slots)
        names.extend(f"{tag}-{key}" for tag in ("offered", "sound", "step", "sampled"))
    expect(len(source.encode()) <= 160000, "Oversized masked report quotation")
    return source, names
