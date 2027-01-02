"""Yosys lowering and lazy two-state, pre-edge unrolling.

Keep synthesis and the symbolic model separate. The JSON is also consumed
by the Verilog writer, the instrumenter and the independent hardware check.
"""

from __future__ import annotations

import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import Budget, Error, Limit, ProcessFailure, execute, tool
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


# Yosys maps $shiftx using don't-care padding. Preserve the out-of-range
# arm until the endpoint reader can reject it or exclude it. An incomplete
# part select is conservatively ambiguous across the whole selected vector.
SELECT_MAP = r"""
(* techmap_celltype = "$shiftx" *)
module ww_select(A, B, Y);
    parameter A_SIGNED = 0, B_SIGNED = 0, A_WIDTH = 1, B_WIDTH = 1, Y_WIDTH = 1;
    input [A_WIDTH-1:0] A;
    input [B_WIDTH-1:0] B;
    output [Y_WIDTH-1:0] Y;
    wire _TECHMAP_FAIL_ = !B_SIGNED && B_WIDTH < 31 &&
        A_WIDTH >= Y_WIDTH && ((1 << B_WIDTH) - 1 <= A_WIDTH - Y_WIDTH);
    wire negative = B_SIGNED && B[B_WIDTH-1];
    wire valid = A_WIDTH >= Y_WIDTH && !negative && B <= A_WIDTH - Y_WIDTH;
    assign Y = valid ? (A >> B) : {Y_WIDTH{1'bx}};
endmodule
"""


def _needs_select_guard(early):
    """Inspect process-lowered cell widths before Yosys trims address bits."""
    needs_guard = False
    for module in early["modules"].values():
        for cell in module["cells"].values():
            kind = cell["type"]
            where = cell["attributes"].get("src", "unknown location")
            if kind in ("$div", "$mod", "$divfloor", "$modfloor"):
                require(
                    "1" in cell["connections"]["B"],
                    f"Possibly zero divisor for {kind} at {where}. Use a nonzero constant.",
                )
            elif kind == "$shiftx":
                params = cell["parameters"]
                size = int(params["A_WIDTH"], 2) - int(params["Y_WIDTH"], 2) + 1
                bits = int(params["B_WIDTH"], 2)
                if int(params["B_SIGNED"], 2) or size < 1 or bits >= size.bit_length():
                    needs_guard = True
            elif kind in ("$anyseq", "$anyconst", "$allseq", "$allconst"):
                raise Error(f"Unsupported cell {kind} at {where}")
    return needs_guard


def _restore_unknowns(design):
    """Convert temporary symbolic drivers back to literal X before importing JSON."""
    for module in design["modules"].values():
        unknown = set()
        cells = module["cells"]
        for name, cell in list(cells.items()):
            if cell["type"] != "$anyseq":
                continue
            bits = cell["connections"]["Y"]
            require(
                bits and all(type(b) is int and b not in unknown for b in bits),
                "Unexpected symbolic X driver",
            )
            unknown.update(bits)
            del cells[name]
        if not unknown:
            continue
        for net in (*module["ports"].values(), *module["netnames"].values()):
            net["bits"] = ["x" if b in unknown else b for b in net["bits"]]
        for cell in cells.values():
            for key, bits in cell["connections"].items():
                if unknown.isdisjoint(bits):
                    continue
                require(cell["port_directions"][key] == "input", "Multiple drivers for X")
                cell["connections"][key] = ["x" if b in unknown else b for b in bits]


