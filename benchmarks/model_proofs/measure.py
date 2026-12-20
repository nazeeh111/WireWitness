"""Compare native split discovery and replay on fixed FPGA observation questions."""

import argparse
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wirewitness import proof
from wirewitness.common import canonical, digest
from wirewitness.spec import require


def frame(lines):
    return (f"771 {len(lines)}\n" + "".join(" ".join(map(str, row)) + "\n" for row in lines)).encode()


def invoke(args, label, lines, *, allow_fuel=False):
    """Isolate child resource accounting. Distinguish a limit from a rejected question."""
    raw = frame(lines)
    command = [sys.executable, "-I", "-S", HERE / "child.py", str(args.timeout), *args.checker]
    result = subprocess.run(command, input=raw, capture_output=True, check=True)
    prefix, answer = result.stdout.split(b"\n", 1)
    stats = json.loads(prefix)
    stats["request_sha256"] = digest(raw)
    stats["response_sha256"] = digest(answer)
    (args.out / (label + ".json")).write_bytes(canonical(stats))
    if allow_fuel and stats["exit"] == 1 and answer.split() == [b"FUEL"]:
        return None, stats
    if stats["exit"] or not answer.endswith(b"CLOSED\n"):
        raise ValueError(
            f"{label} received no verdict. Exit {stats['exit']}, {result.stderr[-240:]!r}"
        )
    tokens = map(int, answer.split()[:-1])
    trees = []
    for line in lines:
        count = line[6] if line[:3] == [0, 0, 513] else line[0]
        trees.append(proof.shape(tokens, count))
    require(next(tokens, None) is None, "Unexpected trailing proof words")
    return trees, stats


def details(header, tree, cap):
    if tree is None:
        return None
    require(proof.shape(iter(tree), header[6]) == tree, "Malformed direct tree")
    leaves = (len(tree) + 2) // 3
    require(2 * leaves - 1 <= cap, "Over-budget tree")
    replay = frame([[*header, 0, *tree]])
    return {
        "nodes": 2 * leaves - 1,
        "leaves": leaves,
        "frame_bytes": len(replay),
        "frame_sha256": digest(replay),
    }


def fixed(args, row, method, order):
    header = row["header"]
    require(sorted(order) == sorted(row["priority"]), "Changed support")
    request = [*header, 1, args.nodes, len(order), *order]
    trees, stats = invoke(args, row["name"] + "-" + method, [request], allow_fuel=True)
    tree = trees[0] if trees else None
    info = {
        "order": order,
        "discovery": stats,
        "status": "closed" if tree else "fuel_exhausted",
        "proof": details(header, tree, args.nodes),
    }
    return tree, info


def profile_order(tree, priority):
    """Give a fixed order hindsight access to the successful proposal."""
    if tree is None:
        return None, None
    tokens = iter(tree)
    levels = {}
    votes = dict.fromkeys(priority, 0)
    first = dict.fromkeys(priority, len(priority))

    path = set()

    def visit(depth):
        if not next(tokens):
            return
        i = next(tokens)
        require(i in votes and i not in path, "Repeated or unsupported proposed split")
        path.add(i)
        levels.setdefault(depth, set()).add(i)
        # Exact probability of reaching this split under independent fair
        # input bits, scaled by the same power of two for every variable.
        votes[i] += 1 << (len(priority) - depth)
        first[i] = min(first[i], depth)
        visit(depth + 1)
        visit(depth + 1)
        path.remove(i)

    visit(0)
    order = sorted(priority, key=lambda i: (-votes[i], first[i]))
    return order, all(len(s) == 1 for s in levels.values())


