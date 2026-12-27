"""Self-contained presentation of certified samples and two aligned histories."""

from .common import digest
from .hindsight import NAMES
from .spec import require
from .viewer import STATIC, archive, document, encoded
from .viewer import earlier_view as matches_view

MAX_DISPLAY = 4096
MAX_ARCHIVE = 4 * 1024 * 1024


def earlier_view(saved, rebuilt):
    return matches_view(
        saved,
        rebuilt,
        {
            "78ff9b9367dc63fef0df71047949516ab478c302e55c9427b0f30dfcd69dc018",  # 0b2fab5
            "52e1e0d464691eeeb211609c6859b0d0d6a81b4dc3c492bae36336df5440b411",  # 0.7.0
            "ca4ac6d9f2be229b4d97db8a7286e140cbc4239b19165a7a3bad7337e482e810",
            "f6268b83d0436cc26cd50e812562d3a27ec6476027f444a968b1bd9ad06f7bd1",
            "b2fa34a8dcd51a86411f987fcd0896dc2d3108118aaed4d3672687b03fd1c0d4",
        },
    )


def case(scan, files, *, label=None, capture=None):
    sweep = scan.sweep
    require(scan.trees and sweep.count <= MAX_DISPLAY, "Expected a checked, displayable capture")
    names = scan.signals

    def word(value, mask=None):
        # Keep wide signal words and VCD ticks out of JavaScript numeric conversions.
        return "".join(
            "?" if mask is not None and not (mask >> j & 1) else str(value >> j & 1)
            for j in range(len(names))
        )

    physical = {}
    if scan.audit:
        # Preserve the monitor's physical lane order even when time order differs.
        physical["lanes"] = [
            {
                "pin": names.index(name),
                "age": age,
                **({"payloads": scan.audit.flips.payloads(name)} if scan.audit.flips else {}),
                "marks": "".join("01?"[v] for v in scan.marks[name]),
            }
            for name, age in scan.audit.ages.items()
        ]
    rows = []
    for i, (mask, value) in enumerate(sweep.patterns):
        decided = sweep.decided(i)
        rows.append(
            {
                "sample": i,
                "time": str(scan.times[i]),
                "word": word(value, mask),
                **({"flags": scan.audit.timeline(i)[0]} if scan.audit else {}),
                "online": NAMES[sweep.online[i]],
                "verdict": NAMES[sweep.final[i]],
                "decided_at": decided,
                "delay": None if decided is None else decided - i,
            }
        )
    pair = None
    if detail := scan.record["detail"]:
        pair = {"target": detail["target"], "end": detail["end"]}
        for key in ("clear", "failure"):
            if "fills" in detail or "events" in detail:
                pair[key] = [word(scan.witness_move(key, i)[1]) for i in range(detail["end"])]
            else:
                pair[key] = [word(scan.plant.moves[k][1]) for k in detail[key]]
    payloads = {"timeline.csv": files["timeline.csv"]}
    if sum(map(len, files.values())) <= MAX_ARCHIVE:
        payloads["evidence.zip"] = archive(files)
    if capture is not None:
        require(digest(capture) == scan.binding["capture"], "Different source capture")
        payloads["capture.vcd"] = capture
    report = scan.report()
    report["focus"]["time"] = str(report["focus"]["time"])
    if issue := report.get("flag_audit", {}).get("first_mismatch"):
        issue["time"] = str(issue["time"])
    for option in report.get("flag_audit", {}).get("single_flips", {}).get("examples", []):
        option["time"] = str(option["time"])
    return {
        "label": label or report["top"],
        "report": report,
        "signals": names,
        **physical,
        "rows": rows,
        "pair": pair,
        "downloads": {
            name: {"bytes": len(data), "sha": digest(data), "data": encoded(data)}
            for name, data in payloads.items()
        },
    }


def render(items, *, downloads=None):
    return document(
        "scan.html",
        (STATIC / "scan.css").read_text(),
        (STATIC / "scan.js").read_text(),
        {"cases": items, **({"downloads": downloads} if downloads else {})},
    )
