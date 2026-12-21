"""A standalone price curve beside the reset histories that justify it."""

from __future__ import annotations

from .common import digest, parse_json
from .spec import require
from .viewer import STATIC, archive, document, encoded

MAX_ARCHIVE = 4 * 1024 * 1024


# Hash the HTML, styles, script and policy with only the canonical payload removed.
# Exact shells from the original horizon and fixed-history checkpoints.
EARLIER_SHELLS = {
    "70e8efbe181263ac99c104d66d954e5fc3d47ae8bcdb7e6d990293b176d1b1b5",  # 05fa5a0
    "44040df29838800b350cd992f895c07d93a7ac43ee0b9b9b2045d3c375c0bf8d",  # 555b7e2
    "bdb28c3d7e41c072d1b25ca75fc46f8b9b271db47ef956e922963708bdc1973a",  # e57e519
}


def earlier_view(saved, rebuilt):
    """Allow only a known viewer with exactly the regenerated payload."""

    def split(page):
        before, marker, body = page.partition(b'id="experiment">')
        payload, close, after = body.partition(b"</script>")
        require(marker and close, "Invalid horizon viewer")
        return payload, digest(before + marker + close + after)

    payload, identity = split(saved)
    return identity in EARLIER_SHELLS and payload == split(rebuilt)[0]


def case(files, label=None, *, sources=None):
    r = parse_json(files["report.json"].decode())
    model = parse_json(files["horizon.json"].decode())
    require(
        r["proof"] == "rattle" and r["format"] in ("wirewitness.horizon/1", "wirewitness.horizon/2"),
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