def discover(args, rows):
    """One discovery per distinct fixed order. Preserve every negative result."""
    direct = {"priority": {}, "frozen": {}, "hindsight": {}, "dynamic": {}}
    summaries = []
    for i, row in enumerate(rows):
        name = row["name"]
        header = row["header"]
        require(header[:3] == [0, 0, 513] and header[6] == row["model_inputs"], "Wrong model tags")
        require(digest(canonical(header)) == row["question_sha256"], "Different direct header")
        public = {
            k: v
            for k, v in row.items()
            if k
            not in ("priority", "root_order", "header", "advice", "separate_queries", "source_creator")
        }
        methods = [("priority", row["priority"]), ("frozen", row["root_order"])]
        if i % 2 and row["priority"] != row["root_order"]:
            methods.reverse()
        for method, order in methods:
            if method == "frozen" and order == row["priority"]:
                direct[method][name] = direct["priority"][name]
                public[method] = {"same_as": "priority"}
                continue
            tree, public[method] = fixed(args, row, method, order)
            direct[method][name] = tree
        tree = row["advice"]
        order, uniform = profile_order(tree, row["priority"])
        public["one_variable_per_depth"] = uniform
        if order is None:
            direct["hindsight"][name] = None
            public["hindsight"] = {"status": "no_profile", "proof": None}
        elif order in (row["priority"], row["root_order"]):
            other = "priority" if order == row["priority"] else "frozen"
            direct["hindsight"][name] = direct[other][name]
            public["hindsight"] = {"same_as": other}
        else:
            direct["hindsight"][name], public["hindsight"] = fixed(args, row, "hindsight", order)
        if uniform:
            require(direct["hindsight"][name] == tree, "Expected identical fixed-order tree")
        public["dynamic"] = {
            "status": "proposed" if tree else "no_proposal",
            "proof": details(header, tree, row["proposal_cap"]),
        }
        direct["dynamic"][name] = tree
        summaries.append(public)
        leaves = [(len(x[name]) + 2) // 3 if x[name] else None for x in direct.values()]
        print(name, "priority, frozen, hindsight, dynamic leaves", leaves, flush=True)
    return direct, summaries


def baseline(args, rows):
    """Keep the separate price check and detector miter, including local rewrites."""
    queries = [line for row in rows for line in row["separate_queries"]]
    trees, measurement = invoke(args, "separate-discovery", queries)
    replay = {}
    pos = 0
    for row in rows:
        run = []
        for line in row["separate_queries"]:
            tree = trees[pos]
            pos += 1
            if line[0] == 0:
                require(line[:2] == [0, 0] and 0 < line[2] <= 512 and tree == [0], "Expected bound")
                run.append((line, tree))
            else:
                require(line[-2:] == [1, args.nodes], "Different Boolean budget")
                run.append(([*line[:-2], 0, *tree], tree))
        if row["cost"]:
            price = run[row["joint_index"]][0]
            require(price == [0, 0, *row["header"][3 : len(price) + 1]], "Price model changed")
        name = row["name"]
        ordinary = frame([question for question, _ in run])
        require(
            digest(ordinary) == args.reference[name], f"{name} separate replay differs from placement"
        )
        replay[name] = run
    return replay, measurement


def batches(rows, direct, separate):
    """Use the same plan, samples, pairs and Boolean checks for each format."""
    groups = {
        "separate": [],
        "auto": [],
        "forced": [],
        "priority": [],
        "frozen": [],
        "hindsight": [],
        "dynamic": [],
    }
    unmatched = []
    matched = []
    for row in rows:
        name = row["name"]
        base = separate[name]
        index = row["joint_index"]
        groups["separate"].extend(base)
        entries = {}
        for method, trees in direct.items():
            if trees[name]:
                entries[method] = ([*row["header"], 0, *trees[name]], trees[name])
        chosen = "dynamic" if row["auto"]["called_proposer"] and row["advice"] else "priority"
        if row["auto"]["path"] == "optimum":
            require(chosen in entries, f"{name} automatic path did not close")
            groups["auto"].extend(
                base[:index] + [entries[chosen]] + base[index + int(row["cost"] > 0) :]
            )
        else:
            groups["auto"].extend(base)
        if "dynamic" in entries:
            groups["forced"].append(entries["dynamic"])
        if entries.keys() == direct.keys():
            matched.append(name)
            for method, pair in entries.items():
                groups[method].append(pair)
        else:
            unmatched.extend(pair for k, pair in entries.items() if k != "dynamic")
    require(matched and groups["forced"], "No common split-order cohort")
    if unmatched:
        groups["extra_static"] = unmatched
    return groups, matched


def replay(args, groups):
    """Check exact echoes on every run. Rotate the starting method within each comparison."""
    out = {}
    for name, batch in groups.items():
        raw = frame([line for line, _ in batch])
        (args.out / f"{name}.ww").write_bytes(raw)
        out[name] = {"questions": len(batch), "bytes": len(raw), "sha256": digest(raw), "trials": []}
    cohorts = [("separate", "auto"), ("priority", "frozen", "hindsight", "dynamic")]
    for rep in range(args.repeat):
        order = []
        if not rep:
            order = [name for name in ("forced", "extra_static") if name in groups]
        for cohort in cohorts:
            j = rep % len(cohort)
            order.extend(cohort[j:] + cohort[:j])
        for name in order:
            lines, expected = zip(*groups[name], strict=True)
            trees, stats = invoke(args, f"replay-{rep}-{name}", lines)
            require(stats.pop("request_sha256") == out[name]["sha256"], "Replay request changed")
            require(trees == list(expected), f"Different replay trees for {name}")
            out[name]["trials"].append(stats)
            print("replayed", rep, name, stats["cpu_ms"], stats["wall_ms"], flush=True)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inputs", type=Path, default=ROOT / "build" / "model-inputs")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "model-proof")
    p.add_argument("--repeat", type=int, default=4)
    p.add_argument("--timeout", type=int, default=1800)
    args = p.parse_args()
    kernel = proof.executable()
    if kernel is None or args.timeout < 1 or args.repeat < 1:
        p.error("Use a built checker, positive timeout and positive replay count")
    args.checker = [kernel]
    if runner := os.getenv("WIREWITNESS_RUNNER"):
        args.checker.insert(0, Path(runner).resolve())
    kernel_hash = digest(kernel.read_bytes())
    meta = json.loads((args.inputs / "inputs.json").read_bytes())
    args.nodes = meta["nodes"]
    require(
        meta["format"] == "wirewitness.model-inputs/1" and len(meta["files"]) == 10,
        "Expected 10 models",
    )
    raw = (ROOT / "benchmarks/results/placement.json").read_bytes()
    require(digest(raw) == meta["reference_sha256"], "Placement record changed")
    require(
        digest((HERE / "prepare.py").read_bytes()) == meta["prepare_sha256"], "Input driver changed"
    )
    args.reference = {
        row["name"]: row["artifacts_sha256"]["closed.ww"] for row in json.loads(raw)["rows"]
    }
    require(meta["files"].keys() == args.reference.keys(), "Unexpected model set")
    rows = []
    for name, expected in sorted(meta.pop("files").items()):
        require(name.isidentifier(), "Invalid model name")
        raw = (args.inputs / f"{name}.json").read_bytes()
        require(digest(raw) == expected, f"Changed prepared model {name}")
        rows.append(json.loads(raw))
        require(rows[-1]["name"] == name, "Model names disagree")
    require(len({r["source_creator"] for r in rows}) == 1, "Inputs came from different importers")
    args.out.mkdir(parents=True)
    direct, summaries = discover(args, rows)
    separate, lower = baseline(args, rows)
    groups, matched = batches(rows, direct, separate)
    timings = replay(args, groups)
    for summary in summaries:
        summary["separate_frame_sha256"] = args.reference[summary["name"]]
        if summary["dynamic"]["proof"]:
            summary["dynamic"]["status"] = "replayed"
    require(kernel_hash == digest(kernel.read_bytes()), "Checker changed during measurement")
    data = {
        "format": "wirewitness.model-proofs/1",
        "prepared": meta,
        "yosys": rows[0]["source_creator"],
        "kernel": kernel_hash,
        "platform": [platform.system(), platform.release(), platform.machine()],
        "python": platform.python_version(),
        "runner": bool(runner),
        "drivers": {name: digest((HERE / name).read_bytes()) for name in ("measure.py", "child.py")},
        "repeat": args.repeat,
        "timeout_s": args.timeout,
        "rows": summaries,
        "separate_discovery": lower,
        "matched": matched,
        "replays": timings,
    }
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")


if __name__ == "__main__":
    main()
