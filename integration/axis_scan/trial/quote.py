"""Cross-check the unrestricted AnTT instance against Icarus and the compiled graph."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

if __package__:
    from . import study
else:
    import study

# Explicit SD commands, with -1 for a shared clear. Edges include the clears.
COMMANDS = (-1, 0, 2, 0, 3, 1, 0, 1, 3, 2, 1, 2, 0, 2, 3, -1, 1, -1, 2, -1, 3)
RAW = (11, 13, 14, 15)
STICKY = (9, 10, 17, 19, 21)
SEGMENTS = ("(false,false)", "(false,true)", "(true,false)", "(true,true)")
check = study.check


def measure(out):
    """Read the event before each rising edge and the settled latch afterwards."""
    script = (
        """module quoted;
    reg clk=0, rst=0, s=0, d=0, sticky;
    wire r, v;
    axis_source dut(.clk(clk), .rst(rst), .s_axis_tvalid(s), .m_axis_tready(d),
                    .s_axis_tready(r), .m_axis_tvalid(v));
    wire alarm = !rst && dut.skid.genblk1.store_axis_input_to_temp && s;
    always @(posedge clk) sticky <= rst ? 0 : sticky || alarm;
    task tick(input integer cmd);
        reg [4:0] word;
        reg before_edge;
        begin
            rst = cmd < 0; {s,d} = rst ? 0 : cmd[1:0]; #1;
            word = rst ? 16 : {s,r,v,d}; before_edge = alarm;
            clk = 1; #1;
            $display("%d %d %d", word, before_edge, sticky);
            clk = 0; #1;
        end
    endtask
    initial begin
