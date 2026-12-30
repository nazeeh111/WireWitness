"""Offline inspection of the evidence that determined each alarm bit."""

from __future__ import annotations

import json

from .common import digest
from .spec import require
from .trial_viewer import MAX_DISPLAY_BYTES, MAX_DISPLAY_EDGES
from .viewer import STATIC, archive, document, encoded


def printable(trial, report, files):
    clocks = len(trial.steps) + report.get("recovery", {}).get("clocks", 0)
    return (
        clocks * (len(trial.pins) + len(trial.plant.inputs)) <= MAX_DISPLAY_BYTES
        and sum(map(len, files.values())) <= MAX_DISPLAY_BYTES
        and len(trial.steps) <= MAX_DISPLAY_EDGES
        and report.get("recovery", {}).get("clocks", 0) <= MAX_DISPLAY_EDGES
    )


def model(diagnosis):
    """Use ordered binary strings even for pins or drives wider than a JS number."""
    trial = diagnosis.trial.report()
    report = diagnosis.report()
    pins, inputs = trial["pins_lsb"], trial["inputs_lsb"]

    def bits(n, labels):
        return format(n, f"0{len(labels)}b") if labels else ""

    def word(n):
        return bits(n, pins)

    def steps(rows):
        return [
            [bits(s["drive"], inputs), word(s["word"]), s["raw"], s["read"]] if s else None
            for s in rows
        ]

    def reasons(state):
        if "conflict" in state:
            return {"conflict": state["conflict"]}
        return {
            "off": {word(r["word"]): r["negative"] for r in state["forced_zero"]},
            "on": {word(r["word"]): [r["positive"], *r["negative"]] for r in state["forced_one"]},
            "free": [word(w) for w in state["free"]],
        }

    plan = report.get("recovery", {})
    data = {
        "top": trial["top"],
        "event": trial["event"],
        "assume": trial["assume"],
        "inputs": inputs,
        "pins": pins,
        "legal": list(map(word, report["legal_words"])),
        "reference": list(map(word, trial["alarm_words"])),
        "captures": [
            {**info, "samples": samples}
            for info, samples in zip(report["captures"], diagnosis.captured, strict=True)
        ],
        "steps": steps(trial["steps"]),
        "observations": [
            {k: r[k] for k in ("source", "edge", "signal", "value")} for r in report["observations"]
        ],
        "history": "history" in diagnosis.trial.project.cfg,
        "answer": report["binding"].get("readback_sha256"),
        "initial": {
            **reasons(diagnosis.initial),
            "fits": diagnosis.initial["reference_fits"],
            "count": report["initial_tables"],
        },
        "budget": report["binding"]["requested_direct"],
    }
    if plan.get("tests"):
        data["follow"] = steps(plan["steps"])
        data["price"] = {
            k: v
            for k, v in plan.items()
            if k not in ("tests", "steps", "reachable_through_zero", "test_sha256")
        }
    if "readback_sha256" in report["binding"]:
        data["final"] = {
            **reasons(report),
            "fits": report["reference_fits"],
            "count": report["matching_tables"],
        }
    return data


def render(diagnosis, files):
    require(printable(diagnosis.trial, diagnosis.summary, files), "Diagnosis too large to display")
    receipt = json.loads(files["proof.json"])
    require(
        diagnosis.trees
        and receipt.get("replay_sha256")
        and digest(files["closed.ww"]) == receipt["transcript_sha256"],
        "Missing native diagnosis or transcript",
    )
    return document(
        "recover.html",
        (STATIC / "recover.css").read_text(encoding="utf-8"),
        (STATIC / "recover.js").read_text(encoding="utf-8"),
        {
            **model(diagnosis),
            "sv": {name: encoded(b) for name, b in files.items() if name.endswith(".sv")},
            "bundle": encoded(archive(files)),
            "questions": len(receipt["questions"]),
            "transcript": receipt["transcript_sha256"],
        },
    )
