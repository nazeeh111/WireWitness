"""Generate a portable visualization directly from checked control-table evidence."""

from .common import digest
from .viewer import STATIC, archive, document, encoded


def bits(n, width):
    # JSON numbers in the browser cannot preserve arbitrary signal masks.
    return "".join("1" if (n >> i) & 1 else "0" for i in range(width))


def render(result, files):
    report = result.report()
    p = result.plant
    machine = result.record["machine"]
    chosen = result.monitor.chosen if result.monitor else []
    table = (
        [{bits(word, len(chosen)): [y, dest] for word, y, dest in row} for row in machine["table"]]
        if machine
        else []
    )
    info = {k: v for k, v in report.items() if k not in ("eda", "mapping")}
    look = result.lookback
    compact = (
        None
        if not look
        else {
            "clique": look["clique"],
            "pairs": [row[:4] for row in look["distinguishable"]],
            "cycle": look["repeat"],
            "exit": look["exit"],
        }
    )
    # Keep the viewer bounded even if a proof tree or VCD is too large to inline.
    downloads = {}
    if sum(map(len, files.values())) <= 4 * 1024 * 1024:
        zipped = archive(files)
        downloads["evidence.zip"] = {
            "bytes": len(zipped),
            "sha": digest(zipped),
            "data": encoded(zipped),
        }
    for key in (
        "monitor.sv",
        "attached.sv",
        "lookback.vcd",
        "collision.vcd",
        "track.json",
        "closed.ww",
    ):
        if key in files:
            blob = files[key]
            downloads[key] = {
                "bytes": len(blob),
                "sha": digest(blob),
                "data": encoded(blob) if len(blob) <= 2 * 1024 * 1024 else None,
            }
    config = {
        "report": info,
        "chosen": chosen,
        "free": [i for i in range(len(p.ports)) if p.free & (1 << i)],
        "states": [bits(s, len(p.registers)) for s in p.states],
        "moves": [[i, bits(w, len(p.ports)), y, k] for i, w, y, k, _ in p.moves],
        "look": compact,
        "table": table,
        "downloads": downloads,
    }
    css = (STATIC / "track.css").read_text()
    js = (STATIC / "track.js").read_text()
    return document("track.html", css, js, config)
