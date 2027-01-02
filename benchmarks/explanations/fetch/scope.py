"""Independent SERV challenge. From a checkout run python3 -B path/to/scope.py ."""

import argparse
import hashlib
import itertools
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
BEAT = (0x800, 0x100, 0x020)
UPPER = (0x400, 0x080, 0x010)
LOW = 1
ACTUAL = 0x39C
MISSING = (0x39D, 0x31C, 0xA9C)
MASKS = [
    [sum(bits) for bits in itertools.combinations([1 << i for i in range(12)], k)] for k in range(13)
]


def require(condition, claim):
    if not condition:
        raise ValueError(claim)


def capture(wave):
    """Read the six scalar channels, grouping changes by timestamp."""
    names, now, changes = {}, None, {}
    for line in wave.read_text().splitlines():
        if line.startswith("$var "):
            _, _, width, code, pin, _ = line.split()
            require(width == "1", "Expected scalar channel")
            names[code] = pin
        elif line.startswith("#"):
            now = int(line[1:])
            changes[now] = {}
        elif line and line[0] in "01":
            changes[now][names[line[1:]]] = int(line[0])
    state, pre, post = {}, [], []
    for t, updates in changes.items():
        if updates.get("clk") == 1:
            require(state["clk"] == 0 and t == 5000 + 10000 * len(pre), "Clock mismatch")
            pre.append(state.copy())
            post.append(state | updates)
        state.update(updates)
    require([s["rst"] for s in pre] == [1, 0, 0, 0, 0], "Expected one reset")
    require(all(a["beat"] == b["beat"] for a, b in zip(pre, post)), "Hold mismatch")
    bits = "".join(str(s[k]) for s in pre[1:] for k in ("beat", "upper2", "low6"))
    require(int(bits, 2) == ACTUAL, "Unexpected capture")
    observed = ["".join(str(s["complete"]) for s in group[1:]) for group in (pre, post)]
    require(observed == ["0001", "0100"], "Panel changed")
    print("VCD pre, settled", *observed)


def sweep(root):
    folder = root / "benchmarks/explanations/fetch"
    capture(folder / "fetch.vcd")
    core = root / "integration/serv/serv_aligner.v"
    require(
        hashlib.sha256(core.read_bytes()).hexdigest()
        == "adeff8f442db6c93f48e551721146b40c398ab14dcb5b22339746329e7a24f3b",
        "Unpinned SERV",
    )
    with tempfile.NamedTemporaryFile() as binary:
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-s",
                "challenge",
                "-o",
                binary.name,
                core,
                folder / "fetch.sv",
                HERE / "scope.sv",
            ],
            check=True,
            timeout=90,
        )
        log = subprocess.check_output(["vvp", binary.name], text=True, timeout=120)
    rows, held, loose, pending = {}, {}, {}, {}
    for line in log.splitlines():
        if not line.startswith("CASE "):
            continue
        _, drive, panel, old, moving, hits, normal, wide = line.split()
        d = int(drive, 16)
        require(d == len(rows) and len(hits) == 5 and set(hits) <= {"0", "1"}, line)
        moving_hit, prior1, prior0, wider_hit, hit = [int(v) for v in hits]
        rows[d] = (panel, hit)
        if panel[0] == "1":
            held[d] = hit
        if moving == "14":
            loose[d] = moving_hit
        if old == "1":
            pending[d] = (prior0, prior1)
        if d == ACTUAL:
            require(panel == "14" and (hit, wider_hit) == (1, 0), "Data alphabet")
            require((normal, wide) == ("0000006f", "00000067"), "Unexpected fetched word")
        if d == MISSING[-1]:
            require(normal == "00000013", "Wrong alternative")
    require(len(rows) == 4096, "Incomplete simulation")
    require(pending[4] == (0, 1), "Hidden halfword")
    require(not any(d & BEAT[1] for d in pending), "Initial pending state admissible")
    require(loose[ACTUAL] == 1 and loose[MISSING[-1]] == 0, "Post-edge shortcut")
    settled = {d: v for d, (p, v) in rows.items() if p == "14"}
    require(Counter(held.values()) == {0: 576, 1: 192}, "Unexpected primary outcomes")
    require(Counter(settled.values()) == {0: 192, 1: 64}, "Unexpected settled outcomes")
    print("4096 drives. Reproduced wide data, pending halfword and moving-beat controls")
    require(len(loose) == 512 and sum(loose.values()) == 128, "Unexpected moving response")
    require({d for d in held if d & BEAT[1]} == settled.keys(), "Wrong settled histories")
    require({d for d in held if d & (BEAT[0] | BEAT[1])} == loose.keys(), "Wrong moving histories")
    return held, settled


def cheapest(rows, incident=None):
    """Brute force all coordinate sets on a given domain."""
    positive = [incident] if incident is not None else [d for d, h in rows.items() if h]
    negative = [d for d, h in rows.items() if not h]
    for group in MASKS:
        valid = []
        for mask in group:
            observations = {d & mask for d in positive}
            if all(d & mask not in observations for d in negative):
                valid.append(mask)
        if valid:
            return sorted(valid)
    raise ValueError("Unresolved outcomes")


def engineer(d, order):
    """Use the final low selector, locate the sole prior beat, then read its upper selector."""
    if d & LOW:
        return 0, 1
    for i, slot in enumerate(order[:2]):
        if d & BEAT[slot]:
            return bool(d & UPPER[slot]), i + 3
    return bool(d & UPPER[order[-1]]), 4


def proof(rows, settled):
    require(rows[ACTUAL] == 1 and all(rows[d] == 0 for d in MISSING), "Opponent labels")
    differences = [ACTUAL ^ d for d in MISSING]
    require(differences == [LOW, UPPER[1], BEAT[0] | BEAT[1]], "Disjoint lower witnesses")
    require(cheapest(rows, ACTUAL) == [0x181], "Expected unique three-cell proof")
    require(cheapest(settled, ACTUAL) == [0x081], "Expected unique two-cell proof")
    require(cheapest(rows) == [0x5B1, 0xCB1, 0xD91], "Expected three fixed solutions")
    branch = []
    for shift in reversed(range(12)):
        # After the root a depth-two subtree has at most three query nodes.
        remainder = []
        for answer in (0, 1):
            subset = {d: v for d, v in rows.items() if d >> shift & 1 == answer}
            if subset:
                remainder.append(cheapest(subset)[0].bit_count())
        branch.append(max(remainder))
    require(min(branch) > 3, "Could admit a depth-three tree")
    print("Max residual fixed probes after each root question in drive order", branch)
    for order in itertools.permutations(range(3)):
        visits = Counter()
        for d, hit in rows.items():
            guess, cost = engineer(d, order)
            require(guess == hit, "Engineer policy disagrees with RTL")
            visits[cost] += 1
        require(visits == {1: 384, 3: 128, 4: 256}, "Unexpected answer distribution")
        print("Probe order", order, "incident", engineer(ACTUAL, order)[1], "worst", max(visits))
    print("Pre-edge 3 incident, 4 worst, 6 fixed. Free settled panel 2 incident.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    proof(*sweep(parser.parse_args().root))
