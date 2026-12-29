"""Exercise a new graph bound on imported RTL and replay the original 0.11 checks separately."""

import json
import subprocess
from pathlib import Path

from burst import bounds, build, propose
from seeds import distinct_bound

from wirewitness import proof, trial, trial_readings, trial_separation
from wirewitness.common import Budget, digest
from wirewitness.engine import Project
from wirewitness.hardware import probe_map
from wirewitness.spec import load_project
from wirewitness.trial_model import Campaign

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "burst.json"


def main():
    budget = Budget(300)
    project = Project(*load_project(SOURCE), port_aliases=True)
    base = project.fresh()
    source = trial._source(base, None, True, budget)
    d = source.detector
    source.detector = trial._Connector(d.graph, d.root, d.method)
    pins = [t["net"] for t in probe_map(source.w, source.detector)]
    plant, _, moves = trial._table(base, pins, None, budget)
    graph = Campaign(len(pins), plant.initial, moves, "boolean")
    print(
        "Imported",
        len(graph.table),
        "words",
        len(graph.nodes),
        "nodes",
        len(moves),
        "arcs",
        flush=True,
    )
    assert len(graph.table) == 33 and not graph.missing
    cert = propose(graph)
    clocks, reads = bounds(graph, cert)
    assert (clocks, reads) == (44, 12)
    path = build(graph, cert, return_path=True)
    assert path
    steps = graph.play(path)
    plan = {
        "prices": [1] * len(graph.table) + [0],
        "credit": [0] * len(graph.nodes),
        "weight": 0,
        "path": path,
        "raw_cover": [],
        "allowance": 0,
        "corrections": [],
    }
    record = {
        "keep_pins": True,
        "separation": trial_separation.choose(graph),
        "readings": trial_readings.propose(graph, steps, budget),
        "format": trial.FORMAT,
        "family": "boolean",
        "projected": True,
        "origin": source.record,
        "plant": plant.record,
        "plan": plan,
    }
    x = trial.Trial(project, record=record, timeout=300)
    assert x.c.moves == graph.moves and x.c.table == graph.table
    assert len(x.steps) == clocks and len(x.examples) == reads and not x.raw
    x.certify(timeout=300)
    x.validate(240)
    root = Path("build/burst-evidence")
    x.save(root)
    check = trial.Trial.replay(project, root, 300)
    assert check.files() == x.files()
    # This question is a supplement to the older report, not part of it.
    extra = distinct_bound(check.c, cert, reads, clocks)
    questions = [*check.problems, extra]
    trees = proof.check(questions, prefix=list(check.trees), timeout=300)
    assert trees[-1] == [0] and trees.replay_hash
    data = proof.frame(questions, trees)
    answer = json.loads(
        subprocess.check_output(
            ["./ww", "trial", str(SOURCE), "--replay", str(root), "--json", "--timeout", "300"],
            timeout=360,
        )
    )
    assert answer["eda"]["alternative_rejected"]
    print("Unmodified trial replay and all-sample EDA passed", flush=True)
    summary = {
        "supplemental_clocks": clocks,
        "supplemental_reads": reads,
        "old_lower": [answer["clock_lower"], answer["read_lower"]],
        "clock_count": len(x.steps),
        "raw_edges": x.raw,
        "sticky_edges": x.read,
        "trial_questions": len(x.problems),
        "supplement_gates": len(extra.gates),
        "replayed_bytes": len(data),
        "transcript": digest(data),
        "kernel": trees.kernel_hash,
        "replay": trees.replay_hash,
        "design_bits": answer["design_bits"],
        "states": answer["states"],
        "moves": answer["moves"],
        "file_hashes": {k: digest(v) for k, v in check.files().items()},
    }
    Path("build/burst.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(summary)


if __name__ == "__main__":
    main()
