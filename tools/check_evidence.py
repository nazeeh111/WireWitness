#!/usr/bin/env python3
"""Check published evidence against sources and fresh AnTT receipts.

Digests identify bytes, not the origin of a compiler. Regenerate each
receipt independently before using --compare. Never execute the files
supplied by a third party as proof of the original sources.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from runpy import run_path

from check_access_quote import subjects as bank_subjects
from check_adaptive import source
from check_antt import JOBS, sha
from check_axis import CLAIMS as AXIS_CLAIMS
from check_broadcaster import verify as phase_download
from check_cells import source as cell_source
from check_channel import source as channel_source
from check_erasure_quote import LIBRARIES as ERASURE_LIBRARIES
from check_filter_quote import CLAIMS as FILTER_CLAIMS
from check_filter_quote import LIBRARIES as FILTER_IMPORTS
from check_flag_quote import IMPORTS as FLAG_IMPORTS
from check_flag_quote import source as flag_source
from check_issued import WIDE
from check_issued import verify as issued_download
from check_lanes import verify as lane_download
from check_pipeline_quote import LIBRARIES as PIPELINE_LIBRARIES
from check_replay import mailbox, subject
from check_scan_quote import CASES as SCAN_CASES
from check_scan_quote import source as scan_source
from check_scheduled_quote import CLAIMS as SCHEDULED_CLAIMS
from check_scheduled_quote import LIBRARIES as SCHEDULED_LIBRARIES
from check_scheduled_quote import MINIMUM as SCHEDULED_MINIMUM
from check_serv_quote import CLAIMS as SERV_CLAIMS
from check_serv_quote import LIBRARIES as SERV_LIBRARIES
from check_tape import source as packed_source
from check_track import source as continuous_source
from deps import COMPILER_SHA, LIBS, REVISION, ROOT
from quote import document
from release import check_steps, checked_build
from replay_sources import assemble, hashes
from replay_sources import sources as replay_sources
from scan_bundle import source as bundled_scan_source

EVIDENCE = ROOT / "docs/evidence"


def read(file):
    return json.loads(file.read_bytes())


def ensure(condition, issue):
    if not condition:
        raise SystemExit(issue)


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def check_mutations(receipt, units):
    """Reconstruct the entire edit inventory. Running the compiler is a separate CI step."""
    # Use only this checkout's definitions, never a file from the compared build.
    script = ROOT / "tests/frames/changes.py"
    ensure(script.is_file() and script.resolve() == script, "Missing or linked replay test source")
    controls = run_path(str(script))
    source = units[controls["TARGET"]].decode()
    expected = {
        name: {
            "function": case[0],
            "phase": "theorem",
            "sha256": hash_bytes(controls["altered"](source, name).encode()),
        }
        for name, case in controls["CASES"].items()
    }
    ensure(
        expected
        and len({row["sha256"] for row in expected.values()}) == len(expected)
        and receipt
        == {
            "compiler": COMPILER_SHA,
            "upstream": REVISION,
            "units": hashes(units),
            "mutations": expected,
        },
        "Wrong replay mutation inventory, inputs or rejection phase",
    )


def archived_examples(current):
    """Retain the original producer and check the new replay independently."""
    source = EVIDENCE / "rattle-0.2.0.json"
    ensure(
        sha(source) == "f4cfa6dc4e5de526669621a373af167d19be6226ba51b6a6ce521023589cf7a0",
        "Changed build receipt from v0.2.0",
    )
    producer = read(source)["steps"][-1]["sha256"]
    fresh = read(EVIDENCE / "reader.json")
    ensure(fresh["kernel"] == current and fresh["runner"] is False, "Wrong replay checker")
    answers = {c["name"]: c for c in fresh["tests"]}
    ensure(len(answers) == len(fresh["tests"]), "Duplicated native transcript")
    outputs = {}
    for path in EVIDENCE.rglob("proof.json"):
        receipt = read(path)
        relative = path.with_name("closed.ww").relative_to(ROOT).as_posix()
        actual = answers[relative]
        expected = []
        for tree in receipt["trees"]:
            tokens = iter(tree)
            for tag in tokens:
                ensure(type(tag) is int and tag in (0, 1), "Wrong replay tag")
                expected.append(f"1 {next(tokens)}\n" if tag else "0\n")
        expected.append("CLOSED\n")
        ensure(
            receipt["kernel_sha256"] == producer
            and receipt["transcript_sha256"] == actual["input"] == sha(path.with_name("closed.ww"))
            and actual["exit"] == 0
            and len(receipt["questions"]) == len(receipt["trees"])
            and hash_bytes("".join(expected).encode()) == actual["stdout"],
            f"Mismatch between saved trees, producer and new replay for {relative}",
        )
        outputs[path.parent] = receipt
    return outputs


def scheduled_receipts(kernel):
    schedules = read(EVIDENCE / "schedules.json")
    root = ROOT / "benchmarks/allocation"
    published = read(root / "runner.json")
    data = {
        "tools": published["tools"],
        "revision": published["revision"],
        "paired": read(root / "paired.json"),
        "schedules": schedules,
    }
    ensure(
        published["tools"]["checker_sha256"] == kernel
        and hash_bytes((json.dumps(data, indent=2, sort_keys=True) + "\n").encode())
        == published["receipt"],
        "Changed comparison, scheduled proofs or producer",
    )
    ensure(
        set(schedules) == {"combined", "constrained", "feedback", "same_bits", "time"},
        "Incomplete set of scheduled quotations",
    )
    for name, receipt in schedules.items():
        point = "s3" if name in ("constrained", "same_bits") else "s2"
        ensure(
            receipt["upstream"] == REVISION
            and not receipt["extensions"]
            and receipt["inputs"]["point"] == point
            and receipt["inputs"]["rattle"] == kernel
            and set(receipt["statements"]) == set(SCHEDULED_CLAIMS + SCHEDULED_MINIMUM)
            and receipt["imports"] == {k: sha(ROOT / k) for k in SCHEDULED_LIBRARIES.values()},
            f"Changed scheduled theorem or subject for {name}",
        )
    return {f"schedules/{name}/receipt": result for name, result in schedules.items()}


def pipeline_receipts(kernel, *, losses=False):
    key = "erasure-quotes" if losses else "pipeline-quotes"
    data = read(EVIDENCE / (key + ".json"))
    pins = (
        {
            "denied": ("b3", "b4"),
            "shared": ("b4", "b5"),
            "absent": (),
            "gap": ("b3", "b5"),
            "filter": ("b2", "b3"),
        }
        if losses
        else {"denied": ("b2", "b3", "b5"), "late": (), "filter": ("b0", "b1"), "zero": ("b0",)}
    )
    libraries = ERASURE_LIBRARIES if losses else PIPELINE_LIBRARIES
    ensure(
        data["tools"]["checker_sha256"] == kernel and set(data["quotes"]) == set(pins),
        f"Incomplete {key} proof run",
    )
    for name, receipt in data["quotes"].items():
        names = {"forced", "ordered", "linked", "fits"}
        if losses:
            names.update({"exhaustive", "charge", "channels", "complete", "bounded", "physical"})
            names.add("minimum" if pins[name] else "impossible")
            if pins[name]:
                names.add("trace")
            tags = (
                "price",
                "exact",
                "accept",
                "lower",
                "optimal",
                "offered",
                "sound",
                "step",
                "sampled",
            )
            for q in pins[name]:
                names.update(f"lane-{q}-{i}" for i in range(3 if name == "shared" else 2))
        else:
            names.add("minimum" if pins[name] else "all-too-late")
            if name == "denied":
                names.add("no-tap")
            if name in ("filter", "late"):
                names.add("stale")
            tags = ("chosen", "price", "row", "sampled", "step")
        names.update(f"{tag}-{q}" for q in pins[name] for tag in tags)
        source = ROOT / (
            "integration/filters/prim_filter.sv"
            if name == "filter"
            else "src/wirewitness/examples/denied.sv"
        )
        inputs = receipt["inputs"]
        ensure(
            receipt["upstream"] == REVISION
            and receipt["extensions"] == ["nat"]
            and receipt["imports"] == {k: sha(ROOT / k) for k in libraries.values()}
            and set(receipt["statements"]) == names
            and inputs["rattle"] == kernel
            and inputs["binding"]["sources"] == {source.name: sha(source)}
            and set(inputs["monitors"]) == set(pins[name]),
            f"Changed {key} subjects or terms for {name}",
        )
        if losses and name == "denied":
            lab = read(ROOT / "integration/erasures/results.json")
            ensure(
                inputs["binding"] == lab["curve"]["binding"]
                and all(
                    inputs[k] == lab["files"]["curve/" + k] for k in ("allocation.json", "closed.ww")
                )
                and all(
                    v == lab["files"][f"curve/{p}-monitor.sv"] for p, v in inputs["monitors"].items()
                ),
                "The proof and the pulse lab use different inputs",
            )
    return {f"{key}/{k}/receipt": v for k, v in data["quotes"].items()}


RATTLE_ACTIONS = {
    "RattleLogic": 2,
    "RattleContracts": 7,
    "RattleBodies": 9,
    "RattleInterface": 7,
    "RattleTheorem": 18,
    "RattleTyping": 7,
    "RattleVerdict": 2,
    "RattlePublish": 2,
}


def check_reproved(record, kernel, reader):
    """Check static receipt identities. Regenerating the dependencies needs make reprove-release."""
    inputs = replay_sources()
    ledger = {"kernel": kernel, "replay": reader}
    required = {
        "upstream": REVISION,
        "compiler": COMPILER_SHA,
        "compiler_source": "community",
        "inputs": hashes(inputs),
        "replay_units": hashes(assemble(inputs)),
        "bazel_files": {
            k: sha(ROOT / k) for k in ("MODULE.bazel", ".bazelversion", "kernel/BUILD.bazel")
        },
        "bazel_theorems": {k: v["steps"][-2]["sha256"] for k, v in ledger.items()},
        "executables": {k: v["steps"][-1]["sha256"] for k, v in ledger.items()},
        "release_comparison": True,
    }
    ensure(
        set(record) == set(required) | {"library_theorems", "bazel_executables", "actions"}
        and all(record[k] == v for k, v in required.items())
        and record["release_comparison"] is True,
        "Fresh dependency comparison no longer matches the proof inputs and release pair",
    )
    for key, names in (("library_theorems", LIBS), ("bazel_executables", ledger)):
        ensure(
            set(record[key]) == set(names)
            and all(
                isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v) for v in record[key].values()
            ),
            f"Missing digest in {key}",
        )
    ensure(
        record["actions"] == RATTLE_ACTIONS
        and all(type(v) is int for v in record["actions"].values()),
        "Incomplete fresh Bazel action record",
    )


def check(compared=None):
    # The published project ZIPs include the original v0.8.0 notice. A
    # release credit update must not silently rewrite a measured input.
    ensure(
        sha(EVIDENCE / "NOTICE") == "0a506a2415887e1726ed4bad13769996ef04c67fc8da69878e322e7ea7de0c35",
        "Changed attribution record for the archived projects",
    )
    recorded = read(EVIDENCE / "rattle.json")
    check_steps(recorded)
    tree = {
        p.relative_to(ROOT).as_posix(): (p.read_bytes(), 0)
        for p in (ROOT / "kernel").rglob("*")
        if p.is_file() and p.suffix in (".rt", ".antt")
    }
    expected = {name: hash_bytes(data) for name, (data, _) in tree.items()}
    ensure(
        recorded["sources"] == expected,
        "Outdated Rattle source digests",
    )
    replay = read(EVIDENCE / "replay.json")
    check_steps(replay)
    components = replay_sources()
    units = assemble(components)
    ensure(
        replay["profile"] == "replay"
        and replay["sources"] == hashes(components)
        and replay["units"] == hashes(units),
        "Outdated confined replay sources or proof units",
    )
    check_reproved(read(EVIDENCE / "reprove.json"), recorded, replay)
    check_mutations(read(EVIDENCE / "replay-changes.json"), units)
    family = read(EVIDENCE / "conformance.json")
    script = ROOT / "tests/frames/conformance.py"
    ensure(script.is_file() and script.resolve() == script, "Missing or linked conformance reference")
    host = run_path(str(script))["audit"]()
    ensure(
        host == {**family, "icarus": None}
        and family["icarus"]
        == {"programs": 13824, "isolated_rows": 442368, "connected_edges": 276480},
        "Mailbox conformance counts, fixtures or response digests differ",
    )
    theory = read(EVIDENCE / "antt.json")
    ensure(
        theory["upstream"] == REVISION and set(theory["libraries"]) == {j[0] for j in JOBS},
        "Unexpected set of libraries or upstream revision",
    )
    for name, file, extensions, claims in JOBS:
        entry = theory["libraries"][name]
        if name == "instrument":
            ensure(entry.get("download") == phase_download(), "Changed two-phase download")
        if name == "lanes":
            ensure(entry.get("download") == lane_download(), "Changed recovery download")
        if name == "issued":
            ensure(entry.get("download") == issued_download(), "Changed AXI experiment download")
        if name == "wide":
            ensure(
                entry.get("download") == issued_download(slug=WIDE),
                "Changed setup experiment download",
            )
        ensure(
            entry["source"] == file
            and entry["sha256"] == sha(ROOT / file)
            and entry["extensions"] == list(extensions)
            and set(entry["claims"]) == set(claims),
            f"Stale library receipt for {name}",
        )
        for other, expected_sha in entry.get("imports", {}).items():
            ensure(sha(ROOT / other) == expected_sha, f"Stale library dependency for {name}")
        for key, claim in entry["claims"].items():
            ensure(
                claim["kernels"] == ["new", "proved"]
                and claim["axioms"] == []
                and (bool(extensions) or claim["native_items"] == 0)
                and claim["content"]["lines"] > 0,
                f"Missing two-kernel check for {name}.{key}",
            )
    samples = archived_examples(recorded["steps"][-1]["sha256"])
    for name in ("phase", "mailbox", "router/bundle", "stream_fifo/bundle", "pipeline/bundle"):
        folder = EVIDENCE / name
        ensure(folder in samples, f"Missing native receipt for {name}")
        binding = read(folder / "report.json")["binding"]
        inputs = ROOT / (
            "integration/stream_fifo" if name == "stream_fifo/bundle" else "src/wirewitness/examples"
        )
        for key, value in binding["sources"].items():
            ensure(sha(inputs / key) == value, f"Changed example source {key}")
    quoted = read(EVIDENCE / "mailbox/antt.json")
    raw = (EVIDENCE / "mailbox/closed.ww").read_bytes()
    ensure(
        quoted["transcript"] == hash_bytes(raw)
        and quoted["source"] == hash_bytes(document(raw, list(range(6)))),
        "Outdated mailbox quotation",
    )
    adaptive = read(EVIDENCE / "router/antt.json")
    model = EVIDENCE / "router/bundle/adversary.json"
    ensure(
        adaptive["adversary_sha256"] == sha(model)
        and adaptive["source"] == hash_bytes(source(read(model)).encode()),
        "Outdated read policy",
    )
    cells = read(EVIDENCE / "cells/antt.json")
    log = (EVIDENCE / "cells/rows.txt").read_bytes()
    text, claims = cell_source(log.decode())
    ensure(
        cells["observations"] == hash_bytes(log)
        and cells["upstream"] == REVISION
        and cells["source"] == hash_bytes(text.encode())
        and set(cells["statements"]) == set(claims)
        and cells["extensions"] == [],
        "Changed Boolean or unknown-value gate tables",
    )
    receipts = {"quoted": quoted, "adaptive": adaptive, "cells": cells}
    for key, build in (("replay-logic", subject), ("mailbox-stream", mailbox)):
        source_text, goals, inputs = build()
        receipt = read(EVIDENCE / f"{key}.json")
        ensure(
            receipt["inputs"] == inputs
            and receipt["source"] == hash_bytes(source_text.encode())
            and receipt["upstream"] == REVISION
            and set(receipt["statements"]) == set(goals)
            and receipt["extensions"] == ["nat"],
            f"Stale byte replay quotation {key}",
        )
        receipts[key] = receipt
    for example, key in (("stream_fifo", "tracking"), ("pipeline", "pipeline")):
        stream = read(EVIDENCE / example / "antt.json")
        table = EVIDENCE / example / "bundle/track.json"
        term, claims = continuous_source(table.read_bytes())
        ensure(
            stream["track_sha256"] == sha(table)
            and stream["source"] == hash_bytes(term.encode())
            and set(stream["statements"]) == set(claims)
            and stream["extensions"] == [],
            f"Outdated streaming proof for {example}",
        )
        receipts[key] = stream
    ranked = EVIDENCE / "recurrence"
    model = ranked / "track.json"
    table = read(EVIDENCE / "ranked-table.json")
    term, names = continuous_source(model.read_bytes())
    ensure(
        table["track_sha256"] == sha(model)
        and table["source"] == hash_bytes(term.encode())
        and set(table["statements"]) == set(names)
        and table["extensions"] == [],
        "Changed recurrence table quotation",
    )
    receipts["ranked-table"] = table
    hw = read(EVIDENCE / "fifo-arithmetic.json")
    monitor = ranked / "monitor.sv"
    text, names = continuous_source(model.read_bytes(), monitor.read_bytes())
    ensure(
        hw["source"] == hash_bytes(text.encode())
        and hw["track_sha256"] == sha(model)
        and hw["monitor_sha256"] == sha(monitor)
        and hw["extensions"] == []
        and set(hw["statements"]) == set(names)
        and {"all-codes", "all-edges", "continuous-monitor"} <= set(names)
        and all(hw["statements"][k] == v for k, v in table["statements"].items()),
        "Stale arithmetic implementation or conflicting table proof",
    )
    receipts["fifo-arithmetic"] = hw
    proof = samples[ranked]
    packed = read(EVIDENCE / "tape.json")
    text, names, meta = packed_source((ranked / "closed.ww").read_bytes(), 75)
    result = read(ROOT / "integration/recurrence/results.json")["cases"]["fifo8"]
    ensure(
        packed["source"] == hash_bytes(text.encode())
        and packed["extensions"] == ["nat"]
        and set(packed["statements"]) == set(names)
        and all(packed[k] == v for k, v in meta.items())
        and meta["transcript"] == proof["transcript_sha256"] == result["recurrence"]["closed_sha256"]
        and sha(ranked / "monitor.sv") == result["recurrence"]["rtl_sha256"]
        and result["miter"] == {**proof["questions"][75], "leaves": meta["leaves"]},
        "Changed packed gate quotation, measurement or transcript",
    )
    receipts["tape"] = packed
    for label in ("pipeline", "vector", "counter"):
        folder = EVIDENCE / "restart"
        record = read(folder / f"{label}.json")
        if label == "pipeline":
            model = EVIDENCE / "pipeline/bundle/track.json"
            monitor = model.with_name("monitor.sv")
        else:
            model = folder / f"{label}.track.json"
            monitor = folder / "monitor.sv"
            measured = read(ROOT / "integration/filters/results.json")["results"][label]
            ensure(
                measured["async_clear"]["monitor_sha256"] == sha(monitor),
                f"Different measured monitor for {label}",
            )
        term, names = continuous_source(model.read_bytes(), monitor.read_bytes())
        ensure(
            record["track_sha256"] == sha(model)
            and record["monitor_sha256"] == sha(monitor)
            and record["source"] == hash_bytes(term.encode())
            and record["extensions"] == []
            and set(record["statements"]) == set(names)
            and {"monitor-step", "continuous-monitor", "sticky-latest"} <= set(names)
            and (
                label == "pipeline" or {"spurious-alarm", "missed-event", "pulse-rearm"} <= set(names)
            ),
            f"Outdated monitor or reset theorem for {label}",
        )
        receipts["restart-" + label] = record
    experiments = read(ROOT / "integration/channel/results.json")
    ensure(experiments["native_replay"] is True, "Channel results must include native replay")
    pins = read(ROOT / "benchmarks/sources.json")
    ensure(
        experiments["sources"]
        == {
            "axis_register.v": pins["axis_register"]["sha256"],
            "picorv32.v": pins["picorv32"]["sha256"],
        },
        "Unexpected channel integration inputs",
    )
    for case in ("axis", "any", "requests", "hidden"):
        channel = EVIDENCE / "channel" / case
        folder = channel / "bundle"
        receipt = read(channel / "antt.json")
        report = read(folder / "report.json")
        table = folder / "channel.json"
        term, claims = channel_source(table.read_bytes())
        ensure(
            receipt["channel_sha256"] == sha(table)
            and receipt["source"] == hash_bytes(term.encode())
            and set(receipt["statements"]) == set(claims)
            and receipt["extensions"] == []
            and folder in samples,
            f"Outdated channel proof for {case}",
        )
        if case == "hidden":
            ensure(
                report["status"] == "hidden"
                and report["projected_rows"] == 2
                and report["width"] is None
                and not (folder / "channel.sv").exists(),
                "Expected hidden CPU pair",
            )
        else:
            measured = experiments["experiments"][case]
            ensure(
                measured["inputs"] == sha(table)
                and measured["channel_sv"] == sha(folder / "channel.sv")
                and measured["raw_sv"] == sha(folder / "raw.sv")
                and measured["rows"] == report["projected_rows"]
                and measured["raw_bits"] == len(report["raw"])
                and measured["encoded_bits"] == report["width"],
                f"Channel measurements and checked bundle differ for {case}",
            )
        sources = report["binding"]["sources"]
        if case in ("requests", "hidden"):
            ensure(
                sources == {"requests.sv": sha(ROOT / "src/wirewitness/examples/requests.sv")},
                "Changed request-interface source",
            )
        else:
            ensure(
                sources == {"axis_register.v": pins["axis_register"]["sha256"]},
                "Unexpected skid register version",
            )
        receipts["channel-" + case] = receipt
    axis = read(EVIDENCE / "channel/axis/control.json")
    saved = EVIDENCE / "channel/axis/bundle"
    ensure(
        axis["upstream"] == REVISION
        and set(axis["statements"]) == set(AXIS_CLAIMS)
        and axis["extensions"] == []
        and axis["inputs"]
        == {
            "Lib.antt": sha(ROOT / "theory/axis/Lib.antt"),
            "axis_register.v": pins["axis_register"]["sha256"],
            "control_tb.sv": sha(ROOT / "integration/channel/control_tb.sv"),
            **{f: sha(saved / f) for f in ("channel.json", "channel.sv", "raw.sv")},
        },
        "Outdated skid register control proof",
    )
    receipts["axis-control"] = axis
    scan = read(EVIDENCE / "axis_scan/antt.json")
    text, heads, subjects = scan_source()
    ensure(
        scan["extensions"] == []
        and scan["source"] == hash_bytes(text.encode())
        and set(scan["statements"]) == set(heads)
        and scan["inputs"] == subjects,
        "Outdated AXI scan proof",
    )
    for case in SCAN_CASES:
        folder = EVIDENCE / "axis_scan" / case
        ensure(folder in samples, f"Missing AXI scan transcript for {case}")
    receipts["axis-scan"] = scan
    exported = read(EVIDENCE / "axis_scan/export.json")
    text, heads, subjects = bundled_scan_source(EVIDENCE / "axis_scan/refill")
    ensure(
        exported["extensions"] == []
        and exported["source"] == hash_bytes(text.encode())
        and set(exported["statements"]) == set(heads)
        and exported["inputs"] == subjects,
        "Outdated scan export proof",
    )
    receipts["scan-export"] = exported
    windows = read(EVIDENCE / "filter-window.json")
    decisions = read(ROOT / "benchmarks/horizon/window_compact.json")["simulation"]
    ensure(
        windows["upstream"] == REVISION
        and windows["extensions"] == []
        and set(windows["statements"]) == set(FILTER_CLAIMS)
        and windows["imports"] == {f: sha(ROOT / f) for f in FILTER_IMPORTS.values()}
        and all(
            windows["inputs"][label][f] == decisions[label]["sha256"][f]
            for label in ("bypass0", "bypass1")
            for f in ("monitor.sv", "instrumented.sv")
        ),
        "Changed OpenTitan sources, hardware or statement list",
    )
    receipts["windows-proof"] = windows
    bank = read(EVIDENCE / "axi-bank.json")
    observer = read(EVIDENCE / "axi-spacing.json")
    pulse = read(ROOT / "benchmarks/residual/pulse-results.json")["profiles"]["d128cap3"]
    bank_input = bank["inputs"]["pulse"]
    bank_goals, libraries = bank_subjects(include_bank=True)
    ensure(
        bank["upstream"] == REVISION
        and not bank["extensions"]
        and bank["declarations"] == 326
        and set(bank["statements"]) == set(bank_goals)
        and observer["statements"].items() <= bank["statements"].items()
        and bank["imports"] == {k: sha(ROOT / k) for k in libraries.values()}
        and all(bank["inputs"][k] == v for k, v in observer["inputs"].items() if k != "manifest")
        and bank_input["binding"] == observer["inputs"]["binding"]
        and all(
            bank_input[k] == pulse["sha256"][k]
            for k in ("monitor.sv", "attached.sv", "horizon.json", "closed.ww")
        ),
        "Changed D4 or D128 proof inputs, RTL or statement set",
    )
    receipts["pulse/bank"] = bank
    ram = read(EVIDENCE / "axi-ram.json")
    ring = read(ROOT / "benchmarks/residual/ram-results.json")["cases"]["128"]
    goals, libraries = bank_subjects(include_bank=True, include_ram=True)
    installed = ram["inputs"]["ram"]
    ensure(
        ram["upstream"] == REVISION
        and not ram["extensions"]
        and ram["declarations"] == 427
        and set(ram["statements"]) == set(goals)
        and bank["statements"].items() <= ram["statements"].items()
        and ram["imports"] == {k: sha(ROOT / k) for k in libraries.values()}
        and all(
            ram["inputs"][k] == v for k, v in bank["inputs"].items() if k not in ("manifest", "pulse")
        )
        and all(ram["inputs"]["pulse"][k] == v for k, v in bank_input.items() if k != "manifest")
        and installed["binding"] == bank_input["binding"]
        and all(
            installed[k] == ring["sha256"][k]
            for k in ("monitor.sv", "instrumented.sv", "attached.sv", "horizon.json", "closed.ww")
        ),
        "Changed AXI RAM source, bank comparison or proof obligations",
    )
    receipts["ram/axi-ram"] = ram
    serv = read(EVIDENCE / "serv-ram.json")
    stray = read(ROOT / "integration/serv/coded.json")["compiler"]["trials"]["stray-ram"]
    ensure(
        serv["upstream"] == REVISION
        and not serv["extensions"]
        and serv["declarations"] == 54
        and set(serv["statements"]) == set(SERV_CLAIMS)
        and serv["inputs"] == {"binding": stray["binding"], **stray["sha256"]}
        and serv["imports"] == {k: sha(ROOT / k) for k in SERV_LIBRARIES.values()},
        "Changed SERV RAM implementation or statement set",
    )
    receipts["serv/quoted"] = serv
    for whole, key in ((False, "flag-local"), (True, "flag-all")):
        text, goals, inputs = flag_source(whole=whole)
        proof = read(EVIDENCE / (key + ".json"))
        imports = {} if whole else {p: sha(ROOT / p) for p in FLAG_IMPORTS.values()}
        ensure(
            proof["inputs"] == inputs
            and proof["imports"] == imports
            and proof["source"] == hash_bytes(text.encode())
            and proof["upstream"] == REVISION
            and proof["extensions"] == (["nat"] if whole else [])
            and proof["content"]["lines"] > 0
            and set(proof["statements"]) == set(goals),
            f"Stale filter recording or quotation in {key}",
        )
        receipts[key] = proof
    receipts.update(scheduled_receipts(recorded["steps"][-1]["sha256"]))
    receipts.update(pipeline_receipts(recorded["steps"][-1]["sha256"]))
    receipts.update(pipeline_receipts(recorded["steps"][-1]["sha256"], losses=True))
    for receipt in receipts.values():
        ensure(
            receipt["axioms"] == [] and receipt["kernels"] == ["new", "proved"],
            "Incomplete quotation receipt",
        )
    print("Recorded examples, proof sources and quotation digests match.")
    if compared:
        ensure(
            read(compared / "conformance.json") == family, "Fresh Icarus conformance results differ"
        )
        checked_build(
            tree,
            (compared / "wirewitness-kernel").read_bytes(),
            read(compared / "native/build.json"),
            work=compared / "native",
        )
        checked_build(
            {k: (b, 0) for k, b in components.items()},
            (compared / "wirewitness-replay").read_bytes(),
            read(compared / "stream/build.json"),
            replay=True,
            work=compared / "stream",
        )
        for name, reference in {"antt": theory, **receipts}.items():
            actual = read(compared / (name + ".json"))
            # Permit a different checker build but require identical statements
            # and dependency content. Both tools are named in the new receipt.
            strip = {"antt", "antt-core", "tools"}
            for key in strip:
                actual.pop(key, None)
                reference.pop(key, None)
            if name.startswith(("schedules/", "pipeline-quotes/", "erasure-quotes/")):
                # Verify the actual local producer separately. The original
                # producer is bound to the published comparison above.
                ensure(
                    actual["inputs"].pop("rattle") == sha(compared / "wirewitness-kernel"),
                    f"Wrong allocation checker in {name}",
                )
                reference["inputs"].pop("rattle")
            if name in ("pulse/bank", "ram/axi-ram"):
                for item in (actual, reference):
                    item["inputs"].pop("manifest")
                    item["inputs"]["pulse"].pop("manifest")
                    if name == "ram/axi-ram":
                        item["inputs"]["ram"].pop("manifest")
            if name == "windows-proof":
                # The verified manifests also bind the viewer and checker build.
                # Compare all quoted subjects, including reports, RTL and models.
                for item in (actual, reference):
                    for label in ("bypass0", "bypass1"):
                        item["inputs"][label].pop("manifest")
            ensure(actual == reference, f"Fresh {name} results differ from the published claims")
        print("Fresh kernel build and both AnTT kernels match the published claims.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compare", type=Path, help="build directory containing fresh proof receipts")
    check(p.parse_args().compare)
