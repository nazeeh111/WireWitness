"""Bind the broadcaster lower bound to the exact graph, tariff and decoded observation.

Inputs are the trusted CLI receipt and the AnTT source passed to proof replay.
This checks the quotation. The RTL import and VCD decoding remain separate.
"""

import json
import re

from check_lanes import digest, literal
from recovery_lab import ROOT, archived_files


def table_rows(table, width):
    entries = ["(" + ",".join(map(str, row)) + ")" for row in table]
    lines = [", ".join(entries[i : i + width]) for i in range(0, len(table), width)]
    return "[\n    " + ",\n    ".join(lines) + " ]"


def compare(data, quoted):
    """Return hashes only after exact correspondence at every table position."""
    source = quoted.decode("utf-8")
    graph, cert, report = data["graph"], data["levels"], data["report"]
    moves = graph["moves"]
    edges = [(s, w, t) for s, w, t, _ in moves]
    levels = [row[1:] for row in cert["levels"]]
    words = list(range(16))
    fees = [p for _, p in cert["prices"]]
    if (
        graph["start"] != 0
        or len(edges) != 188
        or len(set(edges)) != 188
        or any(not 0 <= s < 30 or not 0 <= t < 30 for s, _, t in edges)
        or sorted({w for _, w, _ in edges}) != words
        or data["words"] != words
        or data["pins"] != ["ready0", "ready1", "valid0", "valid1"]
        or [row[0] for row in cert["levels"]] != list(range(30))
        or [w for w, _ in cert["prices"]] != words
        or cert["format"] != "wirewitness.anchor/1"
        or cert["direct_limit"] != report["clock_bound_at_direct"]
        or cert["anchor"] != report["anchor_word"]
        or cert["lower"] != report["clock_lower"]
        or sum(fees) - cert["direct_limit"] * cert["direct_surcharge"] != cert["lower"]
    ):
        raise ValueError("Unexpected broadcaster graph, pin order or price")
    prior = [r for r in data["observations"] if r["source"] != "readback"]
    if prior != [{"source": 1, "edge": 39, "signal": "sticky", "value": 1, "words": [0, 13]}]:
        raise ValueError("Expected exactly the positive sticky sample at edge 39")
    # These are the three membership proofs in 'first', oldest edge first.
    if [moves[i] for i in (0, 5, 14)] != [
        [0, 0, 1, "100"],
        [1, 0, 2, "100"],
        [2, 13, 4, "001"],
    ]:
        raise ValueError("Changed reset prefix for the sticky observation")

    def one(declaration):
        if source.count("\n" + declaration + "\n") != 1:
            raise ValueError(f"AnTT and receipt differ at {declaration.split()[0]}")

    one("edges = " + table_rows(edges, 7))
    one("levels = " + table_rows(levels, 6))
    one("words = [ " + ",".join(map(str, words)) + " ]")
    one("prices = [ " + ",".join(map(str, fees)) + " ]")
    one(f"anchor-word = {cert['anchor']}")
    one(f"tax = {cert['direct_surcharge']}")
    one("first = ([ 13,0,0 ],4,")
    one("prior = [ (first,0,false) ]")
    one(f"        t exact run {cert['direct_limit']} k promise")
    one(f"    {cert['lower']} ≤ k")
    return {
        "model_sha256": digest(quoted),
        "capture_sha256": digest(data["wave"]),
        "moves": len(edges),
        "states": len(levels),
        "direct_limit": cert["direct_limit"],
        "clock_lower": cert["lower"],
    }


# Boundaries are exact bytes, never discovered by parsing the commands.
FRAMING = {
    "calls": (
        1781,
        131,
        23,
        "7f915702af639c0e2499d618e75058a2996ce8215105dc9b3832b491efa81c04",
        "6415190a3a18d14a09591f21f0d693ebff00fa3bcf217c03a736b699e7fc78ab",
    ),
    "answers": (
        74,
        72,
        16,
        "f796bc0056119e8bd4f0fad0519f88c0a3be4937181d210ed9eebf34574aeeb5",
        "c0133b79ffe08ba5bb673e9fb3f010eed8b30e83900700767c95e5e0fd0dea8c",
    ),
}


def rows(tag, data):
    left, right, count, head, tail = FRAMING[tag]
    if digest(data[:left]) != head or digest(data[-right:]) != tail:
        raise ValueError(f"Changed {tag} framing")
    body = data[left:-right]
    if body.count(b"\n") != count or not body.endswith(b"\n"):
        raise ValueError(f"Unexpected {tag} row boundary")
    return body


def quote(moves, calls, answers):
    if len(moves) != 188 or any(not re.fullmatch("[01]{3}", m[3]) for m in moves):
        raise ValueError("Expected 188 three-bit drive labels")
    # All 19 active actions use indices 0 through 35. Larger indices
    # get the invalid drive code 8 and cannot encode three binary digits.
    labels = ",".join(str(int(m[3], 2)) for m in moves[:36])
    return (
        "-- Three-bit drive values on the first 36 controller edges.\n"
        "from std.List use List, [], ◌∷◌\nfrom std.Nat use ℕ\n\n"
        f"abbrev pub inputs : List ℕ\ninputs = [ {labels} ]\n"
        + literal("calls", rows("calls", calls))
        + literal("answers", rows("answers", answers))
    ).encode()


def verify(quoted=None):
    """The browser ZIP and the model must agree with the exact elaborated literals."""
    if quoted is None:
        quoted = ROOT / "theory/instrument/Bytes.antt"
    files = archived_files((ROOT / "docs/phase.html").read_bytes(), prices="tighten.json")
    folder = ROOT / "integration/fanout"
    graph = json.loads((folder / "graph.json").read_bytes())
    report = json.loads(files["report.json"])
    wave = (folder / "capture.vcd").read_bytes()
    calls, answers = files["readback.sv"], (folder / "readings.txt").read_bytes()
    binding = report["binding"]
    if (
        binding["readback_sha256"] != digest(answers)
        or binding["vcd_sha256"] != [digest(wave)]
        or report["alarm_words"] != [7, 13]
        or report["recovery"]["direct_readings"] != 12
        or report["recovery"]["clocks"] != 23
    ):
        raise ValueError("Wrong capture, response file, clock count or learned table")
    if quote(graph["moves"], calls, answers) != quoted.read_bytes():
        raise ValueError("Instrument quotations differ from the downloaded commands or replies")
    data = {
        "graph": graph,
        "levels": json.loads(files["tighten.json"])["certificate"],
        "report": report["recovery"],
        "observations": report["observations"],
        "pins": report["pins_lsb"],
        "words": report["legal_words"],
        "wave": wave,
    }
    result = compare(data, (ROOT / "theory/broadcaster/Lib.antt").read_bytes())
    for name, body in (("calls", calls), ("answers", answers)):
        block = rows(name, body)
        result[name] = {
            "file_sha256": digest(body),
            "block_sha256": digest(block),
            "block_bytes": len(block),
        }
    return result


if __name__ == "__main__":
    print(json.dumps(verify(), sort_keys=True, indent=2))
