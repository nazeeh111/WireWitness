"""Keep each scheduled reference reading of the two-sink broadcaster."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("src", "benchmarks/trial", "tools")]
from retained import Receipts, compare, simulate, table_bits

from wirewitness.common import Error
from wirewitness.engine import Project, outside_evidence
from wirewitness.spec import load_project, require
from wirewitness.trial import Trial


def stage(folder):
    """Use the existing sfifo.v, unchanged, with the two new upstream inputs."""
    frozen = json.loads((HERE / "freeze.json").read_text())
    checked = {}
    for name, digest in frozen["sources"].items():
        source = ROOT / "integration/stream_fifo/sfifo.v" if name == "sfifo.v" else HERE / name
        data = source.read_bytes()
        require(hashlib.sha256(data).hexdigest() == digest, f"Changed input {name}")
        checked[name] = data
    outside_evidence(folder)
    folder.mkdir(parents=True, exist_ok=False)
    for name in ["project.json", *json.loads(checked["project.json"])["sources"]]:
        (folder / name).write_bytes(checked[name])


def oracle(c, folder, *, expanded=False):
    """Drive each reachable source along a shortest prefix and then apply all inputs."""
    start = c.start // 2
    paths = {start: []}
    todo = [start]
    for s in todo:
        for u, _, _, t, d in c.moves:
            if u == s and t not in paths:
                paths[t] = [*paths[s], d]
                todo.append(t)
    writes = []
    cases = [(s, d) for s in todo for d in range(8)]
    for s, d in cases:
        writes.extend([8, *paths[s], 16 + d])
    (folder / "stimulus.txt").write_text("".join(f"{i:05b}\n" for i in writes))
    files = json.loads((folder / "project.json").read_text())["sources"]
    subprocess.run(
        ["iverilog", "-g2012", "-s", "transitions", "-o", "run.vvp", *files, HERE / "transitions.sv"],
        cwd=folder,
        check=True,
        timeout=180,
    )
    lines = subprocess.check_output(["vvp", "run.vvp"], cwd=folder, timeout=180).splitlines()
    states, sampled = {}, {}
    for (s, d), line in zip(cases, lines, strict=True):
        tag, word, dest = map(int, line.split())
        require(states.setdefault(tag, s) == s, "Two states share one tag")
        sampled[s, d] = (word, dest)
    require(len(states) == len(paths), "Expected one tag per source")
    actual = {(s, w, int(w == 13), states[tag]) for (s, d), (w, tag) in sampled.items()}
    expected = {(s, w, y, t) for s, w, y, t, _ in c.moves}
    require(actual == expected, "Different RTL transition set")
    for s, w, _, t, d in c.moves:
        word, tag = sampled[s, d]
        require((word, states[tag]) == (w, t), "Wrong representative drive")
    if expanded:
        # A single transition triple may stand for several physical inputs.
        # The refinement miter must cover even the unlisted input choices.
        return {s: tag for tag, s in states.items()}, {
            key: (w, states[t]) for key, (w, t) in sampled.items()
        }
    return {"states": len(states), "all_inputs": len(cases), "unique_transitions": len(actual)}


def test_icarus(c, folder):
    summary = oracle(c, folder)
    wrapper = folder / "fanout_test.sv"
    original = wrapper.read_text()
    # This mutation must change the transition set, not merely fail compilation.
    wrapper.write_text(
        original.replace("M_AXIS_TREADY({ready1,ready0})", "M_AXIS_TREADY({ready0,ready1})")
    )
    try:
        oracle(c, folder)
    except Error as exc:
        require(str(exc) == "Different RTL transition set", "Wrong negative control")
    else:
        raise ValueError("Swapping the sink ready bits should fail")
    return summary


def study(native):
    with TemporaryDirectory(prefix="ww fanout ") as tmp:
        folder = Path(tmp) / "source"
        stage(folder)
        project = Project(*load_project(folder / "project.json"), port_aliases=True, seconds=240)
        t = Trial(project, keep_pins=True, limit=0, timeout=480)
        require(
            t.report()["inputs_lsb"] == ["ready0", "ready1", "send"]
            and t.report()["pins_lsb"] == ["ready0", "ready1", "valid0", "valid1"],
            "Changed probe order",
        )
        measured = test_icarus(t.c, folder)
    r = t.report()
    c = t.c
    receipts = Receipts(native)
    rows = []
    universe, columns = table_bits(c)
    for edge, signal, _, values in simulate(c, t.steps, columns):
        value = t.steps[edge - 1][signal]
        live = values if value else universe ^ values
        rows.extend(compare("fanout", c, t.steps, columns, [(edge, signal, value)], live, receipts))
    keys = (
        "states",
        "moves",
        "inputs_lsb",
        "pins_lsb",
        "legal_words",
        "alarm_words",
        "minimum_raw",
        "clocks",
        "clock_lower",
        "read_lower",
        "raw_edges",
        "sticky_edges",
        "post_rise_only",
    )
    return {
        "icarus": measured,
        "initial": {k: r[k] for k in keys},
        "comparisons": rows,
        "transcripts": receipts.report(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--stage", type=Path, help="copy the checked inputs to a fresh directory for ./ww"
    )
    mode.add_argument(
        "--native",
        action="store_true",
        help="replay follow-up isolation and clock certificates in Rattle",
    )
    args = parser.parse_args()
    if args.stage:
        stage(args.stage)
    else:
        print(json.dumps(study(args.native), sort_keys=True, indent=2))
