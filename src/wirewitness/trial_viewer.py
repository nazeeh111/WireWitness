"""Self-contained reading-deletion explorer for a certified, fixed drive."""

from __future__ import annotations

import json

from . import trial_cover
from .common import canonical, digest
from .engine import manifest
from .spec import require
from .trial_rtl import fault_monitor
from .viewer import STATIC, document, encoded, zip_files
from .viewer import earlier_view as matches_view

# Bound embedded hardware and per-reading examples separately from CLI
# evidence limits. Large trials still have all machine-readable results.
MAX_DISPLAY_BYTES = 8 << 20
MAX_DISPLAY_EDGES = 8192


def earlier_view(saved, rebuilt, record):
    # Earlier pages cannot describe a distinct-word proof. Both 0.11.0
    # and the preceding public build can describe prefix and price bounds.
    if "distinct_words" in record:
        return False
    shells = {
        "dbe527b3fb13eb7da60863031ba07e5a7a0f0bac9283dccd297d8c6a7f5cc18e",
        "fd3fc76e8683634d0f6ac71e4ddde3c420ca62cc181d2729c36b903d56bc9db5",
    }
    if record.keys().isdisjoint({"prefix_cover", "read_capacity"}):
        shells.add("c1b418d066dab7df91ca38dcc508ab0a936987cbbfd0b781fec0316dc602bac6")
    return matches_view(saved, rebuilt, shells)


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

    if (
        r.get("read_bound_method") == "prefix_cover"
        and r["alarm_family"] == "boolean"
        and len(r["legal_words"]) <= 8
        and pins <= 8
    ):
        require(r["difference_groups"] == [[w] for w in r["legal_words"]], "Wrong fault order")
        proof = json.loads(files["trial.json"])["prefix_cover"]
        choices = trial_cover.boolean_menu(len(r["legal_words"]), proof)
        if len(choices) <= 12:
            r["one_read_masks"] = choices
    if (
        r.get("read_bound_method") == "read_capacity"
        and len(r["legal_words"]) <= 32
        and len(r["readings"]) <= 24
        and pins <= 12
    ):
        prices = json.loads(files["trial.json"])["read_capacity"]
        r["read_prices"] = {"cap": prices["cap"], "fees": prices["prices"]}
    if (
        r.get("read_bound_method") == "distinct_words"
        and len(r["legal_words"]) <= 64
        and len(r["readings"]) <= 24
        and pins <= 12
    ):
        cap = r["segment_capacity"]
        r["read_prices"] = {
            "cap": cap,
            "fees": [cap if w in r["alarm_words"] else 1 for w in r["legal_words"]],
        }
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
