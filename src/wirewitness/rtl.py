"""Yosys lowering and lazy two-state, pre-edge unrolling.

Keep synthesis and the symbolic model separate. The JSON is also consumed
by the Verilog writer, the instrumenter and the independent hardware check.
"""

from __future__ import annotations

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import Error, Limit, execute, tool
from .logic import FALSE, TRUE, Graph
from .spec import ID, Spec, require

PRIMS = {
    "$_NOT_": "A",
    "$_BUF_": "A",
    "$_AND_": "AB",
    "$_OR_": "AB",
    "$_XOR_": "AB",
    "$_XNOR_": "AB",
    "$_NAND_": "AB",
    "$_NOR_": "AB",
    "$_ANDNOT_": "AB",
    "$_ORNOT_": "AB",
    "$_MUX_": "ABS",
    "$_NMUX_": "ABS",
}


def lower(spec: Spec, sources: dict[str, str], timeout=60) -> dict:
    import json

    require(set(sources) == set(spec.sources), "Source list differs from project")
    with TemporaryDirectory(prefix="ww-rtl-") as name:
        wd = Path(name)
        files = []
        for i, key in enumerate(spec.sources):
            code = sources[key]
            require(isinstance(code, str) and "\0" not in code, f"Invalid RTL text in {key}")
            # Avoid implicit dependencies in replay bundles. This is not an RTL sandbox.
            if re.search(r"\x60\s*include|\$(?:readmem[hb]|fopen|fwrite|system)\b", code):
                raise Error(
                    f"{key} uses external input or file I/O. Supply preprocessed, self-contained RTL."
                )
            files.append(f"input{i}.sv")
            (wd / files[-1]).write_text(code, encoding="utf-8")
        params = " ".join(f"-chparam {k} {v}" for k, v in sorted(spec.parameters.items()))
        script = f"""read_verilog -sv -defer {" ".join(files)}
hierarchy -check -top {spec.top} {params}
proc
flatten
setattr -set keep 1 w:*
opt -keepdc -noff
memory_map
opt -keepdc -noff
techmap
opt -keepdc -noff
dffunmap
simplemap
opt_clean
check -assert
write_json design.json
"""
        (wd / "lower.ys").write_text(script)
        result = execute([tool("yosys"), "-Q", "-s", "lower.ys"], cwd=wd, timeout=timeout)
        for line in result.splitlines():
            if "Warning:" in line and any(
                key in line.lower()
                for key in (
                    "tri-state",
                    "implicit",
                    "out of bounds",
                    "out of range",
                    "undriven",
                    "driver conflict",
                )
            ):
                raise Error(line.strip())
        design = json.loads((wd / "design.json").read_text())
        require(spec.top in design["modules"], f"Top {spec.top!r} did not survive lowering")
        return design


def port_labels(name, net):
    offset = net.get("offset", 0)
    width = len(net["bits"])
    if width == 1 and not offset and not net.get("upto"):
        return [name]
    indices = range(offset, offset + width)
    if net.get("upto"):
        indices = reversed(indices)
    return [f"{name}[{i}]" for i in indices]


