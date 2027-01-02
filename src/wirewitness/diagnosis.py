"""Capture-conditioned diagnosis with checkable, irredundant explanations.

One existence witness per possible outcome. A blocked outcome needs a
universal exclusion under the stated reason. For every literal in the reason,
a separate legal execution demonstrates necessity in that subset.
"""

from __future__ import annotations

from . import cuts, proof, proposal, reach
from .capture import sample
from .common import Budget, Error, Limit, canonical, digest
from .engine import read_files, read_record, verify_artifacts, write_files
from .logic import Graph
from .obligations import Network, Problem, boundary, concrete
from .solver import Oracle
from .spec import require
from .traces import runs, vcd

FORMAT = "wirewitness.diagnosis/1"
NAMES = {"bad": "failure", "clear": "clear", "both": "ambiguous", "none": "inconsistent"}


def classification(samples):
    if len(samples) == 2:
        return "both"
    if not samples:
        return "none"
    return next(iter(samples))


def predicate(w, mode):
    if mode == "bad":
        return [w.legal, -w.event]
    if mode == "clear":
        return [w.legal, w.event]
    return [w.legal]


def eliminate(solver, base, literals):
    """Block deletion followed by a singleton pass. No minimum-size claim."""
    keep = list(range(len(literals)))
    block = 1
    while block * 2 <= len(keep):
        block *= 2
    while block:
        j = len(keep)
        while j:
            i = max(j - block, 0)
            attempt = keep[:i] + keep[j:]
            if not solver.sat(base + [literals[k] for k in attempt]):
                keep = attempt
            j = i
        block //= 2
    if len(keep) > 256:
        raise Limit("A capture reason exceeds 256 literals. Use fewer channels.")
    necessary = []
    for i in keep:
        if not solver.sat(base + [literals[j] for j in keep if i != j] + [-literals[i]]):
            raise Error("Inconsistent necessity result in reason extraction")
        necessary.append(solver.model())
    return keep, necessary


def witness(w, terms, model, label):
    concrete(w, model)
    n = Network({name: int(model[name]) for name in w.graph.names.values()})
    values = n.lower(w.graph, terms, {i: n.wire[k] for i, k in w.graph.names.items()})
    return n.problem(label, n.inv(n.all(values)))


def exclusion(w, terms, depth):
    require(depth is None or type(depth) is int and 0 <= depth <= 64, "Invalid diagnosis boundary")
    frontier = boundary(w.graph, terms, depth)
    n = Network({f"cut:{i}": 2 for i in frontier})
    values = n.lower(w.graph, terms, {i: n.wire[f"cut:{i}"] for i in frontier})
    return n.problem("No other compatible outcome", n.all(values))


def choose_boundary(w, terms, budget):
    g = Graph()
    seen = set()
    with Oracle(g, budget) as sat:
        for depth in (0, 1, 2, 3, 4, 6, 8, 16, 32, 64, None):
            frontier = boundary(w.graph, terms, depth)
            if tuple(frontier) in seen:
                continue
            seen.add(tuple(frontier))
            local = g.import_from(w.graph, terms, {i: g.var(f"cut:{i}") for i in frontier})
            if not sat.sat(local):
                return depth
    raise Error("Capture reason has a counterexample")


def propose(w, capture, budget):
    reach.discover(w, budget)
    samples = {}
    facts = [f.literal() for f in capture.facts]
    with Oracle(w.graph, budget) as sat:
        if not sat.sat([w.legal]):
            raise Error("The project already has no legal windows without a capture.")
        for side, e in [("bad", w.event), ("clear", -w.event)]:
            if sat.sat([w.legal, e, *facts]):
                samples[side] = sat.model()
        mode = classification(samples)
        core = []
        missing = []
        depth = None
        rewrites = []
        if mode != "both":
            base = predicate(w, mode)
            core, missing = eliminate(sat, base, facts)
            terms = base + [facts[i] for i in core]
            depth = choose_boundary(w, terms, budget)
            raw = exclusion(w, terms, depth)
            if raw.seeds.count(2) > 8:
                rewrites = cuts.suggest(raw)
    return {
        **reach.evidence(w),
        "format": FORMAT,
        "settings": capture.settings,
        "samples": samples,
        "reason": core,
        "without": missing,
        "cut": depth,
        "rewrites": rewrites,
    }


