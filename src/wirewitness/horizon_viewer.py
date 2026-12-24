"""A standalone price curve beside the reset histories that justify it."""

from __future__ import annotations

from .common import Budget, digest, parse_json
from .spec import require
from .viewer import STATIC, archive, document, encoded
from .viewer import earlier_view as matches_view

MAX_ARCHIVE = 4 * 1024 * 1024


# Hash the HTML, styles, script and policy with only the canonical payload removed.
# Exact shells from the original horizon and fixed-history checkpoints.
FIRST_RAM = "bf46f8211c720735d74f5755bad50c6bc654aacf94aec1b42629567527b621d0"  # 103daa9
EARLIER_SHELLS = {
    FIRST_RAM,
    "4e20bf906eb7eee59068d9cf111c12de444b58c5df230a04dfd2a802f1af7256",  # fead7f0
    "9cf6dc263187a04b6a4c49404e1d95e9571e780bc976b53c3bbb5254fe9a6310",  # ec7c3fd
    "ba603b2bebcc1848638f8008a40d9d71b8cfcd349ec86057757e5990e17c910a",  # 95d5153
    "4863190aa027fb1c49592a05926445c8edd658f6f7e052fcaa698357883a5d9a",  # first memory reports
    "fa50feb9ebd2b14229b7e551e24f546678a55e933906926f59ec55ccf359b403",  # 0.3.0
    "70e8efbe181263ac99c104d66d954e5fc3d47ae8bcdb7e6d990293b176d1b1b5",  # 05fa5a0
    "44040df29838800b350cd992f895c07d93a7ac43ee0b9b9b2045d3c375c0bf8d",  # 555b7e2
    "bdb28c3d7e41c072d1b25ca75fc46f8b9b271db47ef956e922963708bdc1973a",  # e57e519
}


def earlier_view(saved, rebuilt):
    if matches_view(saved, rebuilt, EARLIER_SHELLS):
        return True
    # Only the initial RAM renderer omitted the derived truth table.
    # Retain every other byte including the complete horizon in the ZIP.
    body = rebuilt.partition(b'id="experiment">')[2].partition(b"</script>")[0]
    if b'"handoff":' not in body:
        return False
    items = parse_json(body.decode())["cases"]
    if len(items) != 1 or not items[0].pop("handoff", None):
        return False
    return matches_view(saved, render(items), {FIRST_RAM})


def handoff(model, report):
    """Show only attainable first/next readings, including partial alphabets."""
    from .plant import pack_words
    from .temporal_code import join

    moves = model["plant"]["moves"]
    positions = {s: k for k, s in enumerate(model["menu"]["signals"])}
    pins = [positions[p["net"]] for p in report["monitor"]["pins"]]
    rows = join(moves, report["control"]["states"], pack_words(moves, pins), Budget())
    return {"encoder": model["ram"]["channel"]["encoder"], "rows": list(rows)}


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
        **({"handoff": handoff(model, r)} if "channel" in model.get("ram", {}) else {}),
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
