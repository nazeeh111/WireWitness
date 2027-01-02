"""Compare fixed and adaptive measurements of the same partly observed run."""

from __future__ import annotations

import copy
import re

from . import adaptive, cuts, proof, reach
from .capture import sample
from .common import Budget, canonical, digest
from .diagnosis import guide, witness
from .engine import read_files, read_record, verify_artifacts, write_files
from .model_claim import observation_model
from .obligations import Network, equivalence, materialize, prepare, select_cut
from .rtl import guarded_read
from .search import find_plan
from .spec import NET, integer, require
from .synthesis import synthesize
from .traces import runs, vcd
from .window import Action, Tap

FORMAT = "wirewitness.resolution/1"
MAX_READS = 32


def parse_menu(values):
    """Cycle is absolute within the retained window. Action order is significant."""
    require(
        isinstance(values, list) and 1 <= len(values) <= MAX_READS,
        f"Offer 1 to {MAX_READS} readings as BIT@CYCLE=PRICE",
    )
    menu = []
    for value in values:
        match = isinstance(value, str) and re.fullmatch(rf"({NET})@(\d{{1,3}})=(\d{{1,10}})", value)
        require(match, "Expected a priced reading such as take@9=1")
        menu.append((match[1], int(match[2]), integer(int(match[3]), "reading price", 1)))
    return menu


def condition(w, capture, menu):
    """Only known VCD facts restrict the two copies. X/Z never become free probes."""
    narrowed = copy.copy(w)
    narrowed.legal = w.graph.all([w.legal, *(f.literal() for f in capture.facts)])
    narrowed.observed = []
    narrowed.actions = []
    seen = set()
    for i, (name, cycle, price) in enumerate(menu):
        integer(cycle, "cycle", 0, w.spec.last)
        values = w.circuit.expand([name])
        require(len(values) == 1, f"Select a single bit of {name}")
        label, wire = values[0]
        require(wire not in (w.circuit.clk, w.circuit.rst), "Do not offer clock or reset as a reading")
        require((wire, cycle) not in seen, f"Repeated or aliased reading {name}@{cycle}")
        seen.add((wire, cycle))
        age = w.spec.last - cycle
        tap = Tap(label, wire, age, guarded_read(w.circuit, wire, cycle))
        narrowed.actions.append(Action(i, f"{name}@{cycle}", age, price, [tap]))
    narrowed.all_taps = narrowed.bought(range(len(menu)))
    return narrowed


def propose(w, budget):
    plan = find_plan(w, budget)
    d = synthesize(w, plan, budget)
    static, _, cost, problems = prepare(w, plan, d, budget)
    if cost is None:
        return static, None, cost, problems
    tree, rows, nodes = adaptive.learn(w, static, budget)
    policy, _ = adaptive.detector(w, tree)
    depth = select_cut(w, policy, budget)
    query = equivalence(w, policy, depth)
    advice = {
        "tree": tree,
        "rows": rows,
        "adversary": nodes,
        "cut": depth,
        "rewrites": cuts.suggest(query) if query.seeds.count(2) > 8 else [],
    }
    return static, advice, cost, problems


def check_rows(w, rows, tree):
    """Every path shown to the user must also have a real compatible example."""
    require(isinstance(rows, list) and 1 <= len(rows) <= adaptive.MAX_RUNS, "Invalid adaptive samples")
    problems = []
    seen, reached = set(), set()
    for i, row in enumerate(rows):
        require(
            isinstance(row, dict)
            and set(row) == {"run", "event", "bits"}
            and type(row["event"]) is bool
            and isinstance(row["bits"], str)
            and len(row["bits"]) == len(w.actions)
            and set(row["bits"]) <= {"0", "1"}
            and row["bits"] not in seen,
            "Invalid or duplicate adaptive sample",
        )
        word = row["bits"]
        seen.add(word)
        terms = [w.legal, w.event if row["event"] else -w.event]
        for c, action in zip(word, w.actions, strict=True):
            ref = action.taps[0].ref
            terms.append(ref if c == "1" else -ref)
        problems.append(witness(w, terms, row["run"], f"Adaptive sample {i + 1}"))
        path = 1
        cursor = tree
        while type(cursor) is list:
            answer = int(word[cursor[0]])
            cursor = cursor[1 + answer]
            path = 2 * path + answer
        require(cursor == row["event"], "Policy misclassifies a witness")
        reached.add(path)

    def visit(node, path):
        if type(node) is bool:
            require(path in reached, "Decision leaf has no compatible example")
        else:
            visit(node[1], path * 2)
            visit(node[2], path * 2 + 1)

    visit(tree, 1)
    return problems


def check_policy(w, fixed, problems, advice):
    if fixed is None:
        require(advice is None, "A surviving collision rules out an adaptive solution too")
        return fixed, None, problems
    require(
        isinstance(advice, dict) and set(advice) == {"tree", "rows", "adversary", "cut", "rewrites"},
        "Missing or malformed decision tree",
    )
    tree = advice["tree"]
    policy, worst = adaptive.detector(w, tree)
    require(worst <= fixed, "Adaptive policy is worse than a fixed solution")
    problems.extend(check_rows(w, advice["rows"], tree))
    adaptive.check_adversary(advice["rows"], [a.cost for a in w.actions], advice["adversary"], worst)
    query = equivalence(w, policy, advice["cut"])
    query.label = "Every compatible execution reaches the correct decision"
    problems.extend(cuts.expand(query, advice["rewrites"], Network))
    return fixed, worst, problems


