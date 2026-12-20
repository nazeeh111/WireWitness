"""Compile a stateless sender and receiver for one or more event bits."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from . import channel_graph, channel_lut, channel_rtl, channel_support, proof
from .channel_table import Relation
from .common import Budget, Limit, canonical, digest
from .definedness import CheckedInputs
from .engine import Netlist, read_files, read_record, verify_artifacts, write_files
from .expression import parse
from .rtl import Circuit
from .spec import Spec, load_project, nets, require
from .validation import ice40
from .window import Window

FORMAT = "wirewitness.channel/1"
CHOICE = {"width", "encoder", "decoder", "clique", "hidden", "raw"}


def group(w, signals):
    # Check aliases across the whole group before ordering each bus MSB first.
    w.taps(signals, 0)
    return [t for name in signals for t in reversed(w.taps([name], 0))]


def binding(project, send, also, *, min_inputs=False, lut4=False):
    options = [list(send), list(also)]
    if min_inputs:
        options.append("min-inputs")
    if lut4:
        options.append("lut4")
    return {**project.binding, "channel": digest(canonical(options))}


class Channel:
    """Separate functional width, local logic and raw pin count."""

    def __init__(
        self, project, send, also=(), *, record=None, timeout=120, min_inputs=False, lut4=False
    ):
        self.binding = binding(project, send, also, min_inputs=min_inputs, lut4=lut4)
        fields = CHOICE | {"support"} if min_inputs else CHOICE
        if lut4:
            fields = fields | {"lut4"}
        self.send = tuple(send)
        # The existing probe menu can be large. The sender boundary here
        # is explicit and every raw wire costs exactly one.
        self.project = project
        s = project.spec
        require(s.last == 0, "A combinational channel needs history and delay zero")
        circuit = Circuit(project.design, Spec.parse({**project.cfg, "candidates": []}))
        reader = CheckedInputs(circuit)
        w = self.window = Window(reader)
        require(1 <= len(send) <= 16, "Specify 1 to 16 sender nets")
        self.events = [s.event, *also]
        require(
            all(isinstance(v, str) and 0 < len(v.strip()) <= 2048 for v in self.events),
            "Invalid additional event",
        )
        require(len(set(self.events)) == len(self.events), "Duplicate event expression")
        if len(self.events) > 8:
            raise Limit("At most eight shared event bits")
        sender = group(w, nets(list(send), "sender"))
        side = group(w, s.observed)
        if max(len(sender), len(side)) > 16:
            raise Limit("Sender and receiver each support up to 16 input bits")
        self.sender = [t.label for t in sender]
        self.side = [t.label for t in side]
        refs = (
            [t.ref for t in sender],
            [t.ref for t in side],
            [w.event, *(parse(e).predicate(w.circuit, 0) for e in also)],
        )
        meta = {"format": FORMAT, "sender": self.sender, "side": self.side, "events": self.events}
        if record is not None:
            require(
                isinstance(record, dict)
                and set(record) == set(meta) | fields | {"domain", "inputs", "rows", "witnesses"},
                "Unexpected channel certificate",
            )
        budget = Budget(timeout) if record is None else None
        # This list comes only from the binding above, never from the producer.
        guards = reader.problems(budget)
        self.defined = [circuit.labels.get(wire, str(wire)) for wire in reader.endpoints]
        table = Relation(w, refs, budget=budget, record=record)
        choice = (
            channel_graph.solve(table.rows, len(sender), budget)
            if record is None
            else {key: deepcopy(record[key]) for key in fields}
        )
        self._record = {**meta, **table.evidence(), **choice}
        if record is not None:
            require(
                canonical(record) == canonical(self._record),
                "Changed words, inputs or channel contract",
            )
        elif min_inputs:
            if self.hidden:
                self._record["support"] = None
            else:
                self._record = channel_support.solve(self._record, budget)
        bounds = channel_support.check(self._record)
        self.luts = None
        if lut4:
            if record is None:
                self._record["lut4"] = None if self.hidden else channel_lut.solve(self._record, budget)
            self.luts, checks = channel_lut.check(self._record)
            bounds.extend(checks)
        self.problems = [*guards, *table.problems, *table.channel_claims(self._record), *bounds]
        self.edges = channel_graph.conflicts(table.rows)[1]
        self.trees = None
        self.eda = {}
        self.mapping = None
        self._files = None

    @property
    def record(self):
        return deepcopy(self._record)

    @property
    def rows(self):
        return deepcopy(self._record["rows"])

    @property
    def hidden(self):
        return self._record["hidden"] is not None

    def certify(self, trees=None, timeout=120):
        self.trees = proof.check(self.problems, trees, timeout=timeout)

    def hardware(self):
        if self._files is None:
            self._files = {} if self.hidden else channel_rtl.emit(self._record)
        return self._files.copy()

    def validate(self, timeout):
        if not self.hidden:
            self.eda = channel_rtl.validate(self._record, self.hardware(), timeout)

    def synth(self, timeout):
        if not self.hidden:
            design = self.hardware()
            self.mapping = {
                name: ice40(design[file], top="ww_" + name, timeout=timeout)
                for name, file in [
                    ("sender", "channel.sv"),
                    ("receiver", "channel.sv"),
                    ("raw", "raw.sv"),
                ]
            }

    def report(self):
        r = self._record
        w = self.window
        spec = w.spec
        raw = r["raw"]
        hidden = None
        local = {}
        if "support" in r:
            pins = None if self.hidden else [self.sender[i] for i in r["support"]["pins"]]
            local = {"sender_minimum": None if pins is None else len(pins), "sender_inputs": pins}
        if self.hidden:
            a, b = (r["rows"][i] for i in r["hidden"])
            hidden = {"rows": r["hidden"], "sender": a[0], "side": a[1], "answers": [a[2], b[2]]}
        return deepcopy(
            {
                "format": FORMAT,
                "binding": self.binding,
                "top": spec.top,
                "semantics": "combinational_one_way",
                "sampling_phase": "before_rising_edge",
                "clock": spec.clock,
                "reset": self.project.cfg.get("reset"),
                "start": spec.start,
                "assume": list(spec.assume),
                **({"x_independent": self.defined} if self.defined else {}),
                "control": w.domain.summary() if w.domain else None,
                "status": "hidden" if self.hidden else "exact",
                "sender": self.sender,
                "side": self.side,
                "events": self.events,
                "raw": None if raw is None else [self.sender[i] for i in raw],
                "width": r["width"],
                **local,
                **({"lut4": self.luts} if "lut4" in r else {}),
                "messages": len({c for _, c in r["encoder"]}),
                "clique": r["clique"],
                "hidden": hidden,
                "projected_rows": len(r["rows"]),
                **({"row_scope": "conflicting_pair"} if self.hidden else {}),
                "conflicts": len(self.edges),
                "proof": "rattle" if self.trees else "unchecked",
                "questions": len(self.problems),
                "eda": self.eda,
                "mapping": self.mapping,
            }
        )

    def files(self):
        pairs = [[x, z, a, b] for (x, z), (a, b) in sorted(self.edges.items())]
        return {
            "channel.json": canonical(self._record),
            "conflicts.json": canonical(pairs),
            "report.json": canonical(self.report()),
            **{k: v.encode() for k, v in self.hardware().items()},
            **proof.artifacts(self.problems, self.trees),
        }

    def render(self, files):
        from .channel_viewer import case, render

        return render([case(files, self.send)])

    def save(self, path):
        require(self.trees, "Publishing a channel requires native certification")
        files = self.files()
        files["report.html"] = self.render(files)
        write_files(path, self.binding, files)

    @classmethod
    def replay(cls, project, send, also, path, *, timeout=120, eda=True, min_inputs=False, lut4=False):
        data = read_files(path, binding(project, send, also, min_inputs=min_inputs, lut4=lut4))
        out = cls(
            project,
            send,
            also,
            record=read_record(data, "channel.json"),
            timeout=timeout,
            min_inputs=min_inputs,
            lut4=lut4,
        )
        verify_artifacts(out, data, timeout, measurements=True, viewer=True)
        if eda:
            out.validate(timeout)
        return out


def run(args):
    require(proof.executable(), "Encoding requires the native checker. Run ww doctor.")
    project = Netlist(*load_project(args.project), seconds=args.timeout)
    if args.replay:
        require(not args.synth, "Replay checks RTL without remapping it")
        result = Channel.replay(
            project,
            args.send,
            args.also,
            args.replay,
            timeout=args.timeout,
            eda=not args.no_eda,
            min_inputs=args.min_inputs,
            lut4=args.lut4,
        )
    else:
        result = Channel(
            project,
            args.send,
            args.also,
            timeout=args.timeout,
            min_inputs=args.min_inputs,
            lut4=args.lut4,
        )
        result.certify(timeout=args.timeout)
        if not args.no_eda:
            result.validate(args.timeout)
        if args.synth:
            result.synth(args.timeout)
        result.save(args.out)
    r = result.report()
    if args.json:
        print(json.dumps(r, sort_keys=True))
        return
    print(f"{r['top']}  ·  Stateless one-way channel  ·  {r['start']} entry")
    print("  Sender  " + ", ".join(r["sender"]))
    print("  Receiver  " + (", ".join(r["side"]) or "no side information"))
    for i, e in enumerate(reversed(r["events"])):
        print(f"  events[{i}] = {e}")
    if r["assume"]:
        print("  Conditional on " + " and ".join(r["assume"]))
    if r.get("x_independent"):
        print("  Rattle ruled out X dependence on " + ", ".join(r["x_independent"]))
    if project.spec.candidates or project.spec.budget is not None:
        print("  Width counts wires. Project action prices and budget do not apply.")
    if r["hidden"]:
        h = r["hidden"]
        print(f"  Hidden  ·  sender {h['sender']}, receiver {h['side']}, event words {h['answers']}")
        print("  No stateless code on these pins can distinguish the two rows")
    else:
        print(f"  Minimum raw wires  {len(r['raw'])}  ·  " + (", ".join(r["raw"]) or "none"))
        print(f"  Minimum encoded wires  {r['width']}  ·  {r['messages']} distinct messages")
        if args.min_inputs:
            print(
                f"  Minimum sender inputs at this width  {r['sender_minimum']}  ·  "
                + (", ".join(r["sender_inputs"]) or "none")
            )
        print(
            f"  {r['projected_rows']} projected samples  ·  {r['conflicts']} conflicting sender pairs"
        )
        if result.luts:
            print(
                "  Proposed LUT4 network  "
                + "  ·  ".join(
                    f"{k} {v['lut4']} at depth {v['depth']}" for k, v in result.luts.items()
                )
            )
        if result.mapping:
            print(
                "  iCE40 standalone  "
                + "  ·  ".join(f"{k} {v['lut4']} LUT4" for k, v in result.mapping.items())
            )
    print(f"  Rattle accepted {len(result.problems)} obligations  ·  {args.out or args.replay}")


def add_parser(sub):
    p = sub.add_parser("encode", help="minimize a stateless debug bus shared by several event bits")
    p.set_defaults(run=run)
    p.add_argument("project", type=Path, help="current event and receiver-side observations")
    p.add_argument(
        "--send",
        action="extend",
        nargs="+",
        required=True,
        metavar="NET",
        help="sender pins in MSB-first order (repeatable)",
    )
    p.add_argument(
        "--also", action="append", default=[], metavar="EXPR", help="another simultaneous event"
    )
    p.add_argument(
        "--min-inputs",
        action="store_true",
        help="also minimize local sender bits at minimum width (repeat on replay)",
    )
    p.add_argument(
        "--lut4",
        action="store_true",
        help="factor shared four-input LUTs, with native circuit checks (repeat on replay)",
    )
    dest = p.add_mutually_exclusive_group(required=True)
    dest.add_argument("-o", "--out", type=Path, help="new hardware and evidence directory")
    dest.add_argument("--replay", type=Path, help="verify this same channel without search")
    p.add_argument("--no-eda", action="store_true", help="skip independent simulation and Yosys SAT")
    p.add_argument(
        "--synth", action="store_true", help="map sender, receiver and raw logic separately"
    )
    p.add_argument("--json", action="store_true", help="machine-readable report")
    p.add_argument("--timeout", type=float, default=120, help="seconds per analysis or external check")
