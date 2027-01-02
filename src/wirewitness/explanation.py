"""Price a subset of recorded facts by separating a reference from counterexamples.

The original diagnosis, including full-capture existence witnesses, stays intact.
The additional observation model asks about preservation of that result under
deletion. It has a synthetic reference point. No synthetic run is exported.
"""

from __future__ import annotations

from copy import copy, deepcopy
from dataclasses import replace

from . import obligations
from .capture import validate
from .common import Budget, Limit, canonical, digest
from .diagnosis import Diagnosis, classification, guide, predicate, witness
from .engine import read_files, read_record, verify_artifacts
from .logic import Graph, bit
from .optimum import Optimum
from .search import find_plan
from .spec import require
from .synthesis import Detector
from .traces import runs, vcd
from .window import Action, Tap

FORMAT = "wirewitness.explanation/1"
MAX_FACTS = 256
REFERENCE = "reason:0:reference"


def loss_groups(facts, loss):
    """Index zero always encodes no loss. A wire is a single mapped bit over time."""
    require(loss in ("none", "edge", "wire", "bit"), "Unknown explanation loss model")
    if loss == "none":
        return [0] * len(facts)
    groups = {}
    ids = []
    for i, fact in enumerate(facts):
        key = {"bit": i, "edge": fact.cycle, "wire": fact.signal}[loss]
        ids.append(groups.setdefault(key, len(groups) + 1))
    return ids


def selector(k):
    return f"reason:0:loss{k}"


def contrast(w, mode, facts, groups):
    """Lift an already reachability-restricted window into one classification problem.

    A positive input is always available and shows all zeros. A negative input
    must be a legal opposing execution. It shows only surviving differences.
    A successful selection therefore admits the NOR detector, and an all-zero
    negative rules out every detector on those coordinates.
    """
    if len(facts) > MAX_FACTS:
        raise Limit(f"At most {MAX_FACTS} known bits for minimum explanations. Narrow the mapping.")
    model = copy(w)
    # The combinational model imports w.legal *after* the original diagnosis
    # has established the start domain. Never run reset discovery on the marker.
    model.spec = replace(w.spec, start="any")
    model.domain = None
    model.preferences = {}
    model.graph = g = Graph()
    allow, *matches = g.import_from(
        w.graph,
        [w.graph.all(predicate(w, mode)), *(f.literal() for f in facts)],
        {k: g.var(v) for k, v in w.graph.names.items()},
    )
    names = [selector(k) for k in range(max(groups, default=0).bit_length())]
    require(not {REFERENCE, *names}.intersection(g.names.values()), "Auxiliary input collision")
    model.event = g.var(REFERENCE)
    model.legal = g.lor(model.event, allow)
    # Unused selector codes lose nothing. Each allowed single loss has a code.
    mask = [g.var(name) for name in names]
    model.actions = []
    model.observed = []
    for i, (group, match) in enumerate(zip(groups, matches, strict=True)):
        visible = g.any(-b if (group >> j) & 1 else b for j, b in enumerate(mask)) if group else 1
        ref = g.all([-model.event, visible, -match])
        tap = Tap(f"fact{i}", i, 0, ref)
        model.actions.append(Action(i, tap.label, 0, 1, [tap]))
    model.all_taps = model.bought(range(len(facts)))
    return model


def propose(model, budget, full_model):
    plan = find_plan(model, budget, seed_conflicts=False)
    selected = plan["selected"]
    detector = None
    if selected is not None:
        g = Graph()
        root = g.all(-g.var(t.key) for t in model.bought(selected))
        detector = Detector(g, root, "off-cover" if selected else "constant")
    return obligations.prepare(model, plan, detector, budget, full_model=full_model)


def binding(project, data, settings, loss):
    return {
        **project.binding,
        "capture": digest(data),
        "sampling": digest(canonical(settings)),
        "explanation": digest(canonical([FORMAT, loss])),
    }


def examples(w, mode, facts, groups, plan):
    """A private collision for every retained bit, or one that defeats the full menu.

    Bind each displayed opponent to the original unmasked circuit in its own
    native question. The selected fact and any permitted loss are separate.
    """
    selected = plan["selected"]
    chosen = set(selected if selected is not None else range(len(facts)))
    private = {}
    for pair in plan["pairs"]:
        hit = chosen.intersection(pair["different"])
        if len(hit) == 1:
            private.setdefault(next(iter(hit)), pair)
    if selected is None:
        private = {None: plan["pairs"][-1]}
    else:
        require(set(private) == chosen, "Missing witness for a retained fact")

    rows, samples, problems = [], {}, []
    for i in selected if selected is not None else [None]:
        pair = private[i]
        other = pair["clear"]
        require(pair["bad"][REFERENCE] and not other[REFERENCE], "Invalid reference polarity")
        code = sum(int(other[selector(k)]) << k for k in range(max(groups, default=0).bit_length()))
        lost = [j for j, group in enumerate(groups) if code and group == code]
        inputs = {name: other[name] for name in w.graph.names.values()}
        values = w.graph.evaluate(inputs)
        event = bit(values, w.event)
        different = [j for j, f in enumerate(facts) if not bit(values, f.literal())]
        require(
            sorted(set(different) - set(lost)) == pair["different"]
            and (i is not None or (different and lost)),
            "Opposing execution does not explain the stated loss",
        )
        key = f"omit_{i}" if i is not None else "loss"
        samples[key] = inputs
        rows.append(
            {
                "omit": i,
                "lost": lost,
                "different": different,
                "event": int(event),
                "scope": "sample_" + key,
            }
        )
        terms = [*predicate(w, mode), w.event if event else -w.event]
        terms.extend(-f.literal() if j in different else f.literal() for j, f in enumerate(facts))
        problems.append(witness(w, terms, inputs, "Opposing execution " + key))
    return rows, samples, problems


