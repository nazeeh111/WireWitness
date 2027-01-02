"""Exact tradeoff between one recorded path and worst-case measurement cost.

One additional question suffices to price a particular path. Keep it false
on every real row. Add one opponent that copies the nominated answers,
reverses the event and alone sets the new bit. See theory/priority.
"""

from __future__ import annotations

from copy import deepcopy

from . import adaptive, cuts
from .common import Budget, Limit, canonical
from .diagnosis import guide
from .engine import read_files, read_record, verify_artifacts
from .logic import bit
from .obligations import Network, equivalence, select_cut
from .recorded import RecordedResolution, identity, mapping
from .resolution import check_rows
from .solver import Oracle
from .spec import require

FORMAT = "wirewitness.priority/1"


def augmented(rows):
    """Row zero is the incident. Keep indices stable as new witnesses arrive."""
    first = rows[0]
    return [
        {"bits": first["bits"] + "1", "event": not first["event"]},
        *({"bits": r["bits"] + "0", "event": r["event"]} for r in rows),
    ]


def specialize(tree, n):
    """All real rows answer zero. The synthetic question is never issued."""
    if type(tree) is bool:
        return tree
    k, lo, hi = tree
    if k == n:
        return specialize(lo, n)
    return [k, specialize(lo, n), specialize(hi, n)]


def follow(tree, word):
    path = []
    while type(tree) is list:
        q = tree[0]
        answer = int(word[q])
        path.append([q, answer])
        tree = tree[answer + 1]
    return path, tree


def tradeoffs(n, worst, initial, path_cost, solve):
    """For each worst-case cap, try to shorten the incumbent by one.

    If the incumbent costs c on the recording, a price of cap+1-c makes
    the two goals equivalent to ordinary minimax at cap. Success improves
    c strictly. Failure closes an entire rectangle of cheaper policies.
    Only the last exclusion before each improvement needs to survive.
    """
    tree, cost = initial, path_cost
    steps = []
    for cap in range(worst, n + 1):
        while True:
            offset = cap + 1 - cost
            lower, candidate, spent, nodes = solve(offset)
            if lower > cap:
                require(lower == cap + 1, "Inconsistent priority bound")
                break
            require(0 < spent < cost, "Expected a strict improvement on the recorded path")
            tree, cost = candidate, spent
        point = (cost, tree, nodes)
        if steps and steps[-1][0] == cost:
            steps[-1] = point
        else:
            steps.append(point)
    return steps


def discover(w, base, worst, word, budget):
    taps = [a.taps[0] for a in w.actions]
    refs = {tap.key: tap.ref for tap in taps}
    n = len(taps)
    rows, seen = [], set()

    def add(model):
        values = w.graph.evaluate(model)
        bits = "".join(str(int(bit(values, tap.ref))) for tap in taps)
        if bits in seen:
            return False
        if len(rows) >= adaptive.MAX_RUNS:
            raise Limit("Priority witness limit reached. Offer fewer readings.")
        rows.append({"bits": bits, "run": model, "event": bit(values, w.event)})
        seen.add(bits)
        return True

    with Oracle(w.graph, budget) as sat:
        answers = [t.ref if b == "1" else -t.ref for t, b in zip(taps, word, strict=True)]
        require(sat.sat([w.legal, *answers]), "No legal execution fits these extra readings")
        add(sat.model())
        for row in base["rows"]:
            add(row["run"])

        def solve(offset):
            while True:
                budget.remaining()
                extended, nodes = adaptive.minimax(augmented(rows), [1] * n + [offset], budget)
                tree = specialize(extended, n)
                detector, price = adaptive.detector(w, tree)
                wrong = w.graph.xor(w.event, detector.composed(w.graph, refs))
                if sat.sat([w.legal, wrong]):
                    require(add(sat.model()), "Priority policy contradicts a previous example")
                    continue
                spent = len(follow(tree, word)[0])
                require(nodes[-1]["bound"] == max(price, spent + offset), "Priority transfer mismatch")
                return nodes[-1]["bound"], tree, spent, nodes

        initial = base["tree"]
        steps = tradeoffs(n, worst, initial, len(follow(initial, word)[0]), solve)

    points = []
    for _, tree, nodes in steps:
        detector, _ = adaptive.detector(w, tree)
        depth = select_cut(w, detector, budget)
        query = equivalence(w, detector, depth)
        points.append(
            {
                "tree": tree,
                "adversary": nodes,
                "cut": depth,
                "rewrites": cuts.suggest(query) if query.seeds.count(2) > 8 else [],
            }
        )
    return {"format": FORMAT, "rows": rows, "points": points}


