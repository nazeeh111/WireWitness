"""Independent fixed engineering checks for the one frozen capture.

No WireWitness import. The exhaustive oracle filters real Icarus runs by the
four front-panel signals, then compares hand-selected probes from those runs.
"""

import json
import re
from collections import Counter

from fixture import EXTRA, PANEL, ROOT, check, checked_sweep


def sample():
    """Pre-edge scalar sampling for this bench's eight declarations only."""
    header, changes = (ROOT / "dispatch.vcd").read_text().split("$enddefinitions $end")
    names = dict(re.findall(r"\$var wire 1 (\S+) (\w+) \$end", header))
    check(len(names) == 8 and set(names.values()) == {"clk", "rst_n", *PANEL, *EXTRA}, "Wires")
    blocks = re.split(r"(?m)^#(\d+)$", changes)[1:]
    state, frames = {}, []
    for time, group in zip(blocks[::2], blocks[1::2], strict=True):
        updates = {names[k]: b for b, k in re.findall(r"(?m)^([01xz])(\S+)$", group)}
        if updates.get("clk") == "1":
            check(state.get("clk") == "0", "Bad clock")
            check(state.get("rst_n") == str(int(bool(frames))), "Bad reset")
            frames.append((int(time), dict(state)))
        state.update(updates)
    check([t for t, _ in frames] == list(range(5000, 56000, 10000)), "Bad edge sequence")
    return [{k: int(s[k]) for k in (*PANEL, *EXTRA)} for _, s in frames[1:]]


def summaries(rows):
    """Use counted movement, never the DUT's internal error flags, for each answer."""
    trace = sample()
    panel = int("".join(str(s[k]) for s in trace for k in PANEL), 2)
    check(panel == 0x0444D, "Changed panel, do not apply the incident-specific deductions")
    paths = []
    for row in rows:
        name, index, front, deficit = row.decode().split()
        check(name == "TRACE", "Unexpected row type")
        if int(front, 16) == panel:
            index = int(index, 16)
            pulses = {
                (key, t): (index >> (14 - 3 * t - i)) & 1
                for t in range(5)
                for i, key in enumerate(EXTRA)
            }
            paths.append((index, pulses, int(deficit, 16) & 1))

    def inspect(reads):
        keep = [
            (x, out)
            for x, values, out in paths
            if all(values[key, t] == trace[t][key] for key, t in reads)
        ]
        check(keep, "No compatible drive")
        tally = Counter(out for _, out in keep)
        return {
            "readings": [[k, t, trace[t][k]] for k, t in reads],
            "clear": tally[0],
            "deficit": tally[1],
            "examples": {str(b): f"{next(x for x, v in keep if v == b):04x}" for b in sorted(tally)},
        }

    # Tag 0 will retire, so check the entire other channel for a fourth arrival.
    # A second manual test rules out the retiring queue as the warning source.
    actions = {
        "front": [],
        "unserved_lane": [("pulse1", t) for t in range(5)],
        "two_quiet_slots": [("pulse0", 1), ("pulse0", 2)],
        "complete": [(key, t) for key in EXTRA for t in range(5)],
    }
    return {label: inspect(readings) for label, readings in actions.items()}


if __name__ == "__main__":
    print(json.dumps(summaries(checked_sweep()), indent=2, sort_keys=True))
