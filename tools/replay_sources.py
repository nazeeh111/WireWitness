"""Assemble the silent Rattle crate from shared definitions and replay-only proofs.

Pinned Rattle uses one entry file per crate. Keep the existing discovery sources
and all prior receipts intact. Both builds use the same Boolean and cost logic.
The output is plain source, retained alongside the build receipt for inspection.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("Ports", "Account", "Detector", "Basis", "Subject", "Batch")
PURE = (
    "kernel/specs/Lib.antt",
    "replay/specs/Decimal.antt",
    *(f"replay/specs/{part}.antt" for part in PARTS),
)
SOURCES = (
    *PURE,
    "replay/specs/Process.antt",
    "replay/proofs/Channels.antt",
    "tools/replay_sources.py",
    *(
        f"{crate}/{file}"
        for crate in ("kernel", "replay")
        for file in ("src/main.rt", "proofs/Lib.antt", "proofs/Invariants.antt")
    ),
)


def sources():
    return {path: (ROOT / path).read_bytes() for path in SOURCES}


def hashes(files):
    return {path: hashlib.sha256(data).hexdigest() for path, data in sorted(files.items())}


def join(*parts):
    return "\n\n".join(part.strip() for part in parts) + "\n"


def split(text, marker):
    if text.count(marker) != 1:
        raise ValueError(f"Expected a unique source boundary {marker!r}")
    return text.split(marker)


def shared_rattle(text):
    """Omit discovery, printing and legacy frame dispatch from the replay program."""
    blocks = []
    for start, stop in (
        ("// Discovery may omit", "ghost { from std.List use reverse };"),
        ("// The monitor graph lives", "// Batch reads the vector"),
        ("#[unconfined]\nfn emit(", "// Search and payment still"),
        ("#[unconfined]\nfn one(", "// Start from the forward"),
    ):
        keep, more = split(text, start)
        blocks.append(keep)
        text = stop + split(more, stop)[1]
    blocks.append(split(text, "#[unconfined]\nfn batch(")[0])
    return join(*blocks)


def specification(files, *, process=False):
    """The standalone AnTT check uses exactly the pure portion of the Rattle spec."""
    imports, decimal = files["replay/specs/Decimal.antt"].decode().split("\n\n", 1)
    body = join(
        files["kernel/specs/Lib.antt"].decode(),
        decimal,
        *(files[f"replay/specs/{name}.antt"].decode() for name in PARTS),
    )
    if process:
        extra, status = files["replay/specs/Process.antt"].decode().split("\n\n", 1)
        imports = join(imports, extra)
        body = join(body, status)
    return join(imports, body)


def proofs(files, name):
    module, shared = files[f"kernel/proofs/{name}.antt"].decode().split("\n\n", 1)
    imports, extra = files[f"replay/proofs/{name}.antt"].decode().split("\n\n", 1)
    if name == "Lib":
        tactic = "pub ruleset default_tactic = ("
        shared, rules = split(shared, tactic)
        extra = join(extra, tactic + "replay_rules,\n    " + rules)
    return join(module, imports, shared, extra)


def assemble(files):
    main = join(
        shared_rattle(files["kernel/src/main.rt"].decode()), files["replay/src/main.rt"].decode()
    )
    if "#[unconfined]" in main or main.count("fn main(") != 1:
        raise ValueError("Replay must have a single confined entry point")
    return {
        "src/main.rt": main.encode(),
        "specs/Lib.antt": specification(files, process=True).encode(),
        "proofs/Lib.antt": proofs(files, "Lib").encode(),
        "proofs/Invariants.antt": proofs(files, "Invariants").encode(),
        "proofs/Channels.antt": files["replay/proofs/Channels.antt"],
    }


def write_units(units, directory):
    directory.mkdir(parents=True, exist_ok=False)
    for path, data in units.items():
        output = directory / path
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as f:
            f.write(data)
