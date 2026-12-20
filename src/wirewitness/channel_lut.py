"""Share small Boolean predicates across the outputs of a combinational channel.

Number all inputs, then LUT outputs, from bit zero upwards. Gate input 0
selects the least significant address bit in its truth table. No output or
LUT is a state element. This is a bounded factoring heuristic.
"""

from itertools import combinations

from .channel_graph import conflicts, project, two_color
from .common import Limit
from .obligations import Network
from .spec import integer, require


def parts(model):
    """Use the original input numbering even when some positions are unavailable."""
    n, m, k = (len(model[field]) for field in ("sender", "side", "events"))
    width = model["width"]
    chosen = model["support"]["pins"] if "support" in model else range(n)
    allowed = sorted(n - 1 - i for i in chosen)
    decoder = [[(c << m) | y, e] for c, y, e in model["decoder"]]
    raw = model["raw"]
    baseline = [[(project(x, n, raw) << m) | y, e] for x, y, e in model["rows"]]
    return {
        "sender": (n, allowed, width, model["encoder"]),
        "receiver": (width + m, list(range(width + m)), k, decoder),
        "raw": (len(raw) + m, list(range(len(raw) + m)), k, baseline),
    }


def key(x, pins):
    return sum((x >> pin & 1) << j for j, pin in enumerate(pins))


def reduce_pins(rows, pins):
    """Discard a pin if the remaining projection is already functional."""
    mask = sum(1 << p for p in pins)
    for p in pins:
        trial = mask ^ (1 << p)
        seen = {}
        if all(seen.setdefault(x & trial, y) == y for x, y in rows):
            mask = trial
    return [p for p in pins if mask >> p & 1]


def factor(rows, pins, budget):
    """Replace two to four inputs with one bit. Extra retained pins may be
    shared with the local predicate, as in non-disjoint decomposition.
    """
    for size in (4, 3, 2):
        for overlap in range(5 - size):
            for dropped in combinations(pins, size):
                keep = [p for p in pins if p not in dropped]
                mask = sum(1 << p for p in keep)
                for shared in combinations(keep, overlap):
                    budget.remaining()
                    inputs = list(dropped + shared)
                    samples = [[key(x, inputs), x & mask, y] for x, y in rows]
                    graph, edges = conflicts(samples)
                    if any(x == z for x, z in edges):
                        continue
                    code, _, _ = two_color(graph, sparse=True)
                    if code is not None:
                        truth = sum(v << x for x, v in code.items())
                        return keep, inputs, truth
    return None


def capacity(pins):
    if len(pins) > 8:
        raise Limit("LUT4 factoring supports up to eight available bits per block")


def synthesize(n, pins, width, rows, budget):
    capacity(pins)
    gates = []
    used = {}

    def lut(inputs, truth):
        if len(inputs) == 1 and truth == 2:
            return inputs[0]
        index = tuple(inputs), truth
        if index not in used:
            used[index] = n + len(gates)
            gates.append([list(inputs), truth])
        return used[index]

    def output(values, available):
        keep = reduce_pins(values, available)
        if len(keep) <= 4:
            high = {key(x, keep) for x, y in values if y}
            return lut(keep, sum(1 << a for a in high))
        # Shannon expansion always progresses if no shared decomposition fits.
        *rest, pin = keep
        low, high = [output([(x, y) for x, y in values if x >> pin & 1 == i], rest) for i in (0, 1)]
        if low == high:
            return low
        return lut([low, high, pin], 0xCA)

    budget.remaining()
    pins = reduce_pins(rows, pins)
    while len(pins) > 4:
        # Avoid adding shared logic when all individual bits already fit.
        if all(len(reduce_pins([(x, e >> i & 1) for x, e in rows], pins)) <= 4 for i in range(width)):
            break
        cut = factor(rows, pins, budget)
        if cut is None:
            break
        keep, inputs, truth = cut
        ref = lut(inputs, truth)
        rows = [(x | (((truth >> key(x, inputs)) & 1) << ref), v) for x, v in rows]
        pins = [*keep, ref]

    outputs = [output([(x, e >> i & 1) for x, e in rows], pins) for i in range(width)]
    # Remove proposed predicates made redundant by the final output choices.
    live = set(outputs)
    for i in reversed(range(len(gates))):
        if n + i in live:
            live.update(gates[i][0])
    retained = []
    index = {i: i for i in range(n)}
    for i, (fanins, value) in enumerate(gates):
        if n + i in live:
            index[n + i] = n + len(retained)
            retained.append([[index[p] for p in fanins], value])
    return {"gates": retained, "outputs": [index[p] for p in outputs]}


def solve(model, budget):
    return {k: synthesize(*args, budget) for k, args in parts(model).items()}


