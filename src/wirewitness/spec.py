"""Strict, local project schema. Never interpolate unchecked text into Yosys."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .common import Error, parse_json

MAX_BUDGET = 10**15
ID = r"[A-Za-z_][A-Za-z0-9_$]*"
# Yosys preserves indices in named generate scopes. Keep the full label
# intact for exact lookup, including any bit select on the final component.
_NET_PART = rf"{ID}(?:\[[0-9]+\])?"
NET = rf"{_NET_PART}(?:\.{_NET_PART})*"
# A whole RTL vector may expand to a label such as pipe[-1]. Only capture
# mappings accept that final selector, followed by exact netlist lookup.
CAPTURE_NET = rf"(?:{_NET_PART}\.)*{ID}(?:\[(?:[0-9]+|-[1-9][0-9]*)\])?"


def require(condition, message):
    if not condition:
        raise Error(message)


def integer(value, name, lo=0, hi=10**9):
    require(type(value) is int and lo <= value <= hi, f"{name} must be an integer from {lo} to {hi}")
    return value


def fields(d, valid, what):
    require(isinstance(d, dict), f"{what} must be an object")
    extra = set(d).difference(valid)
    require(not extra, f"Unknown keys in {what} — {', '.join(sorted(extra))}")


def nets(xs, label, *, capture=False):
    pattern = CAPTURE_NET if capture else NET
    require(
        isinstance(xs, list) and all(isinstance(x, str) and re.fullmatch(pattern, x) for x in xs),
        f"{label} must list net names, optionally with a bit index",
    )
    require(len(set(xs)) == len(xs), f"{label} contains duplicate nets")
    return tuple(xs)


@dataclass(frozen=True)
class Group:
    name: str
    signals: tuple[str, ...]
    cost: int
    storage: int = 0
    max_age: int | None = None


@dataclass(frozen=True)
class Spec:
    top: str
    clock: str
    reset: str | None
    active: int
    start: str
    event: str
    history: int
    delay: int
    observed: tuple[str, ...]
    candidates: tuple[Group, ...]
    budget: int | None
    assume: tuple[str, ...]
    parameters: dict
    sources: tuple[str, ...]
    prefer: dict[str, str]

    @property
    def last(self):
        return self.history + self.delay

    @classmethod
    def parse(cls, d):
        fields(
            d,
            (
                "top",
                "sources",
                "clock",
                "reset",
                "start",
                "event",
                "history",
                "delay",
                "observed",
                "candidates",
                "budget",
                "assume",
                "parameters",
                "prefer",
            ),
            "project",
        )
        for key in ("top", "clock"):
            require(
                isinstance(d.get(key), str) and re.fullmatch(ID, d[key]),
                f"{key} must be a simple Verilog identifier",
            )
        require(
            not d["top"].startswith("ww_"),
            "Module names starting with ww_ are reserved for instrumentation",
        )
        event = d.get("event")
        require(
            isinstance(event, str) and 0 < len(event.strip()) <= 2048, "Provide a failure expression"
        )
        assume = d.get("assume", [])
        require(
            isinstance(assume, list)
            and len(assume) <= 64
            and all(isinstance(a, str) and 0 < len(a.strip()) <= 2048 for a in assume),
            "assume must be a list of non-empty single-cycle expressions",
        )
        sources = d.get("sources")
        require(isinstance(sources, list) and 0 < len(sources) <= 128, "List the RTL source files")
        for p in sources:
            require(
                isinstance(p, str)
                and 0 < len(p) < 1024
                and not Path(p).is_absolute()
                and ".." not in Path(p).parts
                and "\0" not in p
                and "\\" not in p
                and Path(p).suffix.lower() in (".sv", ".v", ".vh", ".svh"),
                f"Expected a project-relative RTL source, got {p!r}",
            )
        require(len(sources) == len(set(sources)), "Duplicate source file")
        reset = d.get("reset")
        if reset is not None:
            fields(reset, ("signal", "active"), "reset")
            require(
                isinstance(reset.get("signal"), str)
                and re.fullmatch(ID, reset["signal"])
                and reset["signal"] != d["clock"],
                "Reset must be a distinct input port",
            )
            integer(reset.get("active"), "reset.active", 0, 1)
        start = d.get("start", "any")
        require(start in ("any", "reset", "reachable"), "start must be any, reset or reachable")
        require(start == "any" or reset is not None, f"start={start} requires a reset input")
        groups = []
        raw = d.get("candidates", [])
        require(isinstance(raw, list) and len(raw) <= 256, "candidates must list at most 256 actions")
        for i, group in enumerate(raw):
            fields(group, ("name", "signals", "cost", "storage", "max_age"), f"candidates[{i}]")
            name = group.get("name")
            require(
                isinstance(name, str)
                and name == name.strip()
                and name.isprintable()
                and 1 <= len(name) <= 80,
                "Give each candidate a short, printable name",
            )
            wires = nets(group.get("signals"), name)
            require(wires, f"Empty candidate {name}")
            age = group.get("max_age")
            if age is not None:
                integer(age, f"{name}.max_age", 0, 128)
            groups.append(
                Group(
                    name,
                    wires,
                    integer(group.get("cost"), name, 1),
                    integer(group.get("storage", 0), f"{name}.storage"),
                    age,
                )
            )
        require(len(groups) == len({g.name for g in groups}), "Candidate names must be unique")
        budget = d.get("budget")
        if budget is not None:
            integer(budget, "budget", 0, MAX_BUDGET)
        parameters = d.get("parameters", {})
        require(
            isinstance(parameters, dict) and all(re.fullmatch(ID, k) for k in parameters),
            "parameters must map Verilog parameter names to non-negative integers",
        )
        for k, v in parameters.items():
            integer(v, k, 0, 2**31 - 1)
        prefer = d.get("prefer", {})
        require(
            isinstance(prefer, dict)
            and len(prefer) <= 24
            and all(
                re.fullmatch(NET, k) and isinstance(v, str) and re.fullmatch("[01?]{1,129}", v)
                for k, v in prefer.items()
            ),
            "prefer maps input bits to strings of 0, 1 or ?",
        )
        return cls(
            d["top"],
            d["clock"],
            reset["signal"] if reset else None,
            reset["active"] if reset else 1,
            start,
            event,
            integer(d.get("history", 0), "history", 0, 64),
            integer(d.get("delay", 0), "delay", 0, 64),
            nets(d.get("observed", []), "observed"),
            tuple(groups),
            budget,
            tuple(assume),
            parameters,
            tuple(sources),
            prefer,
        )


def load_project(path: Path):
    path = path.resolve()
    cfg = parse_json(path.read_text(encoding="utf-8"))
    if isinstance(cfg, dict) and cfg.get("format") == "wirewitness.project/1":
        fields(cfg, ("format", "config", "sources"), "portable project")
        spec = Spec.parse(cfg.get("config"))
        sources = cfg.get("sources")
        require(
            isinstance(sources, dict)
            and set(sources) == set(spec.sources)
            and all(isinstance(v, str) for v in sources.values()),
            "Incomplete portable project",
        )
        return cfg["config"], {k: sources[k] for k in spec.sources}
    spec = Spec.parse(cfg)
    sources = {}
    for name in spec.sources:
        file = (path.parent / name).resolve()
        require(file.is_relative_to(path.parent), f"Source escapes project folder — {name}")
        sources[name] = file.read_text(encoding="utf-8")
    return cfg, sources
