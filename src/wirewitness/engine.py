"""Compiler and independent replay entry points shared by the CLI and studio."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from . import __version__, proof, reach
from .attachment import source_attachment
from .common import Budget, Error, Limit, canonical, digest, parse_json
from .hardware import hardware_miter, instrumented, monitor, probe_map
from .model_claim import ModelClaim
from .obligations import FORMAT, materialize, prepare
from .optimum import Optimum
from .packing import Payment
from .rtl import Circuit, lower
from .search import find_plan
from .spec import Spec, require
from .synthesis import synthesize
from .traces import monitor_tb, runs, source_tb, vcd
from .validation import check_eda, ice40
from .window import Window

MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_BUNDLE_BYTES = 256 * 1024 * 1024
MAX_BUNDLE_FILES = 24


class Netlist:
    """Bind the imported source before selecting a sample or observation model."""

    def __init__(self, cfg, sources, *, design=None, seconds=90):
        self.cfg = deepcopy(cfg)
        self.spec = s = Spec.parse(self.cfg)
        self.sources = {k: sources[k] for k in s.sources}
        self.design = design if design is not None else lower(s, sources, seconds)
        self.binding = self._identity()
        self.origin = canonical(self.binding)

    def _identity(self):
        return {
            "project": digest(canonical(self.cfg)),
            "sources": {k: digest(v.encode()) for k, v in self.sources.items()},
            "netlist": digest(canonical(self.design)),
        }

    def check_origin(self, origin):
        """Never install a monitor against different RTL with matching port names."""
        require(
            self.origin == origin == canonical(self.binding) == canonical(self._identity())
            and self.spec == Spec.parse(self.cfg),
            "Project or RTL changed since the observation proof was prepared",
        )


class Project(Netlist):
    def __init__(
        self, cfg, sources, *, design=None, seconds=90, port_aliases=False, masked_writes=False
    ):
        super().__init__(cfg, sources, design=design, seconds=seconds)
        self.masked_writes = masked_writes and self.spec.start == "reset"
        self.circuit = Circuit(self.design, self.spec, masked_writes=self.masked_writes)
        self.port_aliases = port_aliases
        self.window = Window(self.circuit, origin=self.origin, port_aliases=port_aliases)

    def fresh(self):
        """Rebuild just the lazy graph. Source elaboration can be safely reused."""
        self.check_origin(self.origin)
        return Project(
            deepcopy(self.cfg),
            self.sources,
            design=self.design,
            port_aliases=self.port_aliases,
            masked_writes=self.masked_writes,
        )

    def search(self, budget, shrink=True, *, full_model=False, min_data=False, counter=False):
        w = self.window
        self.check_origin(self.origin)
        plan = find_plan(w, budget, shrink=shrink)
        candidate = synthesize(w, plan, budget)
        record, d, cost, problems = prepare(w, plan, candidate, budget, full_model=full_model)
        result = Result(self, record, d, cost, problems)
        if (min_data or counter) and d:
            result.minimize(budget, counter=counter)
        return result

    def reconstruct(self, record):
        self.check_origin(self.origin)
        if isinstance(record, dict) and "memory" in record:
            base = dict(record)
            memory = base.pop("memory")
            require(
                base.get("format") == FORMAT and isinstance(memory, dict),
                "Invalid data memory certificate",
            )
            result = Result(self, base, *materialize(self.window, base))
            result.minimize(Budget(), memory)
            return result
        return Result(self, record, *materialize(self.window, record))


class Result:
    def __init__(self, project, record, detector, cost, problems):
        self.project = project
        self.w = project.window
        self.record = record
        self.detector = detector
        self.cost = cost
        self.problems = problems
        self.traces = runs(self.w, record, compare_source=True)
        from .writes import attach

        self.writes = attach(project.circuit, self.problems)
        self.proofs = None
        self.eda = {}
        self.mapping = None
        self._hardware = None
        self.memory = None

    @property
    def status(self):
        if self.cost is None:
            return "hidden"
        if len(self.record["samples"]) < 2:
            return "constant"
        if self.cost == 0:
            return "observable"
        budget = self.w.spec.budget
        return "over_budget" if budget is not None and self.cost > budget else "repair"

    def certify(self, trees=None, timeout=120, limit=100000):
        self.proofs = proof.check(self.problems, trees, timeout=timeout, limit=limit)

    def minimize(self, budget, record=None, *, counter=False):
        from .residual import Memory

        require(
            self.detector,
            "Data minimization needs an exact window detector. For delayed detection try --lookback finite",
        )
        require(
            self.w.spec.start != "reset",
            "Data minimization compares all sliding windows. Use start=any or reachable.",
        )
        require(
            self.memory is None and self.proofs is None and self._hardware is None,
            "Choose data minimization before certification and hardware export",
        )
        pins = probe_map(self.w, self.detector)
        self.memory = Memory(self.detector, pins, self.w.spec.last, budget, record, counter=counter)
        self.problems.extend(self.memory.problems)
        self.record = {**self.record, "memory": self.memory.record}

    def hardware(self):
        if self._hardware is None:
            self._hardware = self._emit()
        return self._hardware

    def _emit(self, *, recode=None):
        """Keep horizon-specific hardware out of the standalone result."""
        files = {}
        if self.detector:
            files["monitor.sv"] = monitor(
                self.w,
                self.detector,
                memory=recode or self.memory,
                direct_start=self.memory is not None,
            )
            files["instrumented.sv"] = instrumented(self.w, self.detector)
            if wrapper := source_attachment(self.w.circuit, probe_map(self.w, self.detector)):
                files["attached.sv"] = wrapper
            files["replay_tb.sv"] = monitor_tb(self.w, self.detector, self.traces)
            # For encoded data, compose a bounded RTL check of the exact
            # reference window with an all-word induction step for the
            # installed monitor. Never unroll a case table for every age.
            files.update(hardware_miter(self.w, self.detector, reference=self.memory is not None))
            if self.memory:
                from .residual_rtl import relation

                files["reference.sv"] = monitor(
                    self.w, self.detector, direct_start=True, reference=True
                )
                miter, script = relation(self.memory, self.w.spec.last, recode=recode)
                files["relation.sv"] = miter
                files["check.ys"] += "\n" + script
        tb = source_tb(self.w, self.traces, integration=bool(self.detector))
        if tb:
            files["source_tb.sv"] = tb
        return files

    def validate(self, timeout=120, *, fixed_observations=False):
        self.eda = check_eda(
            self.hardware(),
            self.project.sources,
            timeout,
            circuit=self.project.circuit,
            observer=self.record,
            fixed_observations=fixed_observations,
            pins=probe_map(self.w, self.detector) if self.detector else None,
        )
        return self.eda

    def synth(self, route=False, timeout=180):
        if self.detector:
            self.mapping = ice40(self.hardware()["monitor.sv"], route=route, timeout=timeout)
        return self.mapping

    @property
    def certificate_path(self):
        if self.cost is None:
            return "hidden"
        if any(isinstance(p, Optimum) for p in self.problems):
            return "optimum"
        if not self.cost:
            return "miter"
        return "bound_and_miter" if "charges" in self.record else "cover_and_miter"

    def report(self):
        w = self.w
        s = w.spec
        d = self.detector
        return {
            "version": __version__,
            "top": s.top,
            "event": s.event,
            "clock": s.clock,
            "reset": self.project.cfg.get("reset"),
            **reach.summary(w),
            **self.writes,
            "start": s.start,
            "assume": list(s.assume),
            "history": s.history,
            "delay": s.delay,
            "budget": s.budget,
            "status": self.status,
            "proof": "rattle" if self.proofs else "unchecked",
            **({"certificate_path": self.certificate_path} if self.record["format"] == FORMAT else {}),
            "proof_questions": [
                {
                    "name": p.label,
                    "gates": len(p.gates) if isinstance(p, ModelClaim) else None,
                    "free": None,
                    "leaves": None,
                }
                if isinstance(p, (Payment, ModelClaim))
                else {
                    "name": p.label,
                    **({"prefix_gates": p.prefix} if isinstance(p, Optimum) and p.prefix else {}),
                    "gates": len(p.model.gates) + len(p.detector)
                    if isinstance(p, Optimum)
                    else len(p.gates),
                    "free": len(p.model.inputs) - 2 if isinstance(p, Optimum) else p.seeds.count(2),
                    "leaves": ((len(self.proofs[i]) + 2) // 3 if self.proofs else None),
                }
                for i, p in enumerate(self.problems)
            ],
            "selected": self.record["selected"],
            "cost": self.cost,
            "actions": w.public_actions(),
            "observed": list(s.observed),
            "metrics": d.metrics(w) if d else None,
            **({"memory": self.memory.stats()} if self.memory else {}),
            "pins": probe_map(w, d) if d else [],
            "method": d.method if d else None,
            "constant": ("bad" in self.record["samples"])
            if len(self.record["samples"]) == 1
            else None,
            "traces": self.traces,
            "rtl": {
                "gates": len(self.project.circuit.gates),
                "state_bits": len(self.project.circuit.ff),
                "cone_nodes": len(w.graph.cone([w.legal, w.event, *[t.ref for t in w.all_taps]])),
            },
            "eda": self.eda,
            "mapping": self.mapping,
            "binding": self.project.binding,
        }

    def files(self, *, legacy_vcd=False):
        files = {
            "experiment.json": canonical(self.record),
            "report.json": canonical(self.report()),
            "witnesses.vcd": vcd(self.w, self.traces, legacy=legacy_vcd).encode(),
            **{name: data.encode() for name, data in self.hardware().items()},
        }
        files.update(proof.artifacts(self.problems, self.proofs))
        return files

    def render(self, files):
        from .viewer import offline

        return offline(self.project.cfg, files)


def manifest(binding, files):
    return {
        "format": "wirewitness.bundle/1",
        "binding": binding,
        "files": {k: digest(v) for k, v in files.items()},
    }


def outside_evidence(directory: Path):
    """Creating even one subdirectory invalidates a bundle's file inventory."""
    # Find where the first entry would actually be created. Evidence bundles
    # are flat. A variants root also has an exact list of child directories.
    parent = directory
    while not parent.exists():
        require(
            parent.name != ".." and not parent.is_symlink() and parent != parent.parent,
            f"Cannot create an output through a missing or linked directory at {parent}",
        )
        parent = parent.parent
    parent = parent.resolve(strict=True)

    def marked(file, kind):
        if file.is_symlink() or not file.is_file() or file.stat().st_size > MAX_FILE_BYTES:
            return False
        try:
            data = parse_json(file.read_text(encoding="utf-8"))
        except (Error, ValueError, RecursionError):
            return False
        return isinstance(data, dict) and data.get("format") == kind

    index = parent / "index"
    if marked(parent / "manifest.json", "wirewitness.bundle/1") or (
        not index.is_symlink()
        and marked(index / "manifest.json", "wirewitness.bundle/1")
        and marked(index / "report.json", "wirewitness.variants/1")
    ):
        raise Error(f"Choose an output outside the existing evidence directory {parent}")