def _check_warnings(log, expected):
    safe = expected.copy()
    for line in log.splitlines():
        if safe[line] > 0:
            safe[line] -= 1
            continue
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
    require(not any(safe.values()), "Selection diagnostics changed between Yosys runs")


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
        # Insert symbolic X drivers before proc's usual final opt_expr.
        # Even -keepdc may otherwise fold an unknown mux select to one arm.
        # Memory ports can have unused clocks and constant init enables.
        # Inspect the elaborated cell parameters before any techmapping.
        # Use identical source bytes and parameters for both invocations.
        hierarchy = f"hierarchy -check -top {spec.top} {params}"
        prelude = f"""read_verilog -sv -defer -noopt {" ".join(files)}
{hierarchy}
proc -noopt
"""
        budget = Budget(timeout)
        (wd / "inspect.ys").write_text(prelude + "write_json early.json\n")
        yosys = [tool("yosys"), "-Q", "-s"]
        try:
            result = execute([*yosys, "inspect.ys"], cwd=wd, timeout=budget.remaining())
        except ProcessFailure as exc:
            from .parameters import preflight

            preflight(wd, files, hierarchy, yosys, budget, exc)
            result = execute([*yosys, "inspect.ys"], cwd=wd, timeout=budget.remaining())
        from .discarded import compare_folded, validated_diagnostics

        early = json.loads((wd / "early.json").read_bytes())
        safe, checks = validated_diagnostics(early, result)
        guard = ""
        if _needs_select_guard(early):
            (wd / "select.v").write_text(SELECT_MAP)
            guard = "techmap -map select.v t:$shiftx\n"
        script = (
            prelude
            + guard
            + "setundef -anyseq c:* w:* %u t:$mem* %d\nopt_expr -keepdc\n"
            + ("write_json folded.json\n" if checks else "")
            + """flatten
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
        )
        (wd / "lower.ys").write_text(script)
        lowered = execute([*yosys, "lower.ys"], cwd=wd, timeout=budget.remaining())
        if checks:
            compare_folded(json.loads((wd / "folded.json").read_bytes()), checks)
        _check_warnings(result, safe)
        _check_warnings(lowered, safe)
        design = json.loads((wd / "design.json").read_text())
        require(spec.top in design["modules"], f"Top {spec.top!r} did not survive lowering")
        # Yosys removes the escape from a keyword such as \always. Ask
        # its own parser whether a suspect public name is legal in a bare
        # declaration. An escaped spelling elsewhere (or a comment in the
        # source) must not cause rejection of an ordinary port like clk.
        public = {spec.top, *spec.parameters, *design["modules"][spec.top]["ports"]}
        escaped = {name for text in sources.values() for name in re.findall(rf"\\({ID})(?=\s)", text)}
        if suspect := sorted(public & escaped):
            names = ", ".join(suspect)
            (wd / "names.sv").write_text(f"module ww_names; wire {names}; endmodule\n")
            try:
                execute(
                    [tool("yosys"), "-q", "-p", "read_verilog -sv names.sv"], cwd=wd, timeout=timeout
                )
            except Limit:
                raise
            except Error as exc:
                raise Error(
                    f"Escaped public identifier among {names}. Use simple unescaped names."
                ) from exc
        _restore_unknowns(design)
        return portable_design(design)


def portable_design(design):
    """Drop host details from Yosys provenance without editing the circuit.

    The same OSS CAD release puts the build machine in its creator field
    and the installation directory in both source metadata and private
    techmap identifiers. Preserve version, commit and relative locations.
    A collision after canonicalizing an internal name is an error.
    """
    creator = design.get("creator", "")
    match = re.match(r"^(Yosys \S+ \(git sha1 [A-Fa-f0-9]+)(?:,|\))", creator)
    if match:
        design["creator"] = match[1] + ")"

    def relative(name):
        return re.sub(r"(^|\$)(?:[A-Za-z]:)?/[^|]*?/share/yosys/", r"\1+/", name)

    def locations(item):
        attrs = item.get("attributes", {})
        if isinstance(attrs.get("src"), str):
            attrs["src"] = "|".join(relative(part) for part in attrs["src"].split("|"))

    for module in design["modules"].values():
        locations(module)
        for section in ("cells", "netnames"):
            if section not in module:
                continue
            clean = {}
            for name, item in module[section].items():
                locations(item)
                if item.get("hide_name"):
                    name = relative(name)
                require(name not in clean, "Yosys internal name collision after path normalization")
                clean[name] = item
            module[section] = clean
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


def port_positions(circuit):
    """Return source spelling and bit *position*. A scalar needs no subscript."""
    lookup = {}
    for name, port in circuit.ports.items():
        scalar = len(port["bits"]) == 1
        labels = port_labels(name, port)
        for index, label in enumerate(labels):
            lookup[label] = (name if scalar else label, name, index)
        if scalar:
            lookup[name] = (name, name, 0)
            if labels == [name]:
                lookup[name + "[0]"] = (name, name, 0)
    return lookup


class _Unknown(Error):
    """An unresolved literal, possibly on a contradictory path through muxes."""


class Circuit:
    def __init__(self, design, spec: Spec, *, masked_writes=False):
        self.design, self.spec = design, spec
        self.module = m = design["modules"][spec.top]
        self.ports = m["ports"]
        self.names, self.labels, self.inputs = {}, {}, {}
        self.scalar_names = {}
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
                if len(bits) == 1:
                    # One physical position can be spelled as a whole
                    # one-bit net or its explicit Yosys bit index.
                    indexed = f"{name}[0]" if label == name else label
                    bind(indexed, (signal,))
                    self.scalar_names[indexed] = name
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
        self._mux_visits = 0
        # Only callers that attach the extra write questions may opt in.
        self.writes = {} if masked_writes else None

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
            raise _Unknown(f"Unknown or high-impedance constant {wire!r} reaches the selected cone")
        if wire == self.clk:
            raise Error("The clock cannot be sampled as data")
        if wire == self.rst:
            value = TRUE if bool(self.spec.active) == (t == -1) else FALSE
        elif wire in self.inputs:
            value = self.graph.var(f"in:{t}:{self.inputs[wire]}")
        elif t <= 0 and first == -1 and wire in self.async_init:
            value = self.async_init[wire]
        elif wire in self.ff:
            if t == first:
                value = self.graph.var(f"q:{wire}")
            else:
                driver = self.ff[wire]
                try:
                    value = self.read(driver, t - 1)
                except _Unknown:
                    kind, inputs = self.gates.get(driver, (None, ()))
                    if self.writes is None or kind != "$_MUX_" or wire not in inputs[:2]:
                        raise
                    if wire not in self.writes:
                        from .writes import Write

                        self.writes[wire] = Write(self, wire)
                    value = self.writes[wire].at(self, t - 1)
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
                    try:
                        return self.read(signal, t)
                    except _Unknown:
                        # proc also builds don't-care arms behind intervening
                        # muxes. Retry with this exact selector constrained.
                        return self._mux_path(signal, t, {args[2]: high})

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

    def _mux_path(self, wire, t, path):
        """Cofactor a mux tree only along identical select wires at this time.

        A path-specific value must never enter the ordinary (wire, t) cache.
        Drop all conditions at data gates and registers. An X still visited
        after this syntactic reduction is an error, even under assumptions.
        """
        cell = self.gates.get(wire)
        if (wire, t) in self.cache or cell is None or cell[0] not in ("$_MUX_", "$_NMUX_"):
            return self.read(wire, t)
        self._mux_visits += 1
        if self._mux_visits > 100000:
            raise Limit("Mux paths exceed the unknown-value reduction limit")
        kind, args = cell
        select = args[2]
        if select in path:
            value = self._mux_path(args[path[select]], t, path)
        else:
            s = self.read(select, t)

            def branch(high):
                return self._mux_path(args[high], t, {**path, select: high})

            value = branch(int(s == TRUE)) if abs(s) == 1 else self.graph.mux(s, branch(1), branch(0))
        return -value if kind == "$_NMUX_" else value

    def gate(self, kind, a, b=None, *, graph=None):
        g = self.graph if graph is None else graph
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
