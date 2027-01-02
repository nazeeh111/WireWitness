"""Bind the checked AnTT examples to the published, chronological samples.

This is a host check of the transcription. It does not prove the VCD parser
or Verilog front end. The Icarus studies regenerate the source traces and
the native checks separately consume the reconstructed hardware questions.
"""

import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "benchmarks/explanations"


def require(ok, what):
    if not ok:
        raise ValueError(what)


def load(path):
    return json.loads(path.read_bytes())


def boolean(bit):
    require(bit in ("0", "1"), "A quoted fact must be binary")
    return "true" if bit == "1" else "false"


def word(bits):
    return "(" + ",".join(map(boolean, bits)) + ")"


def match(library, lines):
    """Compare complete declarations, including the order of the samples."""
    file = ROOT / "theory" / library / "Lib.antt"
    text = file.read_text()
    for line in lines:
        require(text.splitlines().count(line) == 1, f"{library} does not quote {line}")
    return text


def samples(file, *, n, reset="rst", first=5000, step=10000):
    """Independent reader restricted to these four Icarus scalar dumps."""
    head, body = file.read_text().split("$enddefinitions $end")
    require(re.search(r"\$timescale\s+1ps\s+\$end", head), "Unexpected time unit")
    pins = re.findall(r"^\$var (?:wire|reg) 1 (\S+) (\w+) \$end$", head, re.MULTILINE)
    names = dict(pins)
    require(len(names) == len(pins) == len(set(names.values())) == head.count("$var "), "Aliased dump")
    groups = re.split(r"(?m)^#(\d+)$", body)[1:]
    state, edges = {}, []
    active = "0" if reset.endswith("_n") else "1"
    last = -1
    for time, block in zip(groups[::2], groups[1::2], strict=True):
        require(int(time) > last, "Timestamp order")
        last = int(time)
        delta = {}
        for line in block.splitlines():
            if line and line[0] in "01zx":
                key = names[line[1:]]
                require(key not in delta, "Expected a single update")
                delta[key] = line[0]
        if delta.get("clk") == "1":
            require(
                state.get("clk") == "0" and (state[reset] == active) == (not edges), "Clock or reset"
            )
            require(last == first + step * len(edges), "Edge time changed")
            edges.append((dict(state), state | delta))
        state.update(delta)
    require(len(edges) == n + 1, "Wrong length")
    return [{k: "".join(pair[i][k] for pair in edges[1:]) for k in names.values()} for i in (0, 1)]


def bind():
    for folder in (
        CASES / "fetch",
        CASES / "drain",
        CASES / "readback",
        ROOT / "integration/event_queue",
    ):
        for entry in (folder / "SHA256SUMS").read_text().splitlines():
            digest, name = entry.split()
            require(
                hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest, f"Changed {name}"
            )

    # D,V are downstream ready,valid. R,S are upstream ready,valid.
    axis = ROOT / "integration/axis_scan"
    pre, _ = samples(axis / "refill.vcd", n=8, first=1000, step=3000)
    protocol = load(axis / "protocol.json")
    facts = [
        f"quote {k}{t} = ({t},{k},{boolean(b)})"
        for t in range(8)
        for k, net in protocol["pins"].items()
        if (b := pre[net][t]) in "01"
    ]
    text = match("refill", [*facts, "chosen = [ D5, D6, S6, D7 ]"])
    require(
        len(facts) == 28 and len(re.findall(r"(?m)^quote [DVRS]\d+ =", text)) == 28, "Incorrect masks"
    )
    drive = protocol["cases"]["refill"]["sd"].split()
    require(
        "actual = sd [ " + ", ".join(map(word, drive)) + " ]" in " ".join(text.split()),
        "AXI input order",
    )

    # The line VCD is regenerated and byte-checked in the independent line sweep.
    origin = load(CASES / "line/first.json")
    line = load(CASES / "line/reference.json")
    require(line["capture_sha256"] == origin["capture_sha256"], "Line VCD changed")
    bits = line["readings"]
    require(len(bits) == 40, "Line count")
    rows = [bits[i : i + 5] for i in range(0, 40, 5)]
    text = match("lastpixel", [f"quote t{t} = {word(row)}" for t, row in enumerate(rows)])
    drive = [row[:2] for row in rows]
    require(
        "actual = drive [ " + ", ".join(map(word, drive)) + " ]" in " ".join(text.split()),
        "Line input order",
    )

    pre, _ = samples(ROOT / "integration/event_queue/dispatch.vcd", n=5, reset="rst_n")
    panel = ("ready", "valid", "tag", "warning")
    quote = [f"quote t{t} = " + word([pre[k][t] for k in panel]) for t in range(5)]
    a, b = pre["pulse0"], pre["pulse1"]
    match("dispatch", [*quote, f"actual = ({word(a)},{word(b)})", "chosen = [ (A,t1), (A,t2) ]"])
    require(a == "10001" and b == "11101", "Changed queue incident")
    match(
        "incident",
        [
            "quiet t0 = true",
            "quiet t4 = true",
            "quiet _ = false",
            "pulse g3 t3 = false",
            "pulse _ _ = true",
            "actual = (quiet,pulse g3)",
        ],
    )
    match("queue", ["pub actual : view D.actual ≡ I.actual"])

    pre, post = samples(CASES / "fetch/fetch.vcd", n=4)
    require(
        pre["complete"] == "0001" and post["complete"] == "0100" and pre["beat"] == post["beat"],
        "Changed SERV panel or hold",
    )
    readings = ",".join(word(pre[p]) for p in ("beat", "upper2", "low6"))
    match(
        "fetchcase",
        [
            f"actual u = (u,{readings})",
            "Fits x = panel x ≡ (false,false,false,true)",
            "chosen = [ (beat,t1), (upper2,t1), (low6,t3) ]",
            "data-only = [ (upper2,t1), (low6,t3) ]",
        ],
    )

    pre, post = samples(CASES / "readback/readback.vcd", n=4)
    match(
        "readback",
        [
            f"blocked = {word(pre['blocked'])}",
            f"observed = {word(pre['seen'])}",
            f"actual = ({word(pre['slot'])},{word(pre['mark'])})",
            "chosen = [ s0, s3, m1 ]",
        ],
    )
    require(post["seen"] == "1111" and pre["slot"][-1] == post["slot"][-1], "Changed RAM sampling")

    pre, post = samples(CASES / "drain/drain.vcd", n=4)
    require(
        pre["empty"] == "1000" and pre["full"] == "0000" and post["empty"] == "0001", "FIFO status"
    )
    match("writes", ["cell slot = MUX (input (old slot)) datum (AND (line slot) (input enable))"])
    require(load(CASES / "drain/installed.json")["late"]["incident"] == "certain", "FIFO guard")


if __name__ == "__main__":
    bind()
    print(
        "Sample quotations match the AXI, line, queue, SERV and readback records. FIFO phases agree."
    )