def check(w, worst, word, event, record, budget=None):
    """Recompute both costs and derive each adversary price from its neighbors.

    No solver is needed here. Rattle checks the real rows and every complete
    policy on the original window. The host checks the finite adversary DAG.
    """
    n = len(w.actions)
    require(
        isinstance(record, dict)
        and set(record) == {"format", "rows", "points"}
        and record["format"] == FORMAT
        and isinstance(record["points"], list)
        and 1 <= len(record["points"]) <= n
        and all(a.cost == 1 for a in w.actions),
        "Invalid recorded policy frontier",
    )
    rows = record["rows"]
    summaries, problems = [], []
    for i, p in enumerate(record["points"]):
        require(
            isinstance(p, dict) and set(p) == {"tree", "adversary", "cut", "rewrites"},
            "Invalid priority proof entry",
        )
        detector, upper = adaptive.detector(w, p["tree"])
        witnesses = check_rows(w, rows, p["tree"])
        if not i:
            require(rows[0]["bits"] == word and rows[0]["event"] is event, "Wrong priority incident")
            problems.extend(witnesses)
        path, answer = follow(p["tree"], word)
        require(answer is event and 0 < len(path) <= upper <= n, "Policy contradicts the incident")
        if not i:
            require(upper == worst, "Frontier misses the optimal worst cost")
        else:
            before = summaries[-1]
            require(
                before["worst"] < upper and before["spent"] > len(path), "Dominated priority policy"
            )
        query = equivalence(w, detector, p["cut"])
        query.label = f"Recorded policy {i + 1} is exact for every compatible execution"
        problems.extend(cuts.expand(query, p["rewrites"], Network))
        summaries.append({"worst": upper, "spent": len(path), "path": path, "tree": p["tree"]})

    # A policy never needs to repeat a reading. For the last entry,
    # excluding every tree up to n therefore closes the unlimited case.
    table = augmented(rows)
    for i, (point, entry) in enumerate(zip(summaries, record["points"], strict=True)):
        bound = summaries[i + 1]["worst"] if i + 1 < len(summaries) else n + 1
        price = bound - point["spent"]
        adaptive.check_adversary(table, [1] * n + [price], entry["adversary"], bound)
        point.update(through=bound - 1, offset=price, lower_nodes=len(entry["adversary"]))
    if budget is not None:
        guide(problems, budget)
    return summaries, problems


class IncidentFrontier(RecordedResolution):
    """A retrospective comparison. Keep the original blind policy and path."""

    def __init__(self, project, data, settings, available, *, timeout=120, evidence=None):
        previous = None
        if evidence is not None:
            previous, certificate = evidence
            require(
                isinstance(previous, tuple) and len(previous) == 2 and isinstance(certificate, dict),
                "Missing recorded frontier evidence",
            )
        super().__init__(project, data, settings, available, timeout=timeout, evidence=previous)
        require(
            self.whole.status != "inconsistent" and self.worst is not None,
            "A frontier needs compatible readings and a policy. Omit --frontier for diagnosis.",
        )
        self.binding["priority"] = FORMAT
        event = self.whole.status == "failure"
        if not self.worst:
            certificate0 = {"format": FORMAT, "constant": True}
            if evidence is not None:
                require(
                    canonical(certificate) == canonical(certificate0),
                    "Unexpected constant policy evidence",
                )
            self.priority = certificate0
            self.points = [
                {"worst": 0, "spent": 0, "through": len(self.menu), "path": [], "tree": event}
            ]
            return
        budget = None
        if evidence is None:
            budget = Budget(timeout)
            certificate = discover(self.w, self._record["adaptive"], self.worst, self.word, budget)
        self.priority = deepcopy(certificate)
        self.points, questions = check(self.w, self.worst, self.word, event, self.priority, budget)
        self.problems.extend(questions)

    def report(self):
        return {**super().report(), "frontier": deepcopy(self.points)}

    def files(self, *, legacy_vcd=False):
        return {**super().files(legacy_vcd=legacy_vcd), "priority.json": canonical(self.priority)}

    @classmethod
    def replay(cls, project, data, settings, available, directory, timeout=120):
        binding = identity(project, data, settings, mapping(available))
        files = read_files(directory, {**binding, "priority": FORMAT})
        pair = read_record(files, "resolution.json"), read_record(files, "recording.json")
        out = cls(
            project,
            data,
            settings,
            available,
            timeout=timeout,
            evidence=(pair, read_record(files, "priority.json")),
        )
        verify_artifacts(out, files, timeout)
        return out
