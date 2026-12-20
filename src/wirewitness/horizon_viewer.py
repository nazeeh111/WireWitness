"""A standalone price curve beside the reset histories that justify it."""

from __future__ import annotations

from .common import digest, parse_json
from .spec import require
from .viewer import STATIC, archive, document, encoded

MAX_ARCHIVE = 4 * 1024 * 1024


def case(files, label=None, *, sources=None):
    r = parse_json(files["report.json"].decode())
    model = parse_json(files["horizon.json"].decode())
    require(
        r["proof"] == "rattle" and r["format"] == "wirewitness.horizon/1",
        "Expected a checked delay frontier",
    )
    moves = model["plant"]["moves"]
    menu = model["menu"]

    def bits(word):
        return "".join("1" if word >> k & 1 else "0" for k in range(len(menu["signals"])))

    # Add one illustrative legal move after a finite blocker when both
    # sides can take another step. It is never used by a lower bound.
    step = {}
    for i, (s, *_) in enumerate(moves):
        step.setdefault(s, i)
    examples = []
    for row in model["frontier"]["witnesses"]:
        paths = [row["bad"], row["clear"]]
        extra = [step.get(moves[path[-1]][3]) for path in paths]
        examples.append(extra if row["loop"] is None and None not in extra else None)
    downloads = {}
    payloads = {"project.zip": sources} if sources else {}
    if sum(map(len, files.values())) <= MAX_ARCHIVE:
        payloads["evidence.zip"] = archive(files)
    for name in ("monitor.sv", "attached.sv", "pair-1.vcd"):
        if name in files and len(files[name]) <= 256 * 1024:
            payloads[name] = files[name]
    for name, data in payloads.items():
        downloads[name] = {"data": encoded(data), "bytes": len(data), "sha256": digest(data)}
    return {
        "label": label or r["top"],
        "report": r,
        "words": [str(row[2]) + bits(row[1]) for row in moves],
        "free": bits(menu["free"]),
        "groups": list(map(bits, menu["groups"])),
        "extensions": examples,
        "downloads": downloads,
        "transcript": digest(files["closed.ww"]),
    }


def render(cases):
    return document(
        "horizon.html",
        (STATIC / "horizon.css").read_text(),
        (STATIC / "horizon.js").read_text(),
        {"cases": cases},
    )
