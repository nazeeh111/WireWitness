"""Check the recorded question and frame bindings, then print the result tables."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(data, folder):
    require(data["format"] == "wirewitness.model-proofs/1", "Wrong report format")
    for file, digest in {**data["drivers"], "prepare.py": data["prepared"]["prepare_sha256"]}.items():
        require(sha((HERE / file).read_bytes()) == digest, f"Different driver {file}")
    baseline = (HERE.parent / "results/placement.json").read_bytes()
    require(sha(baseline) == data["prepared"]["reference_sha256"], "Different placement results")
    reference = {r["name"]: r for r in json.loads(baseline)["rows"]}
    names, matched = [], []
    for row in data["rows"]:
        name = row["name"]
        names.append(name)
        previous = reference[name]
        require(row["binding"] == previous["binding"] and row["cost"] == previous["cost"], name)
        require(row["separate_frame_sha256"] == previous["artifacts_sha256"]["closed.ww"], name)
        if "same_as" in row["frozen"]:
            require(row["frozen"]["same_as"] == "priority", name)
            row["frozen"] = row["priority"]
        if "same_as" in row["hindsight"]:
            other = row["hindsight"]["same_as"]
            require(other in ("priority", "frozen"), name)
            row["hindsight"] = row[other]
        if row["one_variable_per_depth"]:
            require(row["hindsight"]["proof"] == row["dynamic"]["proof"], name)
        if all(row[m]["proof"] for m in ("priority", "frozen", "hindsight", "dynamic")):
            matched.append(name)
        require(sorted(row["frozen"]["order"]) == sorted(row["priority"]["order"]), name)
        for method in ("priority", "frozen", "hindsight", "dynamic"):
            metric = row[method]
            if method != "dynamic" and metric["status"] != "no_profile":
                require(metric["discovery"]["exit"] == int(metric["proof"] is None), name)
            if metric["proof"]:
                tree = metric["proof"]
                cap = row["proposal_cap"] if method == "dynamic" else data["prepared"]["nodes"]
                require(tree["nodes"] == 2 * tree["leaves"] - 1 <= cap, name)
    require(len(names) == len(reference) == 10 and set(names) == reference.keys(), "Model set")
    require(matched == data["matched"], "Wrong comparison cohort")
    for name, batch in data["replays"].items():
        count = 1 if name in ("forced", "extra_static") else data["repeat"]
        require(len(batch["trials"]) == count and all(t["exit"] == 0 for t in batch["trials"]), name)
        require(len({t["response_sha256"] for t in batch["trials"]}) == 1, name)
        if name in ("priority", "frozen", "hindsight", "dynamic"):
            require(batch["questions"] == len(matched), name)
        file = folder / (name + ".ww")
        if file.exists() or name == "forced":
            raw = file.read_bytes()
            require(len(raw) == batch["bytes"] and sha(raw) == batch["sha256"], name)

    # Recover the common header from each supplied tree independently of
    # its recorded split choices. Hash the same question bytes as Optimum.
    lines = (folder / "forced.ww").read_bytes().splitlines()
    accepted = [r for r in data["rows"] if r["dynamic"]["proof"]]
    require(lines[0] == f"771 {len(accepted)}".encode(), "Incorrect batch length")
    for line, row in zip(lines[1:], accepted, strict=True):
        tree = row["dynamic"]["proof"]
        words = list(map(int, line.split()))
        boundary = len(words) - (3 * tree["leaves"] - 2) - 1
        require(words[:3] == [0, 0, 513] and words[boundary] == 0, "Expected direct replay")
        require(
            words[5] == row["cost"] and words[6] == row["model_inputs"], "Model size or price differs"
        )
        for method in ("priority", "frozen", "hindsight"):
            result = row[method]
            order = result["order"]
            require(len(set(order)) == len(order) == row["support"], "Unexpected support")
            require(sorted(order) == sorted(row["priority"]["order"]), "Different support")
            query = [*words[:boundary], 1, data["prepared"]["nodes"], len(order), *order]
            request = b"771 1\n" + " ".join(map(str, query)).encode() + b"\n"
            require(sha(request) == result["discovery"]["request_sha256"], "Different static question")
            if not result["proof"]:
                require(
                    result["status"] == "fuel_exhausted"
                    and result["discovery"]["response_sha256"] == sha(b"FUEL\n"),
                    "Missing native limit",
                )

        encoded = (json.dumps(words[:boundary], separators=(",", ":")) + "\n").encode()
        require(sha(encoded) == row["question_sha256"], "Different direct question")
        require(sha(b"771 1\n" + line + b"\n") == tree["frame_sha256"], "Different tree")


def summary(data):
    rows = data["rows"]
    yield "# Direct certificate measurements"
    yield ""
    yield f"Checker `{data['kernel']}`"
    yield ""
    yield f"Search limit {data['prepared']['nodes']:,} nodes per question. The cap column includes the proposal work limit. Figures in the four split columns are leaves. A dash indicates no accepted tree."
    yield ""
    yield "| Contract | Support | Proposal cap | Priority | Frozen | Hindsight | Dynamic | Automatic split |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |"
    for r in rows:
        split = "separate"
        if r["auto"]["path"] == "optimum":
            split = "dynamic" if r["auto"]["called_proposer"] and r["dynamic"]["proof"] else "priority"
        counts = [
            f"{r[k]['proof']['leaves']:,}" if r[k]["proof"] else "—"
            for k in ("priority", "frozen", "hindsight", "dynamic")
        ]
        yield f"| `{r['name']}` | {r['support']} | {r['proposal_cap']:,} | {' | '.join(counts)} | {split} |"
    yield ""
    yield "## Coverage and replay"
    yield ""
    counts = [
        sum(bool(row[k]["proof"]) for row in rows)
        for k in ("priority", "frozen", "hindsight", "dynamic")
    ]
    advice = sum(row["auto"]["called_proposer"] for row in rows)
    accepted = sum(row["auto"]["path"] == "optimum" for row in rows)
    yield f"Closed direct questions out of ten were {counts[0]} with priority, {counts[1]} with frozen votes, {counts[2]} with hindsight and {counts[3]} with dynamic votes. Automatic preparation requested advice on {advice} contracts. It included and replayed the direct question on {accepted}."

    yield ""
    yield "The four fixed-cohort rows contain " + ", ".join(f"`{n}`" for n in data["matched"]) + "."
    yield ""
    yield "| Batch | Questions | Bytes | Trials | Median CPU ms | Median wall ms | Peak child MiB |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"
    for name, item in data["replays"].items():
        trials = item["trials"]
        cpu, wall = [median(t[k] for t in trials) for k in ("cpu_ms", "wall_ms")]
        rss = max(t.get("maxrss_bytes", 0) for t in trials)
        peak = f"{rss / 2**20:,.1f}" if rss else "—"
        yield f"| `{name}` | {item['questions']} | {item['bytes']:,} | {len(trials)} | {cpu:,.2f} | {wall:,.2f} | {peak} |"
    yield ""
    yield "See the [protocol](README.md) for the contents of each batch and [raw observations](results.json) for individual timings. Only compare rows with the same models and scope."


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path, nargs="?", default=HERE)
    p.add_argument("--out", type=Path, help="new Markdown file")
    args = p.parse_args()
    data = json.loads((args.folder / "results.json").read_bytes())
    check(data, args.folder)
    text = "\n".join(summary(data)) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as f:
            f.write(text)
    print(text, end="")


if __name__ == "__main__":
    main()