def reconstruct(w, capture, record):
    require(
        isinstance(record, dict)
        and set(record) - {reach.FIELD}
        == {"format", "settings", "samples", "reason", "without", "cut", "rewrites"}
        and record["format"] == FORMAT,
        "Invalid capture evidence",
    )
    require(
        canonical(capture.settings) == canonical(record["settings"]),
        "Different clock, reset, offset or signal mapping. Repeat the original capture options.",
    )
    samples, core, without = record["samples"], record["reason"], record["without"]
    require(isinstance(samples, dict) and set(samples) <= {"bad", "clear"}, "Invalid class samples")
    mode = classification(samples)
    facts = [f.literal() for f in capture.facts]
    require(
        isinstance(core, list)
        and len(core) <= 256
        and all(type(i) is int and 0 <= i < len(facts) for i in core)
        and core == sorted(set(core))
        and isinstance(without, list)
        and len(without) == len(core),
        "Invalid capture explanation",
    )
    problems = reach.bind(w, record)
    for name in sorted(samples):
        terms = [w.legal, w.event if name == "bad" else -w.event, *facts]
        problems.append(witness(w, terms, samples[name], f"Capture permits {NAMES[name]}"))
    if mode == "both":
        require(
            not core and record["cut"] is None and record["rewrites"] == [],
            "An ambiguous capture has no exclusion reason",
        )
    else:
        require(samples or core, "Inconsistency needs evidence the base model is feasible")
        base = predicate(w, mode)
        terms = base + [facts[k] for k in core]
        raw = exclusion(w, terms, record["cut"])
        problems.extend(cuts.expand(raw, record["rewrites"], Network))
        for i, run in zip(core, without):
            needed = base + [facts[k] if k != i else -facts[k] for k in core]
            problems.append(witness(w, needed, run, f"Necessary reading {i}"))
    return problems


def guide(problems, budget):
    """Suggest splits on the active cone. Native replay checks every branch."""
    for question in problems:
        if not isinstance(question, Problem) or not 12 <= question.seeds.count(2) <= 512:
            continue
        n = len(question.seeds)
        network = n, question.gates, (question.root, 0, 1)
        question.advice = proposal.propose(
            network, proposal.priority(network), budget, n + len(question.gates), fixed=question.seeds
        )


class Diagnosis:
    def __init__(
        self, project, data, settings, *, timeout=120, record=None, distinct=False, budget=None
    ):
        self.project = project = project.fresh()
        self.binding = {**project.binding, "capture": digest(data)}
        w = project.window
        self.capture = sample(w, data, settings, distinct=distinct)
        search = record is None
        if search:
            budget = budget or Budget(timeout)
            record = propose(w, self.capture, budget)
        self.problems = reconstruct(w, self.capture, record)
        from .writes import attach

        self.writes = attach(w.circuit, self.problems)
        if search:
            guide(self.problems, budget)
        self.record = record
        self.status = NAMES[classification(record["samples"])]
        self.traces = runs(
            w,
            {"samples": record["samples"], "pairs": []},
            extra=settings["map"],
            post=self.capture.post,
        )
        self.trees = None

    def certify(self, timeout=120, trees=None):
        self.trees = proof.check(self.problems, trees, timeout=timeout)

    def report(self):
        c = self.capture
        return {
            "format": FORMAT,
            **reach.summary(self.project.window),
            **self.writes,
            "binding": self.binding,
            "status": self.status,
            "settings": c.settings,
            "edge_times": c.times,
            **c.supplement(),
            "known_bits": len(c.facts),
            "unknown_bits": c.unknown,
            "reason": [c.facts[i].report() for i in self.record["reason"]],
            "target_cycle": self.project.spec.history,
            "event": self.project.spec.event,
            "start": self.project.spec.start,
            "assume": list(self.project.spec.assume),
            "proof": "rattle" if self.trees else "unchecked",
            "questions": len(self.problems),
            "samples": self.traces["samples"],
        }

    def files(self, *, legacy_vcd=False):
        data = {"diagnosis.json": canonical(self.record), "report.json": canonical(self.report())}
        if self.record["samples"]:
            data["compatible.vcd"] = vcd(self.project.window, self.traces, legacy=legacy_vcd).encode()
        data.update(proof.artifacts(self.problems, self.trees))
        return data

    def save(self, path):
        write_files(path, self.binding, self.files())

    @classmethod
    def replay(cls, project, data, settings, path, timeout):
        files = read_files(path, {**project.binding, "capture": digest(data)})
        require(
            {"diagnosis.json", "proof.json", "closed.ww"} <= files.keys(), "Missing diagnosis proof"
        )
        out = cls(project, data, settings, record=read_record(files, "diagnosis.json"))
        verify_artifacts(out, files, timeout)
        return out
