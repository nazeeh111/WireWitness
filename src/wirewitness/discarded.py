"""Validate statically discarded operand cones before any X optimization.

The DUT still comes from the ordinary -noopt / setundef lowering. Only
the RHS diagnostic that Yosys explicitly reports as a single-bit X can
be discharged. Other selections and nonconstant powers stay unsupported.
"""

import re
from collections import Counter, defaultdict

from .common import Error
from .spec import require

_RANGE = re.compile(
    r"(input[0-9]+\.sv:[0-9]+): Warning: Range(?: \[-?\d+:-?\d+\])? select out "
    r"of bounds on signal .+: Setting (?:result bit|1 LSB bits) to undef\."
)


def _literal(word, signed):
    if not 0 < len(word) <= 64 or not set(word) <= {"0", "1"}:
        return None
    value = int("".join(reversed(word)), 2)
    return value - (1 << len(word)) if signed and word[-1] == "1" else value


def _known(module):
    """Exact-width closed arithmetic only, never data-dependent simplification."""
    facts = {}
    cells = module["cells"].values()
    drivers = Counter(
        bit
        for port in module["ports"].values()
        if port["direction"] != "output"
        for bit in port["bits"]
    )
    for c in cells:
        for k, bits in c["connections"].items():
            if c.get("port_directions", {}).get(k) != "input":
                drivers.update(bits)
    pending = [c for c in cells if c["type"] in ("$pow", "$sub", "$add", "$lt")]
    for _ in range(8):
        before = len(facts)
        for c in pending:
            io, params, op = c["connections"], c["parameters"], c["type"]
            width = len(io["A"])
            if not 0 < width <= 64 or len(io["B"]) != width:
                continue
            if len(io["Y"]) != (1 if op == "$lt" else width):
                continue
            if params["A_SIGNED"] != params["B_SIGNED"]:
                continue
            signed = int(params["A_SIGNED"], 2)
            a, b = (_literal([facts.get(i, i) for i in io[port]], signed) for port in "AB")
            if a is None or b is None:
                continue
            if op == "$pow":
                if a != 2 or not 0 <= b < width:
                    continue
                value = 1 << b
            else:
                value = {"$sub": a - b, "$add": a + b, "$lt": int(a < b)}[op]
            for j, wire in enumerate(io["Y"]):
                require(type(wire) is int and drivers[wire] == 1, "Ambiguous constant driver")
                v = str((value >> j) & 1)
                require(facts.setdefault(wire, v) == v, "Conflicting constant drivers")
        if before == len(facts):
            break
    for c in cells:
        if c["type"] == "$pow":
            where = c["attributes"].get("src", "unknown location")
            require(
                all(b in facts for b in c["connections"]["Y"]), f"Unsupported cell $pow at {where}"
            )
    return facts


def _dead(module, constants):
    """An unused mux arm is dead. Propagate that fact backwards only
    when *every* use of an unnamed intermediate is already dead.
    """
    public = {
        bit
        for section in ("ports", "netnames")
        for v in module[section].values()
        if not v.get("hide_name")
        for bit in v["bits"]
    }
    users = defaultdict(set)
    dead = set()
    pure = []
    for name, c in module["cells"].items():
        io = c["connections"]
        for port, signals in io.items():
            if c.get("port_directions", {}).get(port) != "output":
                for bit in signals:
                    users[bit].add((name, port))
        if c["type"] == "$mux":
            (s,) = io["S"]
            control = constants.get(s, s)
            if control in ("0", "1"):
                dead.add((name, "A" if control == "1" else "B"))
        if c["type"] in ("$and", "$or", "$xor", "$not", "$mux"):
            pure.append((name, io))
    for _ in range(8):
        before = len(dead)
        for name, io in pure:
            if all(bit not in public and users[bit] and users[bit] <= dead for bit in io["Y"]):
                dead.update((name, k) for k in io if k != "Y")
        if len(dead) == before:
            break
    return dead


def _warning_modules(modules, warnings):
    """Line numbers alone cannot distinguish two instances of a generator."""
    spans = {}
    for label, module in modules.items():
        src = module["attributes"].get("src", "")
        match = re.fullmatch(r"(input[0-9]+\.sv):(\d+)\.\d+-(\d+)\.\d+", src)
        if not match:
            raise Error(warnings[0][0])
        spans[label] = (match[1], int(match[2]), int(match[3]))

    owners = defaultdict(Counter)
    for warning in warnings:
        path, line = warning[1].split(":")
        matches = [
            label
            for label, (name, start, stop) in spans.items()
            if name == path and start <= int(line) <= stop
        ]
        if len(matches) != 1:
            raise Error(warning[0])
        owners[matches[0]][warning[1]] += 1
    return owners


def _stored_unknown(module):
    """A dead operand cannot account for a separate X elsewhere on the line."""
    for section in ("ports", "netnames"):
        for net in module[section].values():
            if set(net["bits"]) & {"x", "z"}:
                return True
            if set(net.get("attributes", {}).get("init", "")) & {"x", "z"}:
                return True
    return any(
        (set(value) <= set("01xz") and set(value) & {"x", "z"})
        for cell in module["cells"].values()
        for value in cell.get("parameters", {}).values()
        if isinstance(value, str)
    )


def validated_diagnostics(early, log):
    """Each diagnostic needs an X on a dead port at its source position."""
    warnings = [m for line in log.splitlines() if (m := _RANGE.fullmatch(line))]
    owners = _warning_modules(early["modules"], warnings) if warnings else {}
    checks = {}
    for label, module in early["modules"].items():
        cells = module["cells"]
        if label not in owners and not any(c["type"] == "$pow" for c in cells.values()):
            continue
        constants = _known(module)
        # Keep a named spelling for each predicted bit. Require opt_expr
        # after setundef to produce these same constants in the real run.
        marked = set()
        for name, net in module["netnames"].items():
            for i, wire in enumerate(net["bits"]):
                if wire in constants and wire not in marked:
                    marked.add(wire)
                    checks[(label, name, i)] = constants[wire]
        require(marked == constants.keys(), "Unnamed elaboration result")
        if label not in owners:
            continue
        if _stored_unknown(module):
            raise Error(warnings[0][0])
        unknown = []
        for cell_name, c in cells.items():
            for port, bits in c["connections"].items():
                if "x" in bits or "z" in bits:
                    site = re.match(r"(input[0-9]+\.sv:[0-9]+)\.", c["attributes"].get("src", ""))
                    unknown.extend(
                        [(cell_name, port, site[1] if site else "")]
                        * (bits.count("x") + bits.count("z"))
                    )
        dead = _dead(module, constants)
        if not unknown or not all((name, port) in dead for name, port, _ in unknown):
            raise Error(warnings[0][0])
        if Counter(site for _, _, site in unknown) != owners[label]:
            raise Error(warnings[0][0])
    return Counter(m[0] for m in warnings), checks


def compare_folded(design, checks):
    for (mod, name, i), expected in checks.items():
        value = design["modules"].get(mod, {}).get("netnames", {}).get(name, {}).get("bits", [])
        require(i < len(value) and value[i] == expected, "Yosys and closed arithmetic disagree")
