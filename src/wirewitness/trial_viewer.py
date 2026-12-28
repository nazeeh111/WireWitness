"""Self-contained reading-deletion explorer for a certified, fixed drive."""

from __future__ import annotations

import json

from .common import canonical, digest
from .engine import manifest
from .spec import require
from .trial_rtl import fault_monitor
from .viewer import STATIC, document, encoded, zip_files

# Bound embedded hardware and per-reading examples separately from CLI
# evidence limits. Large trials still have all machine-readable results.
MAX_DISPLAY_BYTES = 8 << 20
MAX_DISPLAY_EDGES = 8192


def printable(files):
    return (
        sum(map(len, files.values())) <= MAX_DISPLAY_BYTES
        and json.loads(files["report.json"])["clocks"] <= MAX_DISPLAY_EDGES
    )


def case(files, binding, *, project=None, title=None, intro=None, slug="trial", clock="clk"):
    """Embed a replayable directory without the enclosing HTML or local paths."""
    require(printable(files), "Trial too large for interactive display")
    data = {k: v for k, v in files.items() if k not in ("manifest.json", "report.html")}
    r = json.loads(data["report.json"])
    receipt = json.loads(data["proof.json"])
    require(
        r["proof"] == "rattle"
        and receipt.get("replay_sha256")
        and digest(data["closed.ww"]) == receipt["transcript_sha256"],
        "Missing native experiment or transcript",
    )
    data["manifest.json"] = canonical(manifest(binding, data))
    if project is not None:
        data = {**project, **{"evidence/" + k: v for k, v in data.items()}}
    pins = len(r["pins_lsb"])
    inputs = len(r["inputs_lsb"])

    # Use strings even for narrow buses. JS Number loses bits beyond 53.
    def bits(value, width=pins):
        return format(value, f"0{width}b") if width else ""

    for reading in r["readings"]:
        reading["monitor"] = fault_monitor(pins, reading["flips"], r["alarm_words"], r["alarm_family"])
        reading["flips"] = list(map(bits, reading["flips"]))
    for step in r["steps"]:
        if step:
            step["word"] = bits(step["word"])
            step["drive"] = bits(step["drive"], inputs)
    for k in ("legal_words", "alarm_words", "post_rise_only"):
        r[k] = list(map(bits, r[k]))
    for k in ("difference_groups", "hidden_groups", "alternative_flips", "separated_flips"):
        del r[k]
    return {
        "r": r,
        "title": title or r["top"],
        "intro": intro,
        "slug": slug,
        "clock": clock,
        "bench": data[("evidence/" if project is not None else "") + "trial.sv"].decode(),
        "bundle": encoded(zip_files(data)),
        "questions": len(receipt["questions"]),
        "transcript": receipt["transcript_sha256"],
    }


def render(items, *, lab=False):
    return document(
        "drive.html",
        (STATIC / "drive.css").read_text(encoding="utf-8"),
        (STATIC / "drive.js").read_text(encoding="utf-8"),
        {"lab": lab, "items": items},
    )