"""
        + "".join(f"        tick({cmd});\n" for cmd in COMMANDS)
        + "    end\nendmodule\n"
    )
    (out / "quoted.sv").write_text(script)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "quoted",
            "-o",
            "quoted.vvp",
            "axis_register.v",
            "axis_source.sv",
            "quoted.sv",
        ],
        cwd=out,
        timeout=60,
        check=True,
    )
    log = subprocess.check_output(["vvp", "quoted.vvp"], cwd=out, text=True, timeout=60)
    return [tuple(map(int, line.split())) for line in log.splitlines()]


def declaration(source, head, expected):
    """Require exactly one matching literal declaration, allowing layout changes."""
    rhs = re.findall("^" + re.escape(head) + r"([^\n]*(?:\n[ \t]+[^\n]*)*)", source, re.MULTILINE)

    def tokens(text):
        return re.findall(r"[\w-]+|[^\s]", text)

    check(
        len(rhs) == 1 and tokens(rhs[0]) == tokens(expected), f"Quoted declaration differs at {head}"
    )


def binding(edges, capture, first, count):
    """Generate declaration bodies from the measured rows, prefix words and readings."""
    ids = {v: i for i, v in enumerate((0, 1, 3, 6))}
    rows = [(ids[s], w, ids[t]) for (s, _), (w, _, t) in sorted(edges.items())]
    rows += [(s, 16, 0) for s in range(5)]  # State 4 precedes the first compulsory clear.
    declaration(first, "rows =", str(rows))
    declaration(first, "pins =", str(list(range(16))))
    declaration(first, "step s w t =", "Listed (s,w,t) rows")
    declaration(first, "label x y =", "beq true false x y")
    declaration(first, "event w =", "label w 14")
    declaration(first, "latch clear prior alarm =", "cond clear false (prior || alarm)")
    trace = [word for word, _, _ in capture]
    declaration(first, "trace =", str(trace))
    epochs = []
    visits = []
    state = 4
    level = 0
    for cmd, (word, raw, sticky) in zip(COMMANDS, capture, strict=True):
        if cmd < 0:
            epochs.append([])
            wanted, event, nxt = 16, 0, 0
            level = 0
        else:
            wanted, event, nxt = edges[state, cmd]
            epochs[-1].insert(0, word)
            level |= event
        check(
            (word, raw, sticky) == (wanted, event, level),
            "Icarus trace disagrees with the measured graph",
        )
        row = (4 if state == 4 else ids[state], word, ids[nxt])
        visits.append((rows.index(row), *row))
        state = nxt
    walk = "tt"
    for i, s, w, t in reversed(visits):
        walk = f"({t}, use-row {i} {s} {w} {t} refl, {walk})"
    declaration(first, "axis-walk =", f"({walk}, refl)")
    for key, epoch in zip(SEGMENTS, epochs, strict=True):
        declaration(first, "trial " + key + " =", str(epoch))
    raw_words = [trace[i - 1] for i in RAW]
    declaration(first, "raw w =", "Listed w " + str(raw_words))
    declaration(
        first,
        "pub raw-positions :",
        " × ".join(f"(get_or trace {i - 1} 16 ≡ {trace[i - 1]})" for i in RAW),
    )
    declaration(count, "four =", str(sorted(raw_words)))
    declaration(count, "hidden w =", " || ".join(f"label w {n}" for n in sorted(raw_words)))
    declaration(count, "keep w =", "label w 0 || label w 1 || label w 8 || label w 9 || event w")
    declaration(count, "marked w =", "keep w || hidden w")
    declaration(count, "nine =", str(sorted(raw_words) + [0, 1, 8, 9, 14]))
    declaration(count, "Prefix q [] =", "q ≡ 0")
    declaration(count, "Prefix q (w ∷ xs) =", "(s : ℕ) × Prefix s xs × step s w q × (w ≢ 16)")
    declaration(count, "answer g (direct w) =", "g w")
    declaration(count, "answer g (sticky xs) =", "latched g xs")

    # History lists are newest first. Dropping the later words leaves the
    # entire observed prefix. After clear a one-word latch equals g(word).
    checks, sites, queries = [], [], []
    starts = [i for i, w in enumerate(trace) if w == 16]
    for i in sorted((*RAW, *STICKY)):
        word, alarm, sticky = capture[i - 1]
        if i in RAW:
            sites.append(f"direct (get_or trace {i - 1} 16)")
            expr = f"g {word}"
            observed = alarm
            prefix = [word]
        else:
            epoch = max(k for k, start in enumerate(starts) if start < i - 1)
            prefix = trace[starts[epoch] + 1 : i][::-1]
            segment = f"(trial {SEGMENTS[epoch]})"
            tail = len(epochs[epoch]) - len(prefix)
            if i == STICKY[0]:
                declaration(count, "low =", f"drop {tail} {segment}")
                sites.append("sticky low")
            else:
                sites.append(f"sticky (drop {tail} {segment})" if tail else "sticky " + segment)
            expr = f"latched g {prefix}" if len(prefix) > 1 else f"g {word}"
            observed = sticky
        checks.append(f"({expr} ≡ {str(bool(observed)).lower()})")
        queries.append((sum(1 << w for w in set(prefix)), observed))
    declaration(first, "Nine g =", " × ".join(checks))
    declaration(count, "readings =", "[" + ",".join(sites) + "]")
    return queries


def distinguish(states, queries):
    """Independent finite check against nine single-bit rivals and all 65,536 functions."""
    words = (2, 3, 10, 11, 0, 1, 8, 9, 14)
    target = 1 << 14
    rivals = [target] + [target ^ (1 << i) for i in words]
    todo = [(study.START, (0,) * len(rivals))]
    visited = set()
    exposed = set()
    while todo:
        s, old = todo.pop()
        if (s, old) in visited:
            continue
        visited.add((s, old))
        for w, _, t in states[s].values():
            after = tuple(bit | ((f >> w) & 1) for f, bit in zip(rivals, old, strict=True))
            changed = {i for i, b in zip(words, after[1:], strict=True) if b != after[0]}
            check(len(changed) <= 1, "One sticky reading detects two marked faults")
            exposed.update(changed)
            todo.append((t, after))
    check(exposed == set(words[4:]), "Unexpected direct-only rivals")
    fits = [f for f in range(1 << 16) if all(bool(f & m) == bit for m, bit in queries)]
    check(fits == [target], "Nine readings did not isolate the insertion alarm")
    return len(visited)


def audit(out, edges, study_dir=None):
    """Use fresh Icarus output, never HDL supplied by a stored trial."""
    states = study.graph(edges, "free")
    if study_dir is not None:
        trial = study_dir / "free-boolean"
        plant = json.loads((trial / "trial.json").read_bytes())["plant"]
        study.compare_graph(states, plant)
        report = json.loads((trial / "report.json").read_bytes())
        cfg = json.loads((study.AXIS / "project.json").read_bytes())
        check(
            report["alarm_family"] == "boolean"
            and report["assume"] == []
            and all(report[k] == cfg[k] for k in ("top", "reset", "event")),
            "Wrong trial project",
        )
        study.verify_drive(states, report, "boolean")
    capture = measure(out)
    theory = study.ROOT / "theory"
    queries = binding(
        edges,
        capture,
        (theory / "firsthit/Lib.antt").read_text(),
        (theory / "readcount/Lib.antt").read_text(),
    )
    n = distinguish(states, queries)
    print(
        f"Verified AXI quote with {len(capture)} clocks, {len(queries)} readings, {n} reachable rival states"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new Icarus work directory")
    parser.add_argument(
        "--study", type=Path, help="also compare the study's unrestricted Boolean bundle"
    )
    args = parser.parse_args()
    study.projects(args.out)
    audit(args.out, study.sample(args.out), args.study)
