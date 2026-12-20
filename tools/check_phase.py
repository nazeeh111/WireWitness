"""Compare the AnTT phase instance with the recorded host circuit and samples."""

import hashlib
import itertools
import json
import re
from pathlib import Path

from quote import decode_price, validate_frame

if not __debug__:
    raise SystemExit("Check the phase example without Python optimization flags")

ROOT = Path(__file__).resolve().parents[1]
root = ROOT / "docs/evidence/phase"
source = ROOT / "src/wirewitness/examples/phase.sv"
antt = (ROOT / "theory/phase/Lib.antt").read_text()
transcript = (root / "closed.ww").read_bytes()
report = json.loads((root / "report.json").read_text())
experiment = json.loads((root / "experiment.json").read_text())
receipt = json.loads((root / "proof.json").read_text())
assert hashlib.sha256(source.read_bytes()).hexdigest() == report["binding"]["sources"]["phase.sv"]
assert hashlib.sha256(transcript).hexdigest() == receipt["transcript_sha256"]
print("Checked recorded source and transcript hashes")
print("Transcript SHA256", receipt["transcript_sha256"])
assert report["assume"] == [] and report["start"] == "reachable"
assert report["history"] == report["delay"] == 0
assert report["event"] == "late_request"


def pairs(text):
    return [(int(x), int(y)) for x, y in re.findall(r"\((\d+), (\d+)\)", text)]


def parse_frame(line):
    values = iter(map(int, line.split()))
    pins = [next(values) for _ in range(next(values))]
    gates = [(next(values), next(values)) for _ in range(next(values))]
    return pins, gates, next(values)


def run(pins, gates):
    bits = list(pins)
    for a, b in gates:
        bits.append(1 - bits[a] * bits[b])
    return bits


head, *lines = transcript.decode("ascii").splitlines()
assert head == "771 13" and len(lines) == 13
assert len(receipt["questions"]) == len(lines)
for line in lines:
    validate_frame(line)
assert receipt["questions"][11]["kind"] == "optimum"
assert receipt["questions"][11]["inputs"] == receipt["questions"][9]["inputs"]
shared, ledger, observer = decode_price(iter(map(int, lines.pop(11).split()[1:])), selected=True)
n, graph, legal, target_bit, available, offers = shared
assert (n, available, offers) == (7, [2, 4, 5, 6], [[3]])
assert ledger == (0, [(1, 0)], []) and observer[0] == [0]
frames = [parse_frame(line) for line in lines]
transition = pairs(antt.split("transition = [")[1].split("]")[0])
event = pairs(antt.split("event w = value [")[1].split("]")[0])
assert len(transition) == 24 and len(event) == 2
questions = receipt["questions"]
for i in [1, 2, 3, 5, 6, 7, 8]:
    assert questions[i]["inputs"] == ["false", "true", "q:6", "q:7", "q:8", "q:9", "in:0:advance"]
    assert frames[i][1][:24] == transition
for i in [9, 10]:
    assert questions[i]["inputs"] == ["false", "true", "in:0:request", "q:9", "q:6", "q:7", "q:8"]
    assert frames[i][1][:2] == event
for i, (pins, gates, goal) in enumerate(frames):
    holes = [k for k, val in enumerate(pins) if val == 2]
    for assignment in itertools.product([0, 1], repeat=len(holes)):
        values = pins.copy()
        for k, b in zip(holes, assignment, strict=True):
            values[k] = b
        assert run(values, gates)[goal] == 0, i
print("Both NAND prefixes match across the witness and closure frames")
print("All 12 recorded Boolean obligations close by exhaustive evaluation")
reach = experiment["reachability"]
rows = reach["rows"]
assert reach["registers"] == [6, 7, 8, 9]
assert [(r["state"], r["parent"]) for r in rows] == [(1, None), (2, 0), (4, 1), (8, 2)]
assert rows[0]["model"] == {} and frames[0][0] == [0, 1]
for row in rows[1:]:
    assert row["model"]["in:0:advance"]
    parent = rows[row["parent"]]["state"]
    assert all(
        row["model"][f"q:{q}"] == bool(parent & (1 << j)) for j, q in enumerate(reach["registers"])
    )
for state, advance in itertools.product(range(16), [0, 1]):
    slots = [(state >> j) & 1 for j in range(4)]
    wires = run([0, 1, *slots, advance], transition)
    target = sum(wires[k] << j for j, k in enumerate([12, 18, 24, 30]))
    assert target == ((((state << 1) & 15) | (state >> 3)) if advance else state)
print("Confirmed all 32 hold or rotate transitions and 4 predecessor records")
model = experiment["detector"]
assert model["nodes"] == [
    "early[0]@0",
    "early[1]@0",
    "early[2]@0",
    "request@0",
    [-3, -2],
    [-4, 5],
    [6, 7],
]
assert model["root"] == 8
for state, request in itertools.product(range(16), [0, 1]):
    a, b, c, d = [(state >> j) & 1 for j in range(4)]
    value = run([0, 1, request, d, a, b, c], event)[8]
    assert value == request * d
    wires = run([0, 1, request, d, a, b, c], graph)
    assert wires[legal] == (state in (1, 2, 4, 8)) and wires[target_bit] == value
    output = run([0, 1, *(wires[i] for i in available)], observer[1])[observer[2]]
    alarm = (not b and not a) and (not c and request)
    if state in (1, 2, 4, 8):
        assert value == alarm == output
print("Checked the joint question's legal domain, event, ordered observations and detector")
print("Confirmed the event on all 32 samples and the detector on all 8 reachable samples")