class Resolution:
    def __init__(self, project, data, settings, offers, *, timeout=120, record=None):
        self.project = project = project.fresh()
        self.menu = tuple(parse_menu(offers))
        self.binding = {
            **project.binding,
            "capture": digest(data),
            "readings": digest(canonical(self.menu)),
            "sampling": digest(canonical(settings)),
        }
        self.capture = sample(project.window, data, copy.deepcopy(settings))
        self.w = w = condition(project.window, self.capture, self.menu)
        search = record is None
        if search:
            budget = Budget(timeout)
            static, advice, fixed, problems = propose(w, budget)
            record = {"format": FORMAT, "fixed": static, "adaptive": advice}
        require(
            isinstance(record, dict)
            and set(record) == {"format", "fixed", "adaptive"}
            and record["format"] == FORMAT,
            "Unsupported resolution format",
        )
        self._record = copy.deepcopy(record)
        # prepare already materialized the fixed questions. Keep its branch
        # suggestions, which are absent from the search-independent record.
        if not search:
            _, fixed, problems = materialize(w, record["fixed"])
        self.fixed, self.worst, self.problems = check_policy(w, fixed, problems, record["adaptive"])
        from .writes import attach

        self.writes = attach(w.circuit, self.problems)
        if search:
            guide(self.problems, budget)
        self.trees = None

    @property
    def record(self):
        # Clients edit copies, never the decision tree that was checked.
        return copy.deepcopy(self._record)

    def certify(self, timeout=120, trees=None):
        self.trees = proof.check(self.problems, trees, timeout=timeout)

    def follow(self, answers=""):
        """Consume a prefix in question order, never using unmapped VCD bits."""
        require(isinstance(answers, str) and not set(answers) - {"0", "1"}, "Answers must be bits")
        advice = self._record["adaptive"]
        require(advice is not None or not answers, "Even every reading leaves an ambiguity")
        if advice is None:
            return {"status": "hidden", "spent": 0}
        tree = advice["tree"]
        spent = 0
        path = []
        for b in answers:
            require(type(tree) is list, "Extra answer after the outcome was determined")
            q = tree[0]
            path.append([q, int(b)])
            spent += self.menu[q][2]
            tree = tree[1 + int(b)]
        if type(tree) is list:
            return {"status": "ask", "next": tree[0], "spent": spent, "path": path}
        return {"status": "failure" if tree else "clear", "spent": spent, "path": path}

    def report(self):
        c = self.capture
        a = self._record["adaptive"]
        s = self.project.spec
        return {
            "format": FORMAT,
            "binding": copy.deepcopy(self.binding),
            "event": s.event,
            "target_cycle": s.history,
            **reach.summary(self.w),
            **self.writes,
            "start": s.start,
            "assume": list(s.assume),
            "settings": copy.deepcopy(c.settings),
            "sampling_phase": "before_rising_edge",
            **c.supplement(),
            "edge_times": list(c.times),
            "known_bits": len(c.facts),
            "unknown_bits": c.unknown,
            "readings": [
                {"signal": name, "cycle": t, "time": c.times[t], "cost": cost}
                for name, t, cost in self.menu
            ],
            "fixed_cost": self.fixed,
            "fixed_readings": copy.copy(self._record["fixed"]["selected"]),
            "worst_cost": self.worst,
            "tree": copy.deepcopy(a["tree"]) if a else None,
            "witnesses": len(a["rows"]) if a else 0,
            "lower_bound_nodes": len(a["adversary"]) if a else 0,
            "proof": "rattle" if self.trees else "unchecked",
            "questions": len(self.problems),
            **self.follow(),
        }

    def adaptive_model(self):
        """Concrete NAND model and lower-bound DAG for direct AnTT replay."""
        a = self._record["adaptive"]
        require(a is not None, "An inseparable pair has no finite policy bound")
        net, legal, event, ports, vector = observation_model(self.w)
        return {
            "ninputs": len(net.inputs),
            "gates": net.gates,
            "legal": legal,
            "event": event,
            "queries": [(ports[q.taps[0].key], q.cost) for q in self.w.actions],
            "rows": [
                (vector(row["run"]), int(row["event"]), list(map(int, row["bits"])))
                for row in a["rows"]
                if self.worst
            ],
            "nodes": copy.deepcopy(a["adversary"]),
            "claim": self.worst,
            "tree": copy.deepcopy(a["tree"]),
        }

    def files(self, *, legacy_vcd=False):
        trace = runs(
            self.w,
            self._record["fixed"],
            extra=[*self.capture.settings["map"], *(x[0] for x in self.menu)],
            post=self.capture.post,
        )
        files = {
            "resolution.json": canonical(self._record),
            "report.json": canonical(self.report()),
            "compatible.vcd": vcd(self.w, trace, legacy=legacy_vcd).encode(),
        }
        if self.worst is not None:
            files["adversary.json"] = canonical(self.adaptive_model())
        files.update(proof.artifacts(self.problems, self.trees))
        return files

    def save(self, out):
        write_files(out, self.binding, self.files())

    @classmethod
    def replay(cls, project, data, settings, offers, directory, timeout=120):
        binding = {
            **project.binding,
            "capture": digest(data),
            "readings": digest(canonical(parse_menu(offers))),
            "sampling": digest(canonical(settings)),
        }
        files = read_files(directory, binding)
        result = cls(project, data, settings, offers, record=read_record(files, "resolution.json"))
        verify_artifacts(result, files, timeout)
        return result
