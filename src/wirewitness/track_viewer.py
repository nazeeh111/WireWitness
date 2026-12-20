"""Generate a portable visualization directly from checked control-table evidence."""

import re

from .common import digest
from .viewer import STATIC, archive, document, encoded


def bits(n, width):
    # JSON numbers in the browser cannot preserve arbitrary signal masks.
    return "".join("1" if (n >> i) & 1 else "0" for i in range(width))


def state_buses(circuit, registers):
    """Only complete, unsigned buses can stand in for a control-state ID.

    Yosys always puts the least significant bit first. The Verilog
    subscript at that position can be any integer and can run backwards.
    Return None only when the original viewer's numerical indices already
    describe every displayed bus exactly, preserving those offline reports.
    """
    index = {q: i for i, q in enumerate(registers)}
    names = {}
    for q in registers:
        m = re.fullmatch(r"([a-zA-Z_$][\w.$]*)\[-?\d+\]", circuit.labels.get(q, ""), re.ASCII)
        if m:
            names.setdefault(m[1], []).append(q)
    compatible = True
    rows = []
    for name, group in names.items():
        net = circuit.module["netnames"].get(name)
        if not net or net.get("signed") or len(net["bits"]) > 12 or set(net["bits"]) != set(group):
            compatible = False
            continue
        row = net["bits"]
        if any(circuit.labels[q] != f"{name}[{j}]" for j, q in enumerate(row)):
            compatible = False
        rows.append([name, [index[q] for q in row]])
    return None if compatible else rows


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
    order = state_buses(result.project.circuit, p.registers)
    if order is not None:
        config["stateBuses"] = order
    js = js.replace("/*state-order*/buses", "buses" if order is None else "D.stateBuses")
    timing = (
        "to clear memory and sticky immediately. Meet pulse width, recovery and removal timing."
        if result.async_clear and machine
        else "across a rising edge."
    )
    js = js.replace("/*clear-style*/", timing)
    return document("track.html", css, js, config)