def write_bundle(out: Path, result, extra=None):
    """Reserve a fresh directory. The manifest is the completion marker, written last."""
    if out.exists() or out.is_symlink():
        raise Error(f"Output already exists at {out}. Choose a fresh directory with --out.")
    data = result.files()
    data["report.html"] = result.render(data)
    if extra:
        data.update(extra)
    write_files(out, result.project.binding, data)


def write_files(out: Path, binding, data, *, max_files=MAX_BUNDLE_FILES):
    if out.exists() or out.is_symlink():
        raise Error(f"Output already exists at {out}. Choose a fresh directory with --out.")
    outside_evidence(out)
    # Only create a bundle the reader could accept. Reserve the manifest
    # for the final completion marker and bound payloads before any write.
    if len(data) > max_files or sum(map(len, data.values())) > MAX_BUNDLE_BYTES:
        raise Limit("Bundle exceeds file or byte limit. Reduce the design or capture size.")
    for name, content in data.items():
        require(
            name == Path(name).name and name not in ("", ".", "..", "manifest.json"),
            "Invalid output name",
        )
        if len(content) > MAX_FILE_BYTES:
            raise Limit(f"Artifact {name} exceeds the replay size limit")
    encoded = canonical(manifest(binding, data))
    if len(encoded) > MAX_FILE_BYTES:
        raise Limit("Bundle manifest exceeds the replay size limit")
    data = {**data, "manifest.json": encoded}
    out.parent.mkdir(parents=True, exist_ok=True)
    # Creating the directory exclusively also prevents a second writer from
    # racing a partially written bundle. A failed job has no valid manifest.
    out.mkdir(mode=0o700)
    for name, content in data.items():
        with (out / name).open("xb") as stream:
            stream.write(content)


