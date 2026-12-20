"""Local observation-channel displays derived from the same checked rows as the RTL."""

from __future__ import annotations

import shlex

from .common import digest, parse_json
from .spec import require
from .viewer import STATIC, archive, document, encoded


def case(files, sender, *, label=None, event_names=None, samples=()):
    model = parse_json(files["channel.json"].decode())
    report = parse_json(files["report.json"].decode())
    require(report["proof"] == "rattle", "An observation report requires native evidence")
    names = event_names or [f"events[{i}]" for i in reversed(range(len(model["events"])))]
    require(len(names) == len(model["events"]), "Mismatched event labels")
    code = dict(model["encoder"])
    words = set(map(tuple, model["rows"]))
    for cycle, x, y, e, c in samples:
        require(
            type(cycle) is int and (x, y, e) in words and code.get(x) == c,
            "CPU sample disagrees with the recorded code",
        )
    # Keep numbers in the JS payload small. Concrete circuit witnesses and
    # large native integer values remain unmodified inside the downloads.
    info = {
        k: report[k]
        for k in ("top", "start", "assume", "clock", "reset", "questions", "conflicts", "status")
    }
    visible = {
        k: model[k]
        for k in ("rows", "sender", "side", "width", "events", "encoder", "raw", "clique", "hidden")
    }
    contents = {}
    if sum(map(len, files.values())) <= 4 * 1024 * 1024:
        contents["evidence.zip"] = archive(files)
    for key in ("channel.sv", "raw.sv", "channel.json", "conflicts.json", "closed.ww"):
        if key in files and len(files[key]) <= 2 * 1024 * 1024:
            contents[key] = files[key]
    if model["hidden"] is not None:
        first, second = (model["witnesses"][i] for i in model["hidden"])
        visible["changes"] = [
            [name, (first >> i) & 1, (second >> i) & 1]
            for i, name in enumerate(model["inputs"])
            if (first ^ second) >> i & 1
        ]
    options = ["--send", *sender]
    if "support" in model:
        options.append("--min-inputs")
        visible.update({k: report[k] for k in ("sender_minimum", "sender_inputs")})
    if "lut4" in model:
        options.append("--lut4")
        visible["lut4"] = report["lut4"]
    for event in model["events"][1:]:
        options.extend(["--also", event])
    return {
        **info,
        **visible,
        "label": label or report["top"],
        "names": names,
        "samples": list(samples),
        "options": shlex.join(options),
        "sha": digest(files["channel.json"]),
        "files": {
            key: {"bytes": len(blob), "sha": digest(blob), "data": encoded(blob)}
            for key, blob in contents.items()
        },
    }


def render(cases):
    css = (STATIC / "track.css").read_text() + "\n" + (STATIC / "channel.css").read_text()
    js = (STATIC / "channel.js").read_text()
    return document("track.html", css, js, {"cases": cases}, channel=True)
