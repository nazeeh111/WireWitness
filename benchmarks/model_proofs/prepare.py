"""Import each pinned RTL source and discover each placement and detector once."""

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from run import ROOT, obtain

from wirewitness import proof, proposal
from wirewitness.common import Budget, canonical, digest, tool
from wirewitness.engine import Project
from wirewitness.obligations import FORMAT, LEGACY
from wirewitness.optimum import Optimum
from wirewitness.spec import require


def root_order(network, order):
    """Freeze the initial fan-in votes instead of updating them after each split."""
    n, gates, roots = network
    unknown = 2
    values = [0, 1] + [unknown] * (n - 2)
    for a, b in gates:
        x, y = values[a], values[b]
        values.append(1 if 0 in (x, y) else (0 if x == y == 1 else unknown))
    weights = [0] * len(values)
    for wire in roots:
        if values[wire] == unknown:
            weights[wire] += 1 << 32
    for i in reversed(range(len(gates))):
        a, b = gates[i]
        vote = weights[n + i]
        if not vote:
            continue
        if a == b or values[b] == 1:
            weights[a] += vote
        elif values[a] == 1:
            weights[b] += vote
        else:
            weights[a] += vote // 2
            weights[b] += vote // 2
    return sorted(order, key=weights.__getitem__, reverse=True)


def build(name, source, baseline, args):
    cfg = json.loads((HERE.parent / "cases" / f"{name}.json").read_bytes())
    rtl = obtain(source, args.cache)
    project = Project(cfg, {cfg["sources"][0]: rtl}, seconds=args.timeout)
    require(project.binding == baseline["binding"], f"{name} differs from the recorded model")
    budget = Budget(seconds=args.timeout, max_leaves=args.nodes)
    original = proposal.propose
    calls = []

    def observe(network, order, budget, width):
        # Time the original function, preserving its arguments and return value.
        start, cpu = time.monotonic_ns(), time.process_time_ns()
        tree = original(network, order, budget, width)
        calls.append((tree, time.process_time_ns() - cpu, time.monotonic_ns() - start))
        return tree

    with patch.object(proposal, "propose", observe):
        auto = project.search(budget)
    used = bool(calls)
    require(auto.cost == baseline["cost"], "Changed optimum")
    require(auto.status == baseline["status"], "Changed status")
    selected = auto.record["selected"]
    require([project.window.actions[i].name for i in selected] == baseline["selected"], "Changed plan")
    # Hold the plan, witnesses, payment, detector, cut and rewrites fixed.
    shared = {k: v for k, v in auto.record.items() if k not in ("format", "full_model")}
    forced = project.fresh().reconstruct({**shared, "format": FORMAT, "full_model": True})
    separate = project.fresh().reconstruct({**shared, "format": LEGACY})
    require(auto.cost == forced.cost == separate.cost, "Prices disagree")
    (index,) = (i for i, p in enumerate(forced.problems) if isinstance(p, Optimum))
    joint = forced.problems[index]
    require(joint.advice is None, "Reconstruction invoked split search")
    width = len(joint.model.inputs) + len(joint.model.gates) + len(joint.detector)
    width += len(joint.model.observed) + sum(
        len(group) for group, flag in zip(joint.model.groups, joint.selected, strict=True) if flag
    )
    network = proposal.combined(joint.model, joint.selected, joint.detector, joint.root)
    if not used:
        # Very small supports go directly to native discovery in automatic mode.
        observe(network, joint.order, budget, width)
    ((tree, cpu, wall),) = calls
    frozen = root_order(network, joint.order)
    require(not tree or not tree[0] or tree[1] == frozen[0], "Initial fan-in scores disagree")

    def headers(result):
        return [p.header() for p in result.problems]

    direct = headers(forced)
    legacy = headers(separate)
    counterpart = [joint.model.header()] if auto.cost else []
    require(legacy == direct[:index] + counterpart + direct[index + 1 :], "Changed shared obligations")
    expected = direct if auto.certificate_path == "optimum" else legacy
    require(headers(auto) == expected, "Unexpected automatic path")
    if used and tree:
        require(auto.problems[index].advice == tree, "Advice not retained")
    # All ordinary Boolean questions get the same cap. Numeric checks have no discovery.
    frame = [proof.words(p, limit=args.nodes) for p in separate.problems]
    require(joint.header()[:3] == [0, 0, 513], "Expected direct detector protocol")
    return {
        "name": name,
        "binding": project.binding,
        "conditions": {
            key: cfg.get(key) for key in ("clock", "reset", "start", "history", "delay", "assume")
        },
        "source_creator": project.design.get("creator"),
        "status": auto.status,
        "cost": auto.cost,
        "selected": selected,
        "record_sha256": digest(canonical(shared)),
        "joint_index": index,
        "auto": {
            "path": auto.certificate_path,
            "called_proposer": used,
            "full_model_flag": auto.record.get("full_model", False),
        },
        "separate_path": separate.certificate_path,
        "proposal_cpu_ns": cpu,
        "proposal_wall_ns": wall,
        "width": width,
        "proposal_cap": min(args.nodes, 32767, 8000000 // width),
        "support": len(joint.order),
        "model_inputs": len(joint.model.inputs),
        "model_gates": len(joint.model.gates),
        "detector_gates": len(joint.detector),
        "question_sha256": joint.summary()["sha256"],
        "header": joint.header(),
        "priority": joint.order,
        "root_order": frozen,
        "advice": tree,
        "separate_queries": frame,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "model-inputs")
    p.add_argument("--nodes", type=int, default=32767)
    p.add_argument("--timeout", type=int, default=1800)
    args = p.parse_args()
    if not 1 <= args.nodes <= 32767 or args.timeout <= 0:
        p.error("Choose 1 to 32767 nodes and a positive timeout")
    args.out.mkdir(parents=True)
    raw = HERE.parent / "results" / "placement.json"
    baseline = {r["name"]: r for r in json.loads(raw.read_bytes())["rows"]}
    sources = json.loads((HERE.parent / "sources.json").read_bytes())
    require(len(sources) == 10 and sources.keys() == baseline.keys(), "Changed benchmark suite")
    metadata = {
        "format": "wirewitness.model-inputs/1",
        "nodes": args.nodes,
        "timeout_s": args.timeout,
        "full_format": FORMAT,
        "separate_format": LEGACY,
        "python": platform.python_version(),
        "platform": [platform.system(), platform.release(), platform.machine()],
        "z3": subprocess.check_output([tool("z3"), "-version"], text=True).strip(),
        "prepare_sha256": digest(Path(__file__).read_bytes()),
        "reference_sha256": digest(raw.read_bytes()),
        "compiler_sha256": digest(
            canonical(
                {p.name: digest(p.read_bytes()) for p in (ROOT / "src/wirewitness").glob("*.py")}
            )
        ),
        "modules": {
            name: digest((ROOT / f"src/wirewitness/{name}.py").read_bytes())
            for name in ("proposal", "optimum", "proof", "obligations", "model_claim", "engine")
        },
        "files": {},
    }
    for name in sorted(sources):
        print("Preparing", name, flush=True)
        row = build(name, sources[name], baseline[name], args)
        data = canonical(row)
        metadata["files"][name] = digest(data)
        (args.out / f"{name}.json").write_bytes(data)
        print(
            row["auto"],
            "advice leaves",
            (len(row["advice"]) + 2) // 3 if row["advice"] else None,
            flush=True,
        )
    (args.out / "inputs.json").write_bytes(canonical(metadata))


if __name__ == "__main__":
    main()