def read_files(out: Path, binding, *, max_files=MAX_BUNDLE_FILES):
    require(out.is_dir(), "Expected a WireWitness bundle directory")

    def read(name):
        path = out / name
        require(
            not path.is_symlink() and path.is_file() and path.stat().st_size <= MAX_FILE_BYTES,
            f"Missing, linked or oversized artifact {name}",
        )
        return path.read_bytes()

    doc = parse_json(read("manifest.json").decode())
    require(
        isinstance(doc, dict) and doc.get("binding") == binding,
        "Project, inputs, sampling options or Yosys netlist changed",
    )
    names = {p.name for p in out.iterdir() if p.name != "manifest.json"}
    require(
        len(names) <= max_files
        and sum((out / name).lstat().st_size for name in names) <= MAX_BUNDLE_BYTES,
        "Bundle exceeds file or byte limit",
    )
    data = {name: read(name) for name in names}
    require(
        canonical(doc) == canonical(manifest(binding, data)), "Bundle file list or digest mismatch"
    )
    return data


def read_record(files, name):
    """A malformed replay must never invoke proposal generation."""
    require(name in files, f"Missing {name}")
    record = parse_json(files[name].decode())
    require(isinstance(record, dict), f"Expected an object in {name}")
    return record


def verify_artifacts(result, data, timeout, *, measurements=False, viewer=False):
    """One native replay path for all experiments. Historical metadata has no authority."""
    require(
        {"proof.json", "closed.ww", "report.json"} <= data.keys(),
        "This bundle has no complete native proof. Build without --explore.",
    )
    archive = parse_json(data["proof.json"].decode())
    require(
        isinstance(archive, dict)
        and archive.get("format") == "wirewitness.proof/1"
        and isinstance(archive.get("trees"), list),
        "Unsupported proof format or missing proof trees",
    )
    require(
        canonical(archive.get("questions")) == canonical([p.summary() for p in result.problems]),
        "Proof obligations differ from the original design",
    )
    for program in ("kernel", "replay"):
        field = program + "_sha256"
        if program == "replay" and field not in archive:
            continue
        identity = archive.get(field)
        require(
            isinstance(identity, str)
            and len(identity) == 64
            and all(c in "0123456789abcdef" for c in identity),
            f"Invalid {program} digest",
        )
    result.certify(trees=archive["trees"], timeout=timeout)
    expected = result.files()
    # Earlier exports duplicated bus bits in the VCD. Accept only an exact
    # regeneration, including any HTML that embeds this historical output.
    # Input captures still go through strict name resolution before replay.
    if any(
        name in expected and name in data and expected[name] != data[name]
        for name in ("witnesses.vcd", "samples.vcd", "compatible.vcd")
    ):
        expected = result.files(legacy_vcd=True)
    # Checker identities are producer metadata. Always run the installed
    # companion when available. Never drop a replay check recorded by a producer.
    record = parse_json(expected["proof.json"].decode())
    if "replay_sha256" in archive:
        require("replay_sha256" in record, "This bundle also requires wirewitness-replay")
        record["replay_sha256"] = archive["replay_sha256"]
    else:
        record.pop("replay_sha256", None)
    record["kernel_sha256"] = archive["kernel_sha256"]
    expected["proof.json"] = canonical(record)
    if measurements:
        saved = parse_json(data["report.json"].decode())
        require(isinstance(saved, dict), "Malformed report")
        regenerated = result.report()
        # The producer version is historical metadata. Keep the recorded
        # tag only for a known compatible report format. Never change the
        # import, binding, checked questions or regenerated files for it.
        if "version" in regenerated and saved.get("version") in (
            "0.1.0",
            "0.1.1",
            "0.2.0",
            "0.3.0",
            "0.4.0.dev0",
            "0.4.0",
            "0.5.0.dev0",
            "0.5.0",
            "0.6.0.dev0",
            "0.6.0",
            "0.7.0.dev0",
            "0.7.0",
            "0.8.0",
            "0.9.0",
            "0.10.0",
            "0.11.0",
            "0.12.0",
            "0.13.0",
        ):
            regenerated["version"] = saved["version"]
        expected["report.json"] = canonical(
            {**regenerated, "eda": saved.get("eda"), "mapping": saved.get("mapping")}
        )
    if viewer and "report.html" in data:
        page = result.render(expected)
        if page != data["report.html"]:
            from . import allocation_viewer, horizon_viewer, scan_viewer, trial_viewer
            from . import viewer as studio_viewer

            compatible = (
                scan_viewer.earlier_view
                if "scan.json" in expected
                else allocation_viewer.earlier_view
                if "allocation.json" in expected
                else horizon_viewer.earlier_view
                if "horizon.json" in expected
                else studio_viewer.earlier_view
                if "experiment.json" in expected
                else None
            )
            if "trial.json" in expected:
                if trial_viewer.earlier_view(
                    data["report.html"], result.render(expected, legacy=True), result.record
                ):
                    page = data["report.html"]
            elif compatible and compatible(data["report.html"], page):
                page = data["report.html"]
        expected["report.html"] = page
    require(set(data) == set(expected), "Missing or unexpected files in bundle")
    for name, content in expected.items():
        require(data[name] == content, f"Regenerated {name} does not match the bundle")


def verify_bundle(project, out: Path, *, eda=True, timeout=120):
    """Rebuild the questions and hardware. Never run producer-provided code."""
    data = read_files(out, project.binding)
    require("experiment.json" in data, "Missing experiment record")
    result = project.reconstruct(parse_json(data["experiment.json"].decode()))
    verify_artifacts(result, data, timeout, measurements=True, viewer=True)
    if eda:
        result.validate(timeout)
    return result