class Circuit:
    def __init__(self, design, spec: Spec):
        self.design, self.spec = design, spec
        self.module = m = design["modules"][spec.top]
        self.ports = m["ports"]
        self.names, self.labels, self.inputs = {}, {}, {}
        for name, p in self.ports.items():
            require(
                re.fullmatch(ID, name) and not name.startswith("ww_"),
                f"Port {name!r} needs a simple name outside the reserved ww_ namespace",
            )
            require(p["direction"] in ("input", "output"), f"Inout port {name} is unsupported")
            if p["direction"] == "input":
                self.inputs.update(zip(p["bits"], port_labels(name, p)))

        def bind(label, bits):
            # A literal escaped identifier can look exactly like a vector
            # index. Every spelling must denote one and the same signal in
            # inspection, planning, proof construction and export.
            require(
                self.names.setdefault(label, bits) == bits,
                f"Ambiguous net name {label!r}. Rename the colliding signal in the RTL.",
            )

        for name, net in m["netnames"].items():
            if net.get("hide_name") or name.startswith("$"):
                continue
            bits = tuple(net["bits"])
            bind(name, bits)
            for index, (label, signal) in enumerate(zip(port_labels(name, net), bits)):
                bind(label, (signal,))
                if len(bits) == 1 and label == name:
                    bind(f"{name}[0]", (signal,))
                if type(signal) is int:
                    self.labels.setdefault(signal, label)
        self.clk = self.control(spec.clock)
        self.rst = self.control(spec.reset) if spec.reset else None
        self.gates, self.ff = {}, {}
        self.async_ff = 0
        self.async_init = {}
        for c in m["cells"].values():
            kind, args = c["type"], c["connections"]
            if kind == "$scopeinfo":
                continue
            if kind in PRIMS:
                out = args["Y"][0]
                self.gates[out] = (kind, tuple(args[k][0] for k in PRIMS[kind]))
            elif re.fullmatch(r"\$_DFF_P(?:[NP][01])?_", kind):
                if args["C"] != [self.clk]:
                    raise Error(
                        "A register uses another or gated clock. Isolate a single clock domain."
                    )
                if "R" in args:
                    polarity = 1 if kind[-3] == "P" else 0
                    if args["R"] != [self.rst] or spec.active != polarity:
                        raise Error("An asynchronous reset differs from the declared reset")
                    self.async_ff += 1
                    self.async_init[args["Q"][0]] = TRUE if kind[-2] == "1" else FALSE
                self.ff[args["Q"][0]] = args["D"][0]
            else:
                raise Error(
                    f"Unsupported cell {kind}. Use combinational logic and positive-edge flip-flops."
                )
        self.graph = Graph()
        self.cache = {}

    def control(self, name):
        p = self.ports.get(name)
        require(
            p and p["direction"] == "input" and len(p["bits"]) == 1,
            f"{name!r} must be a one-bit input",
        )
        return p["bits"][0]

    def wires(self, signal):
        if signal not in self.names:
            import difflib

            choices = ", ".join(difflib.get_close_matches(signal, self.names, n=3))
            raise Error(
                f"No retained signal {signal!r} in {self.spec.top}"
                + (f". Try {choices}" if choices else "")
            )
        return self.names[signal]

    def expand(self, signals):
        """LSB first, matching JSON storage and explicit IEEE vector indices."""
        out = []
        for name in signals:
            bits = self.wires(name)
            labels = port_labels(name, self.module["netnames"][name]) if len(bits) > 1 else [name]
            for label, signal in zip(labels, bits, strict=True):
                require(self.wires(label) == (signal,), f"Inconsistent bit label {label!r}")
                out.append((label, signal))
        return out

    def read(self, wire, t):
        first = -1 if self.spec.start == "reset" else 0
        if t < first:
            raise Error("Expression reaches before the observation window. Increase history.")
        key = (wire, t)
        if key in self.cache:
            return self.cache[key]
        if type(wire) is str:
            if wire in ("0", "1"):
                return TRUE if wire == "1" else FALSE
            raise Error(f"Unknown or high-impedance constant {wire!r} reaches the selected cone")
        if wire == self.clk:
            raise Error("The clock cannot be sampled as data")
        if wire == self.rst:
            value = TRUE if bool(self.spec.active) == (t == -1) else FALSE
        elif wire in self.inputs:
            value = self.graph.var(f"in:{t}:{self.inputs[wire]}")
        elif t <= 0 and first == -1 and wire in self.async_init:
            value = self.async_init[wire]
        elif wire in self.ff:
            value = self.graph.var(f"q:{wire}") if t == first else self.read(self.ff[wire], t - 1)
        elif wire in self.gates:
            kind, args = self.gates[wire]
            if kind in ("$_MUX_", "$_NMUX_"):
                # Do not walk the reset arm of an inactive reset mux.
                s = self.read(args[2], t)

                def arm(high):
                    # A repeated selector can guard an unreachable X-valued
                    # mux arm introduced by proc. Under S=b, mux(S,A,B)
                    # is exactly its b arm. Never choose a value for X.
                    signal = args[high]
                    while signal in self.gates:
                        op, inner = self.gates[signal]
                        if op != "$_MUX_" or inner[2] != args[2]:
                            break
                        signal = inner[high]
                    return self.read(signal, t)

                if abs(s) == 1:
                    value = arm(int(s == TRUE))
                else:
                    value = self.graph.mux(s, arm(1), arm(0))
                if kind == "$_NMUX_":
                    value = -value
            else:
                values = [self.read(a, t) for a in args]
                value = self.gate(kind, *values)
        else:
            raise Error(f"No driver for {self.labels.get(wire, wire)}")
        self.cache[key] = value
        return value

    def gate(self, kind, a, b=None):
        g = self.graph
        if kind == "$_NOT_":
            return -a
        if kind == "$_BUF_":
            return a
        if kind == "$_AND_":
            return g.land(a, b)
        if kind == "$_OR_":
            return g.lor(a, b)
        if kind == "$_XOR_":
            return g.xor(a, b)
        if kind == "$_XNOR_":
            return -g.xor(a, b)
        if kind == "$_NAND_":
            return -g.land(a, b)
        if kind == "$_NOR_":
            return -g.lor(a, b)
        if kind == "$_ANDNOT_":
            return g.land(a, -b)
        if kind == "$_ORNOT_":
            return g.lor(a, -b)
        raise Error(f"Unsupported gate {kind}")

    def inventory(self):
        return [
            {
                "name": name,
                "width": len(net["bits"]),
                "direction": self.ports.get(name, {}).get("direction", "internal"),
                "register": all(b in self.ff for b in net["bits"]),
                "location": net.get("attributes", {}).get("src", "").split("|")[0],
            }
            for name, net in sorted(self.module["netnames"].items())
            if not net.get("hide_name") and not name.startswith("$")
        ]


def guarded_read(circuit, wire, t):
    try:
        return circuit.read(wire, t)
    except RecursionError as exc:
        raise Limit(
            "The combinational cone is too deep. Cut the design at a module boundary."
        ) from exc
