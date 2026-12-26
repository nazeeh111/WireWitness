"""Price a fixed deadline at *every* storage capacity.

The ordered sequence of implementations is an upper bound. At the largest
capacity of each interval a separate argument excludes every cheaper plan.
The verifier never runs the optimizer or assumes the proposed curve is final.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from . import proof
from .allocation_cuts import Clock, check_cut, price_problem
from .common import Budget, Limit, canonical, digest
from .engine import read_files, read_record, verify_artifacts, write_files
from .horizon_tail import Tail
from .obligations import indices
from .pipeline_rtl import PipelineRTL
from .plant import Plant, last_sample
from .scheduled import Scheduled
from .spec import MAX_BUDGET, integer, require
from .validation import ice40

FORMAT = "wirewitness.allocation/1"
MATRIX_FORMAT = "wirewitness.allocation/2"
PIPELINE_FORMAT = "wirewitness.allocation/pipeline/1"
ERASURE_FORMAT = "wirewitness.allocation/erasures/1"
MAX_TRIALS = 128
MAX_POINTS = 64
MAX_FILES = 5 + 3 * MAX_POINTS


@dataclass
class Point:
    tail: Tail | Scheduled | PipelineRTL
    states: int
    cost: int
    offers: tuple[int, ...]

    @property
    def name(self):
        return f"b{self.bits}" if isinstance(self.tail, PipelineRTL) else f"s{self.states}"

    @property
    def bits(self):
        return (self.states - 1).bit_length()


def implementation(project, p, time, plan, budget, *, legacy):
    if isinstance(plan, dict) and "scheduled" in plan:
        require(set(plan) == {"selected", "scheduled", "charges"}, "Invalid scheduled reporter")
        buy = indices(plan["selected"], p.w)
        pins, _ = p.project(p.mask(buy))
        t = Scheduled(p, time, pins, plan["scheduled"], budget, legacy=legacy)
        p.check_pins(buy, t.pins)
        return Point(t, t.states, sum(p.costs[i] for i in buy), tuple(buy))
    require(
        isinstance(plan, dict)
        and set(plan) - {"access"} == {"selected", "window", "memory", "charges"}
        and all(isinstance(plan[k], dict) for k in ("window", "memory"))
        and ("access" not in plan or isinstance(plan["access"], dict)),
        "Incomplete reporter certificate",
    )
    buy = indices(plan["selected"], p.w)
    pins, _ = p.project(p.mask(buy))
    t = Tail(project, p, pins, time.delay, budget, plan["window"], prior=time.prior)
    require(t.result.detector is not None, "Missing allocation detector")
    t.minimize(budget, plan["memory"])
    if "access" in plan:
        t.specialize(p, budget, plan["access"])
    p.check_pins(buy, t.pins)
    states = t.access.upper if t.access else t.memory.k
    return Point(t, states, sum(p.costs[i] for i in buy), tuple(buy))


def check_query(query):
    require(
        isinstance(query, dict) and set(query) == {"bits", "states", "rate", "budget"},
        "Invalid allocation query",
    )
    bits, states = query["bits"], query["states"]
    require(bits is None or states is None, "Choose a limit in either data bits or states")
    if bits is not None:
        integer(bits, "data bits", 0, 512)
    if states is not None:
        integer(states, "data states", 1, 1 << 512)
    integer(query["rate"], "bit cost")
    if query["budget"] is not None:
        integer(query["budget"], "probe budget", 0, MAX_BUDGET)


class AllocationBundle:
    """Common evidence, pricing queries and hardware exports for both methods."""

    def high(self, i):
        return self.points[i + 1].states - 1 if i + 1 < len(self.points) else None

    def _check(self):
        self.project.check_origin(self._origin)
        require(self._bound == self._identity(), "Changed allocation proof subject")

    def certify(self, trees=None, timeout=300):
        self._check()
        self.trees = proof.check(self.problems, trees, timeout)

    def hardware(self):
        self._check()
        if self._hardware is None:
            self._hardware = {}
            for point in self.points:
                files = point.tail.files(self.project)
                # Keep the internal Yosys script filenames. The wrapper
                # instructions refer to the matching exported monitor.
                for wrapper in ("attached.sv", "instrumented.sv"):
                    if wrapper in files:
                        files[wrapper] = files[wrapper].replace(
                            " and monitor.sv. Use ww_", f" and {point.name}-monitor.sv. Use ww_"
                        )
                self._hardware[point.name] = files
        return {name: dict(files) for name, files in self._hardware.items()}

    def validate(self, timeout=300):
        files = self.hardware()
        self.eda = {q.name: q.tail.validate(self.project, files[q.name], timeout) for q in self.points}

    def synth(self, route=False, timeout=300):
        files = self.hardware()
        self.mapping = {
            q.name: ice40(files[q.name]["monitor.sv"], route=route, timeout=timeout)
            for q in self.points
        }

    def report(self):
        self._check()
        p = self.plant
        result = {
            "format": self.record["format"],
            "binding": self.project.binding,
            "top": p.w.spec.top,
            "event": p.w.spec.event,
            "clock": p.w.spec.clock,
            "reset": {"signal": p.w.spec.reset, "active": p.w.spec.active},
            "sampling_phase": "before_rising_edge",
            "entry": "reachable",
            "assume": list(p.w.spec.assume),
            "delay": self.time.delay,
            "history": self.time.prior,
            "observed": list(p.w.spec.observed),
            "actions": p.w.public_actions(),
            "budget": p.w.spec.budget,
            **({"initial": self.record["initial"]} if "initial" in self.record else {}),
            "control": self.control(),
            "status": "hidden" if not self.points else "exact" if self.complete else "partial",
            "complete": self.complete,
            "minimum_states_lower": self.floor if self.points else None,
            "cuts": [
                {
                    "kind": "packing" if c.need is not None else "collision",
                    "states": c.need,
                    "separators": list(c.different),
                }
                for c in self.cuts
            ],
            "points": [
                {
                    "name": q.name,
                    "states": q.states,
                    "bits": q.bits,
                    "cost": q.cost,
                    "price_through": self.high(i),
                    "minimal_at_price": self.complete or i > 0,
                    "selected": list(q.offers),
                    "pins": q.tail.pins,
                    "monitor": q.tail.stats(),
                    "active": [j for j, c in enumerate(self.cuts) if c.active(self.high(i))],
                    "charges": self.record["plans"][i]["charges"],
                    "rtl": q.name + "-monitor.sv",
                }
                for i, q in enumerate(self.points)
            ],
            "questions": len(self.problems),
            "proof": "rattle" if self.trees else "unchecked",
            "eda": self.eda,
            "mapping": self.mapping,
        }
        return deepcopy(result)

    def files(self):
        files = {
            "allocation.json": canonical(self.record),
            "report.json": canonical(self.report()),
            **proof.artifacts(self.problems, self.trees),
        }
        for name, hardware in self.hardware().items():
            for key in ("monitor.sv", "attached.sv", "instrumented.sv"):
                if key in hardware:
                    files[name + "-" + key] = hardware[key].encode()
        return files

    def render(self, files):
        from .allocation_viewer import render

        return render(self, files)

    def save(self, path):
        require(self.trees, "Allocation needs native checks")
        files = self.files()
        files["report.html"] = self.render(files)
        write_files(path, self.project.binding, files, max_files=MAX_FILES)

    @classmethod
    def replay(cls, project, path, *, timeout=300, eda=True):
        data = read_files(path, project.binding, max_files=MAX_FILES)
        record = read_record(data, "allocation.json")
        if record.get("format") in (PIPELINE_FORMAT, ERASURE_FORMAT):
            from .pipeline import Pipeline

            obj = Pipeline(project, record, timeout=timeout)
        else:
            obj = cls(project, record, timeout=timeout)
        verify_artifacts(obj, data, timeout, measurements=True, viewer=True)
        if eda:
            obj.validate(timeout)
        return obj


class Allocation(AllocationBundle):
    def __init__(
        self, project, record=None, *, delay=None, history=None, limit=None, initial=None, timeout=300
    ):
        self.project = project = project.fresh()
        self._origin = project.origin
        budget = Budget(timeout)
        if record is None:
            from .allocation_search import discover

            if initial is not None:
                check_query(initial)
            prior = 0 if history is None else history
            trials = (
                MAX_TRIALS
                if limit is None
                else integer(limit, "allocation trial count", 1, MAX_TRIALS)
            )
            # A single irrelevant bus can exhaust the direct decoder's
            # pin × sample limit even when the move table would fit.
            # Project only proven independent inputs. Replay follows the record.
            p = Plant(project, budget=budget, independent=True)
        else:
            require(
                delay is history is limit is initial is None,
                "Replay uses the saved allocation contract",
            )
            record = deepcopy(record)
            require(
                isinstance(record, dict)
                and set(record) - {"initial"}
                == {"format", "delay", "history", "plant", "cuts", "plans"}
                and record["format"] in (FORMAT, MATRIX_FORMAT)
                and isinstance(record["plant"], dict),
                "Invalid allocation record",
            )
            if "initial" in record:
                check_query(record["initial"])
            delay, prior = record["delay"], record["history"]
            p = Plant(project, record=record["plant"])
        self.time = time = Clock(integer(delay, "delay", 0, 64), integer(prior, "history", 0, 64))
        self.plant = p
        end = last_sample(p)
        if end is not None and end < time.fill:
            raise Limit("No active history is long enough to reach the first report")
        if record is None:
            record = {
                "format": FORMAT,
                "delay": delay,
                "history": prior,
                "plant": p.record,
                **({"initial": deepcopy(initial)} if initial is not None else {}),
                **discover(project, p, time, budget, trials),
            }
            # Only schedule tables use the shared native step circuit.
            if any("scheduled" in plan for plan in record["plans"]):
                record["format"] = MATRIX_FORMAT
        require(canonical(record["plant"]) == canonical(p.record), "Changed transition table")
        rows, plans = record["cuts"], record["plans"]
        require(
            isinstance(rows, list)
            and len(rows) <= MAX_TRIALS
            and isinstance(plans, list)
            and len(plans) <= MAX_POINTS,
            "Too many allocation points or obstacles",
        )
        require(
            record["format"] == FORMAT
            or any(isinstance(plan, dict) and "scheduled" in plan for plan in plans),
            "Missing scheduled observer in matrix bundle",
        )
        self.record = record
        self.problems = list(p.problems)
        self.cuts = []
        for row in rows:
            budget.remaining()
            cut, claims = check_cut(p, time, row, budget)
            require(cut not in self.cuts, "Duplicated obstacle")
            self.cuts.append(cut)
            self.problems.extend(claims)

        self.points = []
        for plan in plans:
            point = implementation(project, p, time, plan, budget, legacy=record["format"] == FORMAT)
            if self.points:
                last = self.points[-1]
                require(
                    point.states > last.states and point.cost < last.cost,
                    "Unordered or dominated implementations",
                )
            self.points.append(point)
            self.problems.extend(point.tail.problems)
        for i, pt in enumerate(self.points):
            self.problems.extend(
                price_problem(p.w, self.cuts, pt.offers, pt.cost, self.high(i), plans[i]["charges"])
            )

        hidden = any(not c.different and c.need is None for c in self.cuts)
        require(
            hidden == (not self.points), "Need either a feasible reporter or a full-menu collision"
        )
        self.floor = max(
            (c.need for c in self.cuts if not c.different and c.need is not None), default=1
        )
        self.complete = hidden or self.floor == self.points[0].states
        self.trees = None
        self.mapping = None
        self.eda = {}
        self._hardware = None
        self._bound = self._identity()
        budget.remaining()

    def _identity(self):
        return digest(
            canonical(
                [
                    self.record,
                    self.floor,
                    self.plant.w.public_actions(),
                    self.complete,
                    self.time.delay,
                    self.time.prior,
                    [(cut.need, cut.different) for cut in self.cuts],
                    [
                        (
                            q.states,
                            q.cost,
                            q.offers,
                            q.tail.pins,
                            q.tail.stats(),
                            q.tail.record,
                            q.tail.memory.record if isinstance(q.tail, Tail) else None,
                            q.tail.access.record
                            if isinstance(q.tail, Tail) and q.tail.access
                            else None,
                        )
                        for q in self.points
                    ],
                ]
            )
        )

    def control(self):
        p = self.plant
        return {
            "states": len(p.states),
            "moves": len(p.moves),
            **(p.payload_info() if p.independent else {}),
        }