def validate(block, n, allowed, width):
    """Keep the proposed graph topological and inside its pin boundary."""
    capacity(allowed)
    require(isinstance(block, dict) and set(block) == {"gates", "outputs"}, "Malformed LUT4 block")
    gates, outputs = block["gates"], block["outputs"]
    require(isinstance(gates, list) and len(gates) <= 256, "Invalid LUT4 count")
    require(isinstance(outputs, list) and len(outputs) == width, "Invalid LUT4 outputs")
    available = set(allowed)
    used = set()
    depths = [0] * n

    def read(pins):
        require(all(type(p) is int and p in available for p in pins), "Invalid LUT4 input reference")
        used.update(pins)

    for j, gate in enumerate(gates):
        require(isinstance(gate, list) and len(gate) == 2, "Expected LUT4 pins and truth table")
        pins, value = gate
        require(isinstance(pins, list) and len(pins) <= 4, "Expected at most four LUT inputs")
        read(pins)
        require(len(set(pins)) == len(pins), "Duplicate LUT4 pin")
        integer(value, "LUT4 mask", 0, (1 << (1 << len(pins))) - 1)
        available.add(n + j)
        depths.append(1 + max(depths[i] for i in pins) if pins else 0)
    read(outputs)
    require(all(n + i in used for i in range(len(gates))), "Unused LUT4 in proposal")
    return {"lut4": sum(bool(pins) for pins, _ in gates), "depth": max(depths, default=0)}


def lower(net, inputs, block):
    """Interpret an already well-formed DAG over NANDs. Inputs and results are MSB first."""
    wires = list(reversed(inputs))
    for pins, mask in block["gates"]:
        values = [mask >> i & 1 for i in range(1 << len(pins))]
        for p in pins:
            control = wires[p]
            values = [
                net.nand(net.nand(net.inv(control), lo), net.nand(control, hi))
                for lo, hi in zip(values[::2], values[1::2], strict=True)
            ]
        wires.append(values[0])
    return [wires[i] for i in reversed(block["outputs"])]


def check(model):
    """Bind every block, including the raw comparator, to all of its own care rows."""
    blocks = model["lut4"]
    if model["hidden"] is not None:
        require(blocks is None, "Hidden channels cannot have LUT4 hardware")
        return None, []
    jobs = parts(model)
    require(isinstance(blocks, dict) and set(blocks) == set(jobs), "Invalid set of LUT4 blocks")
    summary = {}
    problems = []

    for name, (n, allowed, width, rows) in jobs.items():
        block = blocks[name]
        summary[name] = validate(block, n, allowed, width)
        # Only the allowed positions can occur in the graph. Pinning the
        # others avoids proof work exponential in unused bus width.
        net = Network({f"{name}:{k}": 2 if k in allowed else 0 for k in range(n)})
        inputs = list(reversed(range(2, 2 + n)))
        delivered = lower(net, inputs, block)
        mask = sum(1 << k for k in allowed)

        good = net.all(
            net.nand(net.matches(inputs, x & mask), net.inv(net.matches(delivered, e)))
            for x, e in rows
        )
        problems.append(net.problem(f"Check {name} LUT4 care rows", net.inv(good)))
    return summary, problems


def expression(pins, mask):
    """Use Verilog conditional merge when a selector is X.

    A variable index into a packed truth table returns X even when
    both cofactors agree, for instance on an inactive bus.
    """
    if not pins:
        return f"1'b{mask}"
    *rest, select = pins
    size = 1 << len(rest)
    low = expression(rest, mask & ((1 << size) - 1))
    high = expression(rest, mask >> size)
    if low == high:
        return low
    if (low, high) == ("1'b0", "1'b1"):
        return select
    if (low, high) == ("1'b1", "1'b0"):
        return "~" + select
    return f"({select} ? {high} : {low})"


def emit(name, inputs, output, width, block):
    def bus(bits):
        return f"[{max(1, bits) - 1}:0]"

    connections = [f"input wire {bus(size)} {port}" for port, size in inputs]
    connections.append(f"output wire {bus(width)} {output}")
    lines = [f"module {name}(", "    " + ",\n    ".join(connections), ");"]
    parents = {pin for pins, _ in block["gates"] for pin in pins}
    # Give intermediate predicates their own hierarchy so later mapping
    # can preserve the common subexpression. No vendor primitive is needed.
    sub = []
    wires = [f"{port}[{i}]" for port, size in reversed(inputs) for i in range(size)]
    for j, (pins, truth) in enumerate(block["gates"]):
        size = 1 << len(pins)
        if not pins:
            wires.append(f"1'b{truth}")
            continue
        select = ", ".join(wires[p] for p in reversed(pins))
        mask = f"// LUT {j} · {size}'b{truth:0{size}b}"
        if len(wires) in parents:
            module = f"{name}_predicate_{j}"
            lines += [f"    wire g{j};", f"    {module} pred{j}(.x({{{select}}}),.y(g{j}));"]
            sub += [
                "",
                f"(* keep_hierarchy *) module {module}(input wire {bus(len(pins))} x, output wire y);",
                "    " + mask,
                "    assign y = " + expression([f"x[{i}]" for i in range(len(pins))], truth) + ";",
                "endmodule",
            ]
        else:
            lines.append("    " + mask)
            lines.append(f"    wire g{j} = " + expression([wires[i] for i in pins], truth) + ";")
        wires.append(f"g{j}")
    for i, p in enumerate(block["outputs"]):
        lines.append(f"    assign {output}[{i}] = {wires[p]};")
    if not width:
        lines.append(f"    assign {output}[0] = 1'b0;")
    return "\n".join([*lines, "endmodule", *sub, ""])