class Explanation(Diagnosis):
    def __init__(
        self, project, data, settings, *, loss="none", full_model=False, timeout=120, evidence=None
    ):
        budget = Budget(timeout)
        record = plan = None
        if evidence is not None:
            record, obj = evidence
            require(
                set(obj) == {"format", "loss", "plan"}
                and obj["format"] == FORMAT
                and obj["loss"] == loss
                and isinstance(record, dict),
                "Invalid explanation or changed loss setting",
            )
            plan = obj["plan"]
        validate(settings)
        # The mapping is a set of channel bindings. Its insertion order
        # must not change either regenerated waveform on replay.
        settings = {**settings, "map": dict(sorted(settings["map"].items()))}
        super().__init__(project, data, settings, record=record, distinct=True, budget=budget)
        self.binding = binding(project, data, settings, loss)
        self.loss = loss
        self.plan = self.cost = self.path = None
        self.opponents = {}
        self.witnesses = []
        facts = self.capture.facts
        groups = loss_groups(facts, loss)
        if self.status == "ambiguous":
            require(plan is None, "An ambiguous trace cannot certify a decisive subset")
            return
        w = self.project.window
        mode = classification(self.record["samples"])
        model = contrast(w, mode, facts, groups)
        if evidence is None:
            plan, _, cost, problems = propose(model, budget, full_model)
            guide(problems, budget)
        else:
            require(
                isinstance(plan, dict) and plan.get("format") == obligations.FORMAT,
                "Invalid explanation plan",
            )
            _, cost, problems = obligations.materialize(model, plan)
        if cost is None:
            self.path = "hidden"
        elif any(isinstance(p, Optimum) for p in problems):
            self.path = "optimum"
        elif not cost:
            self.path = "miter"
        else:
            self.path = "bound_and_miter" if "charges" in plan else "cover_and_miter"
        require(
            not full_model or self.path in ("hidden", "optimum"),
            "This explanation lacks a joint full-model certificate",
        )
        self.plan, self.cost = plan, cost
        self.problems.extend(problems)
        self.witnesses, self.opponents, checks = examples(w, mode, facts, groups, plan)
        self.problems.extend(checks)

    def report(self):
        report = super().report()
        known = [x.report() for x in self.capture.facts]
        selected = self.plan["selected"] if self.plan is not None else None
        return deepcopy(
            {
                **report,
                "format": FORMAT,
                "loss": self.loss,
                "known": known,
                "deletion": self.record["reason"],
                "reason": None if selected is None else [known[i] for i in selected],
                "selected": selected,
                "size": self.cost,
                "certificate_path": self.path,
                "witnesses": self.witnesses,
            }
        )

    def files(self, *, legacy_vcd=False):
        data = super().files(legacy_vcd=legacy_vcd)
        data["explanation.json"] = canonical({"format": FORMAT, "loss": self.loss, "plan": self.plan})
        if self.opponents:
            w = self.project.window
            traces = runs(
                w,
                {"samples": self.opponents, "pairs": []},
                extra=self.capture.settings["map"],
                post=self.capture.post,
            )
            data["opponents.vcd"] = vcd(w, traces, legacy=legacy_vcd).encode()
        return data

    @classmethod
    def replay(cls, project, data, settings, path, timeout, *, loss="none", full_model=False):
        files = read_files(path, binding(project, data, settings, loss))
        evidence = read_record(files, "diagnosis.json"), read_record(files, "explanation.json")
        out = cls(project, data, settings, loss=loss, full_model=full_model, evidence=evidence)
        verify_artifacts(out, files, timeout)
        return out


def describe(report):
    loss = report["loss"]
    if loss != "none":
        unit = {"bit": "sampled bit", "edge": "complete data row", "wire": "pin across all rows"}[loss]
        print(f"  Require the same conclusion after losing any one {unit}")
    if report["selected"] is None:
        index = report["witnesses"][0]["lost"][0]
        f = report["known"][index]
        lost = {
            "bit": f"{f['signal']} at cycle {f['cycle']}" + (" post" if f.get("phase") else ""),
            "edge": f"all data at cycle {f['cycle']}",
            "wire": f"{f['signal']} across the recording",
        }[loss]
        print(f"  Even the full capture loses this conclusion without {lost}")
    elif not report["selected"]:
        print("  The model alone fixes this outcome")
    else:
        label = "Minimum" if report["proof"] == "rattle" else "Proposed"
        print(f"  {label} retained bits  {report['size']}  ·  {report['certificate_path']}")
