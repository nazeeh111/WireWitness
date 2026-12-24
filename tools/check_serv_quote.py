#!/usr/bin/env python3
"""Recheck the SERV stray-ack D64 monitor and both wrappers after native replay."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from check_access_quote import LIBRARIES as BASE
from check_access_quote import proof_report, stage_libraries
from check_quote import evidence_json, recheck
from check_residual_quote import match
from deps import REVISION, ROOT, check_source
from residual_terms import number, word
from scan_terms import bit, bits, expect
from serv_hardware import PINS, attached, flattened, monitor

from wirewitness.common import Error, canonical, digest
from wirewitness.engine import read_files

EXAMPLE = ROOT / "integration/serv"
PROJECT = "ae64464cc3f03baa5bb9be6b49bb6488a4a4dcc8b2cdcaff12f862deb7be6630"
DUT = "adeff8f442db6c93f48e551721146b40c398ab14dcb5b22339746329e7a24f3b"
TEMPLATE = Path(__file__).resolve().parents[1] / "theory/serv/Quote.antt"
LIBRARIES = {
    **BASE,
    "ring/src/Lib.antt": "theory/ring/Lib.antt",
    "serv/src/Lib.antt": "theory/serv/Lib.antt",
}
SUBJECTS = ("monitor.sv", "attached.sv", "instrumented.sv", "horizon.json", "closed.ww")
CLAIMS = [
    "plant",
    "attachment",
    "tap-order",
    "phase-step",
    "encoder",
    "decoder",
    "minimum",
    "geometry",
    "no-alias",
    "mask",
    "clear-edge",
    "update",
    "lockstep",
    "raw",
    "legal",
    "installed",
    "sampled",
]


def rows(model):
    """One equation per source phase and input. AnTT checks totality and the answers."""
    moves = model["plant"]["moves"]
    expect(isinstance(moves, list) and len(moves) == 32, "Wrong phase table size")
    table = {}
    for q, menu, hit, dest, v in moves:
        # Input bits LSB first are address[1], address[2], cycle and ack.
        number(v, 16)
        low, high, cyc, ack = (bit((v >> j) & 1) for j in range(4))
        x = f"({bit(q)}, {high}, {low}, {ack}, {cyc})"
        expect(x not in table, "Repeated plant input")
        table[x] = f"({bits(number(menu, 32), 5)}, {bit(hit)}, {bit(dest)})"
    return {
        "table": "\n".join(f"row {x} = {answer}" for x, answer in table.items()),
        "plant": "\n".join(f"plant {x} = refl" for x in table),
        "pins": "\n".join(
            f"tap-order {c} {x} = (refl, refl)" for x in table for c in ("false", "true")
        ),
        "control": "\n".join(f"phase-step {x} = (refl, refl)" for x in table),
    }


def channel(record):
    """Quote the actual codebook. Also check the fourth hardware code on all probe words."""
    send, reply = record["encoder"], record["decoder"]
    expect(
        isinstance(send, list) and len(send) == 8 and isinstance(reply, list) and len(reply) == 24,
        "Wrong SERV channel dimensions",
    )
    tx, rx = [], []
    for i, (x, m) in enumerate(send):
        expect(number(x, 8) == i, "Missing or reordered encoder word")
        tx.append(f"code {bits(x, 3)} = {word(number(m, 3), 2)}")
    for i, (m, x, b) in enumerate(reply):
        expect((number(m, 3), number(x, 8)) == divmod(i, 8), "Missing or reordered decoder word")
        rx.append(f"truth {word(m, 2)} {bits(x, 3)} = {bit(b)}")
    rx.append(f"truth {word(3, 2)} x = false")
    return {
        "code": "\n".join(tx),
        "truth": "\n".join(rx),
        "encoder": "\n".join(f"encoder {bits(x, 3)} = (refl, refl)" for x in range(8)),
        "decoder": "\n".join(
            f"decoder {word(m, 2)} {bits(x, 3)} = (refl, refl)" for m in range(4) for x in range(8)
        ),
    }


def emit(model, files):
    ram = model["ram"]
    fields = {
        **rows(model),
        **channel(ram["channel"]),
        **flattened(files["instrumented.sv"]),
        **monitor(files["monitor.sv"]),
        "attached": attached(files["attached.sv"]),
    }
    text = TEMPLATE.read_text()
    for k, v in fields.items():
        mark = f"@{k}@"
        expect(text.count(mark) == 1, f"Missing or duplicate equation {k}")
        text = text.replace(mark, v)
    expect("@" not in text, "Incomplete SERV equations")
    return text


def source(bundle):
    manifest = bundle / "manifest.json"
    expect(
        not manifest.is_symlink() and manifest.is_file() and manifest.stat().st_size <= 65536,
        "Missing or invalid manifest",
    )
    raw = manifest.read_bytes()
    binding = evidence_json(raw)["binding"]
    files = read_files(bundle, binding)
    names = (*SUBJECTS, "report.json", "proof.json")
    expect(set(names) <= files.keys(), "Expected a native SERV bundle with hardware")
    expect(
        all(len(files[name]) <= 65536 for name in ("horizon.json", "report.json", "proof.json")),
        "Oversized SERV quotation input",
    )
    cfg = evidence_json((EXAMPLE / "stray.json").read_bytes())
    expect(
        digest(canonical(cfg)) == PROJECT and digest((EXAMPLE / "serv_aligner.v").read_bytes()) == DUT,
        "Changed SERV project or DUT",
    )
    match(binding, project=PROJECT, sources={"serv_aligner.v": DUT})
    match(
        evidence_json(files["proof.json"]),
        format="wirewitness.proof/1",
        transcript_sha256=digest(files["closed.ww"]),
    )
    model = evidence_json(files["horizon.json"])
    report = proof_report(files["report.json"])
    match(model, format="wirewitness.horizon/1", lookback="finite", implement=64)
    match(
        report,
        format=model["format"],
        binding=binding,
        lookback="finite",
        implement=64,
        proof="rattle",
        semantics="sliding_window",
        sampling_phase="before_rising_edge",
        assume=[],
        **{k: cfg[k] for k in ("top", "event", "clock", "reset", "observed")},
    )
    inputs = ["in:0:" + s for s in ("i_ibus_adr[1]", PINS[0], "i_ibus_cyc", "i_wb_ibus_ack")]
    signals = ["i_ibus_adr[1]", PINS[0], "i_wb_ibus_ack", *PINS[1:]]
    match(model["plant"], inputs=inputs)
    match(model["menu"], signals=signals, free=10, groups=[16, 4, 1], prices=[1, 1, 1])
    match(
        report["control"], inputs=inputs, signals=signals, registers=["ctrl_misal"], states=2, moves=32
    )
    match(
        report["monitor"],
        kind="ram",
        valid="warm",
        delay=64,
        previous_samples=0,
        address_bits=6,
        ram_bits=64,
        register_bits=11,
        sticky_bits=1,
        state_bits=75,
        pins=[{"index": i, "oldest": 0, "net": n} for i, n in enumerate(PINS)],
        pending_code={"bits": 2, "clique": [0, 1, 4], "messages": 3, "raw_bits": 3},
    )
    match(model["ram"], address_bits=6, distance=62, stop=63)
    match(model["ram"]["channel"], width=2, clique=[0, 1, 4], hidden=None, raw=[0, 1, 2])
    return emit(model, files), {
        "binding": binding,
        "manifest": digest(raw),
        **{k: digest(files[k]) for k in names},
    }


def stage(folder, upstream, text):
    return stage_libraries(folder, upstream, text, LIBRARIES)


def proof_inputs(inputs):
    """Stable subjects shared with the downloaded experiment and benchmark."""
    return {k: inputs[k] for k in ("binding", *SUBJECTS)}


def check(args, folder):
    upstream = args.upstream.resolve()
    check_source(upstream)
    text, inputs = source(args.bundle)
    project, contents = stage(folder, upstream, text)
    cache = folder / "cache"
    cache.mkdir()
    result = recheck(project, cache, args.antt, args.core, args.runner, CLAIMS, extensions=())
    expect(source(args.bundle) == (text, inputs), "Changed SERV inputs")
    expect(all(p.read_bytes() == b for p, b in contents.items()), "Changed AnTT stage")
    imports = {p: digest(contents[folder / name]) for name, p in LIBRARIES.items()}
    expect(
        all(digest((ROOT / k).read_bytes()) == v for k, v in imports.items()), "Changed AnTT imports"
    )
    # Both the report and manifest must stay unchanged during replay.
    # Record the same proof subjects as integration/serv/run.py, avoiding
    # a dependence on routing estimates, viewer bytes or checker build.
    stable = proof_inputs(inputs)
    return {**result, "inputs": stable, "imports": imports, "upstream": REVISION}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle", type=Path)
    p.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    p.add_argument("--antt", default="antt")
    p.add_argument("--core", default="antt-core")
    p.add_argument("--runner")
    p.add_argument("--keep", type=Path, help="fresh directory for retained dual-kernel inputs")
    targets = p.add_mutually_exclusive_group()
    targets.add_argument("--out", type=Path, help="fresh dual-kernel receipt")
    targets.add_argument("--emit", type=Path, help="only stage unchecked AnTT sources")
    args = p.parse_args()
    if args.keep and args.emit:
        p.error("--emit already retains its unchecked inputs")
    for dest in (args.emit, args.out, args.keep):
        if dest and (
            dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(args.bundle.resolve())
        ):
            p.error("Choose a fresh output outside the bundle")
    try:
        if args.emit:
            text, _ = source(args.bundle)
            args.emit.mkdir(parents=True)
            project, _ = stage(args.emit.resolve(), args.upstream.resolve(), text)
            print(f"Staged {len(CLAIMS)} unchecked claims in {project}")
            return
        if args.keep:
            args.keep.mkdir(parents=True)
            report = check(args, args.keep.resolve())
        else:
            with tempfile.TemporaryDirectory(prefix="ww-serv-") as folder:
                report = check(args, Path(folder))
        text = json.dumps(report, indent=2, sort_keys=True)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (Error, OSError, ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
        raise SystemExit(f"Cannot quote SERV hardware. {exc}") from exc


if __name__ == "__main__":
    main()
