#!/usr/bin/env python3
"""Elaborate the independent AnTT libraries, then run both core checkers.

The fresh directory is intentional. This never reads an object or theorem
from a supplied example, compiler cache or WireWitness evidence bundle.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVISION = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
JOBS = [
    (
        "observability",
        "theory/src/Lib.antt",
        (),
        (
            "necessary",
            "impossible",
            "sufficient",
            "lower-bound",
            "tight",
            "ambiguity",
            "certain",
            "close-table",
            "reachable-iff",
            "transfer-exact",
            "transfer-collision",
            "history-conflict",
            "simulation-table",
            "stream-sound",
            "no-lookback",
        ),
    ),
    (
        "residual",
        "theory/residual/Lib.antt",
        (),
        (
            "forget",
            "write",
            "roll-append",
            "aligned",
            "all-times",
            "same-iff",
            "same-output",
            "successor",
            "related",
            "simulation",
            "check-simulates",
            "checked",
            "reached",
            "extend-correct",
            "canonical-check",
            "table-check",
            "resume",
            "responses",
            "access-signature",
            "refines",
            "tree-count",
            "identified",
            "distinct",
            "snapshot",
            "embeds",
            "train",
            "exact-code",
            "minimal-codes",
            "reach-code",
            "lower",
            "restart",
            "every-clock",
            "bits-number",
            "number-bits",
            "roundtrip",
            "packed-memory",
            "packed-exact",
            "states",
            "bits-needed",
            "width-iff",
            "power",
            "four-reached",
            "four-checked",
            "four-tested",
            "qualify-width",
            "qualify-two",
            "instant",
            "lag-unique",
            "bit-injection",
            "lag-lower",
            "tape-upper",
            "lag-optimum",
        ),
    ),
    (
        "access",
        "theory/access/Lib.antt",
        (),
        (
            "target-path",
            "ready",
            "delivered",
            "same-duration",
            "snapshot",
            "data-bits",
            "from-machine",
            "states",
            "restrict",
            "width-iff",
            "project",
            "budget-bits",
            "quiet",
            "common-cut",
            "held-prefix",
            "held-completion",
            "held-wire",
            "completion-gap",
            "free-packing",
            "free-width",
            "linked",
            "recoded-memory",
            "recoded-correct",
            "dense-upper",
            "clear-sticky",
            "later-snapshot",
            "later-bits",
        ),
    ),
    (
        "sticky",
        "theory/sticky/Lib.antt",
        (),
        (
            "single",
            "matches",
            "reply",
            "snapshot",
            "states",
            "width",
            "project",
            "latch",
            "append",
            "factors",
            "feedback-states",
            "feedback-width",
        ),
    ),
    (
        "allocation",
        "theory/allocation/Lib.antt",
        (),
        (
            "transport",
            "impossible",
            "binary",
            "installed",
            "encoded",
            "master",
            "mask",
            "from-master",
            "necessary",
            "must-hit",
            "unavoidable",
            "scaled-dual",
            "rounded",
            "covers",
            "excluded",
            "cover-bound",
            "all-cheaper",
            "frontier",
            "fractional",
            "optimal",
            "threshold",
            "pareto",
            "joint",
        ),
    ),
    (
        "plans",
        "theory/plans/Lib.antt",
        (),
        (
            "blind",
            "bought",
            "by-exclusion",
            "costs-two",
            "cycle-price",
            "direct-price",
            "memory-best",
            "minimum-data",
            "no-capacity",
            "no-reporter",
            "one-total",
            "paid-best",
            "remembered",
            "required-at-two",
            "spare-code",
            "tri-bound",
            "undominated",
            "witness",
        ),
    ),
    (
        "scheduled",
        "theory/scheduled/Lib.antt",
        (),
        (
            "first-pass",
            "reached",
            "periodic",
            "ready",
            "valid",
            "timing",
            "due",
            "one-step",
            "rearm",
            "restart",
            "linked",
            "accurate",
            "pre-edge",
            "previous-sticky",
            "every-clock",
            "after-edge",
            "works",
            "independent",
            "from-rows",
        ),
    ),
    (
        "lags",
        "theory/lags/Lib.antt",
        (),
        (
            "delivery",
            "compose",
            "stored",
            "upper",
            "feasible",
            "previous",
            "attach",
            "separate",
            "lead",
            "late",
            "carried",
            "aligned",
            "apart",
            "packing",
            "evidence",
            "lower",
            "reflect",
            "exact",
            "opposed",
            "too-late",
            "impossible",
            "shifts",
            "optimum",
            "absent",
        ),
    ),
    (
        "stepped",
        "theory/stepped/Lib.antt",
        (),
        (
            "entry",
            "tap-agrees",
            "rearm-chain",
            "width",
            "increment",
            "rollover",
            "spare",
            "start",
            "advance",
            "ready",
            "low-index",
            "enqueue",
            "oldest",
            "compared",
            "rearm",
            "restart",
            "suffix",
            "alarm",
            "one-step",
            "active",
            "state",
            "every-clock",
            "installed",
        ),
    ),
    (
        "erasures",
        "theory/erasures/Lib.antt",
        (),
        (
            "clocks",
            "indexed",
            "carried",
            "recover",
            "upper",
            "ceiling",
            "history",
            "restrict",
            "intact",
            "affordable",
            "scope",
            "minimum",
            "width",
            "absent",
            "exact",
            "locate",
            "classify",
        ),
    ),
    (
        "ternary",
        "theory/ternary/Lib.antt",
        (),
        (
            "power",
            "pack-unpack",
            "unpack-pack",
            "indexed",
            "overwrite-correct",
            "upper",
            "empty",
            "lost-blank",
            "blank-lost",
            "returns",
            "realizable",
            "lower",
            "exact",
            "truth",
            "ambiguity",
        ),
    ),
    (
        "masked",
        "theory/masked/Lib.antt",
        (),
        ("rearm", "suffix", "alarm", "one-step", "active", "every-clock"),
    ),
    (
        "qualified",
        "theory/qualified/Lib.antt",
        (),
        (
            "compact-step",
            "rearm",
            "suffix",
            "one-step",
            "prefix",
            "every-clock",
            "covers",
            "remembered",
            "verdict",
            "installed",
            "range",
            "packed-step",
            "inserted",
            "zero-block",
            "block-step",
        ),
    ),
    (
        "qdelay",
        "theory/qdelay/Lib.antt",
        (),
        (
            "later",
            "returns",
            "apart",
            "no-collision",
            "read-order",
            "phase-time",
            "pointer",
            "in-flight",
            "registered",
            "every-clock",
            "projection",
            "trit-lane",
        ),
    ),
    (
        "cascade",
        "theory/cascade/Lib.antt",
        (),
        (
            "linear-step",
            "memory",
            "boundary",
            "column",
            "chain",
            "phase",
            "pulse",
            "sticky",
            "equivalent",
            "report",
            "example-wiring",
        ),
    ),
    (
        "flagscan",
        "theory/flagscan/Lib.antt",
        (),
        (
            "compare",
            "checked",
            "switch",
            "witnesses",
            "retained",
            "exact",
            "impossible",
            "stalled",
            "no-recovery",
            "wildcards",
            "emission",
            "previous",
            "survives",
            "preimage",
        ),
    ),
    (
        "arrivals",
        "theory/arrivals/Lib.antt",
        (),
        (
            "data-bit",
            "missing-bit",
            "logic",
            "delivered-bit",
            "one-step",
            "construct",
            "included",
            "exact",
            "event-exact",
            "due-exact",
        ),
    ),
    (
        "coverage",
        "theory/coverage/Lib.antt",
        (),
        (
            "enough",
            "required",
            "minimum",
        ),
    ),
    (
        "frontier",
        "theory/frontier/Lib.antt",
        (),
        (
            "covered",
            "succeeds",
            "distinct",
            "saturated",
            "count-agrees",
            "tape-agrees",
            "compressed",
            "move",
            "aligned",
            "success",
        ),
    ),
    (
        "columns",
        "theory/columns/Lib.antt",
        (),
        (
            "grow",
            "support",
            "gain",
            "accounting",
            "population",
            "compact",
            "equivalent",
            "lockstep",
            "padded",
            "packed-gain",
            "packed-next",
        ),
    ),
    (
        "bellman",
        "theory/bellman/Lib.antt",
        (),
        (
            "decode",
            "witness",
            "sink",
            "branch",
            "bound",
            "lower",
            "certified",
        ),
    ),
    (
        "ripple",
        "theory/ripple/Lib.antt",
        (),
        (
            "full",
            "exact",
            "population",
            "pad",
            "sound",
            "dual",
            "complete",
            "decoded",
            "projected",
        ),
    ),
    (
        "market",
        "theory/market/Lib.antt",
        (),
        (
            "inclusion",
            "monotone",
            "clipped",
            "fit",
            "offered",
            "cheapest",
            "impossible",
            "floor",
            "plateau",
        ),
    ),
    (
        "budget",
        "theory/budget/Lib.antt",
        (),
        (
            "wide",
            "narrow",
            "required",
            "enough",
            "minimum",
        ),
    ),
    (
        "wires",
        "theory/wires/Lib.antt",
        ("nat",),
        (
            "old",
            "sampled",
            "constant",
            "projected",
            "chain",
            "tap-law",
            "scope",
            "tight",
        ),
    ),
    (
        "grouped",
        "theory/grouped/Lib.antt",
        ("nat",),
        (
            "single",
            "selected",
            "paid",
            "binding",
            "necessary",
            "extract",
            "purchase",
            "price-bound",
            "excluded",
            "no-tap",
            "restricted",
            "late",
            "data-bound",
            "construct",
            "frontier",
        ),
    ),
    (
        "spacing",
        "theory/spacing/Lib.antt",
        (),
        (
            "delayed-size",
            "recurrence",
            "rank-word",
            "word-rank",
            "pending-sparse",
            "resolve-step",
            "observer-state",
            "upper",
            "binary-upper",
            "no-earlier-report",
            "prepare",
            "load",
            "compare",
            "split-pair",
            "no-latch",
            "lower",
            "bit-lower",
            "feedback-lower",
            "optimal",
            "exact-width",
            "four-clock-count",
            "quiet-path",
            "local-rules",
            "sparse-drop",
            "make-table",
            "canonical",
            "shift-correct",
            "bank-memory",
            "bank-correct",
            "storage-bound",
        ),
    ),
    (
        "potential",
        "theory/potential/Lib.antt",
        (),
        (
            "block-bound",
            "budget",
            "least-storage",
            "price",
            "finite-potential",
        ),
    ),
    (
        "ring",
        "theory/ring/Lib.antt",
        (),
        (
            "next",
            "no-collision",
            "read-order",
            "arrives",
            "preserved",
            "from-rows",
            "from-spacing",
            "sampled-clear",
            "cursor",
            "before",
            "warm",
            "write-bit",
            "in-flight",
            "registered",
            "pre-edge",
            "sticky-exact",
            "correct",
            "independent",
            "restart",
            "interrupted",
            "every-clock",
            "after-edge",
            "pointer",
            "address",
            "returns",
            "apart",
            "circular",
            "schedule",
            "pulse",
            "circular-trace",
            "startup",
            "cursor-width",
            "address-bound",
            "depth-iff",
            "adjacent",
            "raw-trace",
            "pending-bits",
            "pending-width",
        ),
    ),
    (
        "paired",
        "theory/paired/Lib.antt",
        (),
        ("read-advance", "sound", "only-retained", "preserved", "all-windows"),
    ),
    (
        "serv",
        "theory/serv/Lib.antt",
        (),
        (
            "observe",
            "resolves",
            "triangle",
            "pending",
            "insufficient",
            "single-bit",
            "encoder",
            "decoder",
            "packed-resolver",
            "monitored",
            "timing",
            "installed",
            "probes",
        ),
    ),
    (
        "ww",
        "kernel/specs/Lib.antt",
        ("nat",),
        (
            "sound",
            "dual-sound",
            "collision-hit",
            "bound-sound",
            "hidden-sound",
            "initial-sound",
            "project-sound",
            "exact-sound",
            "optimal-sound",
            "run-append",
            "prefix-exact-sound",
            "prefix-optimal-sound",
            "tape-pop",
            "tape-fork",
            "prefix-unique",
            "unique-tail",
            "tape-sound",
            "append-gate",
            "wired-snoc",
            "gates-unique",
            "append-rail",
            "live-snoc",
            "holes-snoc",
            "rails-unique",
            "bind-replay",
            "payload-unique",
            "accepted-sound",
            "recognized-sound",
            "populated",
            "read-defined",
            "concrete-answer",
            "singleton-answer",
            "append-bit",
            "matrix-empty",
            "matrix-cons",
            "bind-matrix",
            "bits-unique",
            "row-defined",
            "rows-defined",
            "matrix-sound",
            "rows-quote",
            "matrix-quote",
            "singleton-matrix",
        ),
    ),
    (
        "phase",
        "theory/phase/Lib.antt",
        ("nat",),
        ("exact-states", "exact-monitor", "unrestricted-impossible", "missing-request"),
    ),
    (
        "pulse",
        "theory/pulse/Lib.antt",
        ("nat",),
        ("exact-monitor", "unbounded", "invisible"),
    ),
    (
        "support",
        "theory/support/Lib.antt",
        (),
        (
            "raw-clause",
            "quotient-coloring",
            "support-clause",
            "widen-clause",
            "minimum-support",
            "axis-obstruction",
            "axis-minimum",
        ),
    ),
    (
        "rails",
        "theory/rails/Lib.antt",
        (),
        ("rail-sound", "rail-value", "nominal", "independent", "reconvergence"),
    ),
    (
        "transfer",
        "theory/transfer/Lib.antt",
        ("nat",),
        (
            "key-iff",
            "permits-iff",
            "word-iff",
            "args-iff",
            "intersect-column",
            "narrow-exact",
            "column-iff",
            "candidate-iff",
            "hit-iff",
            "seed-related",
            "selected-sound",
            "check-iff",
            "batch-sound",
            "direct-iff",
            "recheck-sound",
            "lowest-first",
            "winner",
            "append-candidates",
            "append-hit",
            "positive-row",
            "negative-row",
            "projection-sound",
            "vector-iff",
            "pattern-iff",
            "transfer-sound",
            "overlap-bit",
            "overlap-projection",
            "compact-checked",
            "compact-sound",
            "index-tests",
            "projected-cubes",
            "known-free",
            "guard-iff",
            "index-guard",
            "layout-trap",
            "rail-not",
            "rail-and",
            "rail-or",
            "rail-distribute",
            "rearrange",
            "common-factor",
            "group-expand",
            "factor-sound",
            "transfer-factor",
            "small-checked",
            "small-sound",
            "small-equivalent",
            "three-cover",
            "grouped-equivalent",
            "grouped-sound",
            "checked-group",
        ),
    ),
    (
        "horizon",
        "theory/horizon/Lib.antt",
        (),
        (
            "cut-exact",
            "necessary",
            "observer-iff",
            "sufficient",
            "exact-iff",
            "product-iff",
            "delay-iff",
            "shorten",
            "finite-obstruction",
            "later",
            "together-closed",
            "prefix-sound",
            "marked",
            "rank-bound",
            "rank-safe",
            "rank-sound",
            "walk-suffix",
            "finite-pair",
            "repeatable",
            "no-finite-delay",
            "least-positive",
            "immediate-iff",
            "projection-meet",
            "can-iff",
            "maximum-exact",
            "canonical-descent",
            "rank-complete",
            "rank-minimal",
            "check-iff",
            "checked-observer",
            "relabel",
            "refinement",
            "must-distinguish",
            "pipe-accepted",
            "pipe-observer",
            "output-blocker",
            "middle-blocker",
            "pipeline-iff",
            "pipeline-optimum",
            "merged-forever",
            "shifted-output",
            "expected-ranks",
        ),
    ),
    (
        "window",
        "theory/window/Lib.antt",
        (),
        (
            "obstruct",
            "decode",
            "window-iff",
            "protected",
            "checked-window",
            "shrink",
            "larger",
            "least-history",
            "pump",
            "no-finite-history",
            "no-finite-window",
            "layout",
            "complete",
            "canonical-iff",
            "force-loop",
            "lasso-iff",
            "cutoff",
            "decide-clash",
            "history-choice",
            "past-iff",
            "both-iff",
            "change-checked",
            "change-labels",
            "change-iff",
            "change-readout",
            "toggle-reset",
            "toggle-window",
        ),
    ),
    (
        "terminal",
        "theory/terminal/Lib.antt",
        (),
        (
            "length-iff",
            "terminal-iff",
            "unique",
            "run-iff",
            "sentinel",
            "finite-runs",
            "first-missing",
            "image-iff",
            "reached-bound",
            "supply",
            "required",
            "segment-iff",
            "report-index",
            "full-length",
            "eligibility",
            "terminal-budget",
            "fixed-budget",
            "terminal-deadline",
            "unbounded-deadline",
            "history-floor",
            "checked",
            "check-iff",
            "adjacency",
            "episode-checked",
            "episode-duration",
            "clear-after-one",
            "immediate",
            "immediate-history",
            "late",
            "previous-fired",
            "paid",
            "vacuity",
            "all-lengths",
        ),
    ),
    (
        "interval",
        "theory/interval/Lib.antt",
        (),
        (
            "clip-pair",
            "mask-law",
            "refinement",
            "must-hit",
            "hidden",
            "cover-bound",
            "missed-cut",
            "inward",
            "shortest",
            "unique",
            "band",
            "terminal-band",
            "interval",
            "progress",
            "packing",
            "previous",
            "next",
            "no-wait-price",
            "no-wait-shorter",
            "tail-price",
            "now-optimal",
            "later-optimal",
            "alternative",
            "tie-break",
            "request-readout",
            "response-readout",
        ),
    ),
    (
        "payload",
        "theory/payload/Lib.antt",
        (),
        (
            "carry-path",
            "carry-target",
            "carry-eligible",
            "carry-opposed",
            "carry-pair",
            "lift-decoder",
            "lift-window",
            "grounding",
            "compact",
            "include",
            "opposed-iff",
            "paired-iff",
            "detectable-iff",
            "window-iff",
            "eligible-iff",
            "retained-only",
            "works-iff",
            "best-iff",
            "earliest-iff",
            "budget-iff",
            "realize",
            "path-iff",
            "compatible-iff",
            "target-iff",
            "same-verdict",
            "tag-counterexample",
            "tied-ground",
            "capture-counterexample",
        ),
    ),
    (
        "pending",
        "theory/pending/Lib.antt",
        (),
        (
            "dot-iff",
            "reset-related",
            "additive",
            "support-step",
            "support-forever",
            "output-step",
            "output-forever",
            "trim-exact",
            "compiled",
            "all-histories",
            "raw-legal",
            "raw-last",
            "raw-advance",
            "raw-pending",
            "raw-target",
            "raw-compatible",
            "held-age",
            "no-early-hit",
            "increment-or-cap",
            "capped",
            "full-iff",
            "age-value",
            "timer-ready",
            "ready-iff",
            "ready-end",
            "real-history",
            "hit-implies-legal",
            "valid-iff",
            "alarm-iff",
            "impossible",
            "impossible-forever",
            "report-valid",
            "report-hit",
            "report-exact",
            "reset-step",
            "restart",
            "last-sample",
            "latched",
            "slot-implements",
            "every-word",
            "slot-outputs",
            "slot-exact",
            "fold-iff",
            "checked-reset",
            "checked-future",
            "checked-past",
            "checked-coefficients",
            "checked-matrix",
            "checked-hardware",
            "ranked-monitor",
            "two-registers",
            "four-words",
            "actual-edge",
            "actual-port",
            "routed-cover",
            "routed-labels",
            "routed-rank",
            "routed-exact",
            "no-instant-answer",
            "routed-samples",
        ),
    ),
    (
        "hindsight",
        "theory/hindsight/Lib.antt",
        (),
        (
            "split-target",
            "forward-exact",
            "forward-compatible",
            "backward-exact",
            "hit-exact",
            "reverse-mask",
            "event-mask",
            "nested",
            "plateau",
            "reverse-survival",
            "event-survival",
            "exact-verdict",
            "conflict-iff",
            "delay-iff",
            "ambiguous-iff",
            "sweep-eq",
            "all-clocks",
            "prefix-exact",
            "first-conflict",
            "complete-iff",
            "delayed-clear",
            "delayed-event",
            "late-conflict",
            "merge-trap",
            "future-exact",
            "past-exact",
            "crossing-exact",
            "read-exact",
            "read-project",
            "marked-exact",
            "read-support",
            "rejects-overlap",
            "oriented-decoder",
            "decoder-orientation",
            "decoder-exists",
            "shared-iff",
            "gate-iff",
            "orientation-iff",
            "proposal-agrees",
            "flags-complete",
            "obstruction",
            "neither-iff",
            "last-ambiguous",
            "both-readings",
            "reads-complete",
            "pair-trap",
            "later-reading",
            "earlier-reading",
        ),
    ),
]


def resolve(name):
    tool = shutil.which(name)
    if tool is None:
        raise SystemExit(f"Cannot find {name}")
    return Path(tool).resolve()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_receipt(report):
    """AnTT statements use references by name. Bind every emitted hash line."""
    lines = [line for line in report.splitlines() if line.startswith("-- content hash of ")]
    if not lines:
        raise SystemExit("No AnTT content hashes")
    return {
        "lines": len(lines),
        "sha256": hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest(),
    }


def run(cmd, env, folder):
    p = subprocess.run(
        check=False,
        args=cmd,
        env=env,
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if p.returncode:
        print(p.stdout[-6000:], file=sys.stderr)
        raise SystemExit(f"{cmd[0]} failed with status {p.returncode}")
    return p.stdout


def claims_in(report, names):
    """Separate --show reports without rechecking the same module closure N times."""
    if (
        not report.rstrip().endswith("passed")
        or report.splitlines().count("kernel: new") != 1
        or report.splitlines().count("kernel: proved") != 1
        or report.count(
            "not checked: 0 files with statements alone, 0 second files with the same items"
        )
        != 2
    ):
        raise SystemExit("Missing or incomplete dual-kernel verification")
    result = {}
    status = re.compile(
        r"^-- it rests on (\d+) other items; items that took an answer from native code: (\d+); axioms: none$",
        re.MULTILINE,
    )
    start = 0
    for match in status.finditer(report):
        block = report[start : match.end()]
        start = match.end()
        keys = re.findall(
            r'^-- content hash of the statement of "([^"]+)": ([a-f0-9]{64});', block, re.MULTILINE
        )
        if len(keys) != 1 or keys[0][0] in result:
            raise SystemExit("Expected a unique hash for each proved statement")
        name, key = keys[0]
        result[name] = {
            "statement": key,
            "content": content_receipt(block),
            "dependencies": int(match[1]),
            "native_items": int(match[2]),
            "axioms": [],
            "kernels": ["new", "proved"],
        }
    if list(result) != names or report.count("-- it rests on ") != len(names):
        raise SystemExit("Missing, reordered or incomplete theorem statements")
    return result


def check(args, folder):
    upstream = args.upstream.resolve()
    from deps import check_source

    check_source(upstream)
    revision = REVISION
    antt = resolve(args.antt)
    core = resolve(args.core)
    prefix = [resolve(args.runner)] if args.runner else []
    summary = {
        "upstream": revision,
        "tools": {"antt": sha(antt), "antt-core": sha(core)},
        "libraries": {},
    }
    for name, source, extensions, claims in JOBS:
        project = folder / name
        src = project / "src"
        src.mkdir(parents=True)
        cache = project / "artifacts"
        cache.mkdir()
        std = upstream / "antt" / "lib"
        mounts = {"std": str(std)}
        settings = {"name": name, "mounts": mounts}
        if extensions:
            mounts["native"] = str(std / "native")
            settings["native-extensions"] = list(extensions)
        imported = {}
        if name in ("pending", "window", "terminal", "interval", "payload"):
            # Use the same nominal History type as the rank proof, even
            # when checking only this job.
            dep = project / "horizon"
            (dep / "src").mkdir(parents=True)
            (dep / "antt-project.json").write_text(
                json.dumps({"name": "horizon", "mounts": {"std": str(std)}})
            )
            mounts["horizon"] = str(dep.resolve())
            imported = {
                dep / "src/Lib.antt": "theory/horizon/Lib.antt",
                dep / "src/History.antt": "theory/hindsight/Lib.antt",
            }
        if name in (
            "access",
            "sticky",
            "allocation",
            "plans",
            "scheduled",
            "lags",
            "stepped",
            "erasures",
            "ternary",
            "masked",
            "qualified",
            "qdelay",
            "cascade",
            "flagscan",
            "arrivals",
            "coverage",
            "frontier",
            "columns",
            "bellman",
            "ripple",
            "market",
            "budget",
            "wires",
            "grouped",
            "spacing",
            "potential",
            "ring",
            "paired",
            "serv",
        ):
            # Keep the same Mealy, Tape and Slots types as the total decoder.
            dep = project / "residual"
            (dep / "src").mkdir(parents=True)
            (dep / "antt-project.json").write_text(
                json.dumps({"name": "residual", "mounts": {"std": str(std)}})
            )
            mounts["residual"] = str(dep.resolve())
            imported = {
                dep / "src/Lib.antt": "theory/residual/Lib.antt",
                dep / "src/Observer.antt": "theory/src/Lib.antt",
                dep / "src/Counts.antt": "theory/channel/Lib.antt",
            }
        # Mount each dependency once, in order, keeping the nominal
        # horizon row type and prior proof objects shared across imports.
        chain = {
            "sticky": ("access",),
            "allocation": ("access", "sticky"),
            "plans": ("access", "sticky", "allocation"),
            "scheduled": ("access", "sticky", "allocation"),
            "lags": ("access", "sticky", "allocation", "scheduled"),
            "stepped": ("access", "sticky", "allocation", "scheduled", "lags"),
            "erasures": ("access", "sticky", "allocation", "scheduled", "lags"),
            "masked": ("access", "sticky", "allocation", "scheduled", "lags", "erasures", "stepped"),
            "ternary": ("access", "sticky", "allocation", "scheduled", "lags", "erasures"),
            "qualified": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "ternary",
                "stepped",
                "masked",
            ),
            "qdelay": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "stepped",
                "ternary",
            ),
            "cascade": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "stepped",
                "ternary",
                "masked",
                "qualified",
                "qdelay",
            ),
            "flagscan": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "stepped",
                "ternary",
                "masked",
                "qualified",
            ),
            "arrivals": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "stepped",
                "ternary",
                "masked",
                "qualified",
                "flagscan",
            ),
            "coverage": ("access", "sticky", "allocation", "scheduled", "lags", "erasures"),
            "frontier": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "coverage",
            ),
            "columns": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "coverage",
                "frontier",
            ),
            "bellman": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "coverage",
                "frontier",
            ),
            "ripple": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "coverage",
                "frontier",
                "columns",
            ),
            "market": (
                "access",
                "sticky",
                "allocation",
                "scheduled",
                "lags",
                "erasures",
                "coverage",
                "frontier",
                "columns",
                "bellman",
            ),
            "budget": ("access", "sticky", "allocation", "scheduled", "lags"),
            "wires": ("access", "sticky", "allocation", "scheduled", "lags"),
            "grouped": ("access", "sticky", "allocation", "scheduled", "lags", "budget", "wires"),
            "spacing": ("access",),
            "potential": ("access", "spacing"),
            "ring": ("access", "spacing"),
            "serv": ("access", "spacing", "ring"),
            "terminal": ("window",),
            "interval": ("window", "terminal"),
            "payload": ("window", "terminal", "interval"),
        }
        for library in chain.get(name, ()):
            dep = project / library
            (dep / "src").mkdir(parents=True)
            dependency = {"name": library, "mounts": mounts}
            if library == "wires":
                dependency["native-extensions"] = ["nat"]
                imported[dep / "src/Nand.antt"] = "kernel/specs/Lib.antt"
            (dep / "antt-project.json").write_text(json.dumps(dependency))
            mounts[library] = str(dep.resolve())
            imported[dep / "src/Lib.antt"] = f"theory/{library}/Lib.antt"
        (project / "antt-project.json").write_text(json.dumps(settings))
        bindings = {"Lib.antt": source}
        if name in ("phase", "pulse", "transfer", "wires"):
            bindings["Nand.antt"] = "kernel/specs/Lib.antt"
        if name == "residual":
            bindings["Counts.antt"] = "theory/channel/Lib.antt"
        if name in ("phase", "pulse", "residual"):
            bindings["Observer.antt"] = "theory/src/Lib.antt"
        if name == "horizon":
            bindings["History.antt"] = "theory/hindsight/Lib.antt"
        files = {src / module: path for module, path in bindings.items()} | imported
        for target, path in files.items():
            shutil.copyfile(ROOT / path, target)
        env = {**os.environ, "ANTT_CACHE_DIR": str(cache)}
        print("Checking", source, flush=True)
        output = run(
            [*prefix, antt, "check", "--arena-nodes", "4194304", "-j", "1", "src"], env, project
        )
        print(output, flush=True)
        counts = re.findall(r"(\d+) declaration\(s\) admitted, 0 rejected, 0 with holes", output)
        if len(counts) != len(bindings):
            raise SystemExit("No complete elaboration receipt")
        entry = {
            "source": source,
            "sha256": sha(src / "Lib.antt"),
            "extensions": list(extensions),
            "declarations": sum(map(int, counts)),
            "claims": {},
        }
        if len(files) > 1:
            entry["imports"] = {path: sha(target) for target, path in files.items() if path != source}
        summary["libraries"][name] = entry
        allow = [word for ext in extensions for word in ("--allow-native-ext", ext)]
        names = [f"{name}.{claim}" for claim in claims]
        show = [word for goal in names for word in ("--show", goal)]
        print(f"Running both kernels on {len(names)} statements", flush=True)
        report = run(
            [*prefix, core, "--kernel", "both", "-j", "1", *allow, *show, "--hashes", cache],
            env,
            project,
        )
        (project / "claims.txt").write_text(report)
        receipts = claims_in(report, names)
        for claim, key in zip(claims, names, strict=True):
            entry["claims"][claim] = receipts[key]
            print("Accepted", key, receipts[key]["statement"], flush=True)
        for target, path in files.items():
            if target.read_bytes() != (ROOT / path).read_bytes():
                raise SystemExit(f"{path} changed during AnTT replay")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", type=Path, default=ROOT / "build" / "rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument(
        "--runner", help="optional local Linux compatibility launcher that passes ANTT_CACHE_DIR"
    )
    p.add_argument("--out", type=Path, default=ROOT / "build" / "antt.json")
    p.add_argument("--keep", type=Path, help="fresh directory to retain the objects and logs")
    args = p.parse_args()
    if args.keep:
        args.keep.mkdir(parents=True, exist_ok=False)
        result = check(args, args.keep.resolve())
    else:
        with tempfile.TemporaryDirectory(prefix="ww-antt-") as folder:
            result = check(args, Path(folder))
    args.out.parent.mkdir(exist_ok=True, parents=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(result, f, sort_keys=True, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
