"""Compare imported binary control equations to every five-cycle RTL drive."""

import fixture

from wirewitness.engine import Project
from wirewitness.spec import load_project

fixture_dir = fixture.ROOT


def check(project_file, rows):
    project = Project(*load_project(fixture_dir / project_file))
    w = project.window
    c = w.circuit
    pins = [c.read(c.wires(k)[0], t) for t in range(5) for k in fixture.PANEL]
    events = [w.expr.predicate(c, t) for t in range(5)]
    if len(w.graph.names) != 15:
        raise ValueError("Unexpected reset or state inputs")

    # Pack one drive per bit in the project graph. The independent RTL bench
    # supplies observed pins and the difference between arrivals and retirements.
    def column(words, index):
        return int("".join("1" if word & (1 << index) else "0" for word in words), 2)

    inputs = {
        f"in:{t}:{k}": column(range(len(rows)), 14 - 3 * t - i)
        for t in range(5)
        for i, k in enumerate(("pulse0", "pulse1", "ready"))
    }
    full = (1 << len(rows)) - 1
    values = [0, full]

    def read(i):
        return values[i] if i > 0 else full ^ values[-i]

    for pair in w.graph.nodes[2:]:
        values.append(inputs[pair] if isinstance(pair, str) else read(pair[0]) & read(pair[1]))
    for refs, field in ((pins, 2), (events, 3)):
        expected = [int(row.split()[field], 16) for row in rows]
        for i, ref in enumerate(refs):
            wrong = read(ref) ^ column(expected, len(refs) - 1 - i)
            if wrong:
                raise ValueError(
                    f"{project_file} disagrees in field {field}, index {i}, on drive {len(rows) - wrong.bit_length():04x}"
                )
    print(
        project_file,
        project.binding["netlist"],
        len(rows),
        "drives,",
        len(rows) * (len(pins) + len(events)),
        "pin and event bits match",
    )


if __name__ == "__main__":
    rows = fixture.checked_sweep()
    for name in ("project.json", "adapted.json"):
        check(name, rows)
