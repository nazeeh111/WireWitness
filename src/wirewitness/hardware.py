"""Synchronous observer, flattened integration and a separate RTL property miter."""

from __future__ import annotations

import json
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import execute, tool
from .spec import require


def probe_map(w, d):
    depth = {}
    for tap in d.taps(w):
        depth[tap.label] = max(tap.age, depth.get(tap.label, 0))
    return [{"index": i, "net": k, "oldest": depth[k]} for i, k in enumerate(sorted(depth))]


GUARD_OUTPUTS = ("possible", "certain", "ambiguous", "inconsistent")


def monitor(w, d, *, guard=False, direct_start=False, memory=None, reference=False):
    pins = probe_map(w, d)
    horizon = w.spec.last
    once = w.spec.start == "reset"
    until = horizon + int(once)
    size = until.bit_length()
    compare = "==" if once else ">="
    valid = f"(fill {compare} {size}'d{horizon})" if until else "1'b1"
    width = max(len(pins), 1)
    code = [
        "// WireWitness. Sample the combinational outputs just before each rising edge.",
        f"// Target age {w.spec.delay}. Discard the first {horizon} samples after clear.",
        "// Clear with the DUT reset. Only the first complete window is valid."
        if once
        else "// Assert synchronous clear for at least one edge before use.",
        *[f"// probe[{p['index']}] = {p['net']}" for p in pins],
        "module ww_guard ("
        if guard
        else "module ww_reference ("
        if reference
        else "module ww_monitor (",
        "    input  wire clk,",
        "    input  wire clear,",
        f"    input  wire [{width - 1}:0] probe,",
        "    output wire valid,",
    ]
    if guard:
        code += [
            "    output wire possible,",
            "    output wire certain,",
            "    output wire ambiguous,",
            "    output wire inconsistent",
            ");",
        ]
    else:
        code += ["    output wire alarm,", "    output reg  sticky", ");"]
    if until == 1 and direct_start:
        # A one-bit saturating counter always holds the inverse of the
        # preceding clear. Keep the legacy template for stored build bundles.
        code += ["    reg [0:0] fill;", "    always @(posedge clk) fill <= !clear;"]
    elif until:
        code += [
            f"    reg [{size - 1}:0] fill;",
            "    always @(posedge clk) begin",
            "        if (clear) fill <= 0;",
            f"        else if (fill < {size}'d{until}) fill <= fill + 1'b1;",
            "    end",
        ]
    code.append(f"    assign valid = !clear && {valid};")
    if memory is not None:
        from .residual_rtl import logic

        require(not guard and not once, "State encoding requires a sliding detector")
        return _latch([*code, *logic(memory)], "update[0]")
    refs = {}
    for p in pins:
        i, label, age = p["index"], p["net"], p["oldest"]
        refs[label + "@0"] = f"probe[{i}]"
        if age:
            insert = f"probe[{i}]" if age == 1 else f"{{past_{i}[{age - 2}:0], probe[{i}]}}"
            # History needs no reset. Every bit is overwritten before valid.
            code += [
                f"    reg [{age - 1}:0] past_{i};",
                f"    always @(posedge clk) past_{i} <= {insert};",
            ]
            for k in range(1, age + 1):
                refs[f"{label}@{k}"] = f"past_{i}[{k - 1}]"
    expr = {1: "1'b1"}

    def ref(x):
        return expr[x] if x > 0 else "~" + expr[-x]

    for i in d.graph.cone([d.bad, d.clear] if guard else [d.root]):
        op = d.graph.nodes[i]
        if isinstance(op, str):
            expr[i] = refs[op]
        else:
            a, b = op
            expr[i] = f"gate_{i}"
            code.append(f"    wire gate_{i} = {ref(a)} & {ref(b)};")
    if guard:
        code += [
            f"    wire can_fail = {ref(d.bad)};",
            f"    wire can_clear = {ref(d.clear)};",
            "    assign possible = valid && can_fail;",
            "    assign certain = valid && can_fail && !can_clear;",
            "    assign ambiguous = valid && can_fail && can_clear;",
            "    assign inconsistent = valid && !can_fail && !can_clear;",
            "endmodule",
            "",
        ]
        return "\n".join(code)
    return _latch(code, ref(d.root))


def _latch(code, hit):
    code += [
        f"    assign alarm = valid && {hit};",
        "    always @(posedge clk) begin",
        "        if (clear) sticky <= 1'b0;",
        "        else if (alarm) sticky <= 1'b1;",
        "    end",
        "endmodule",
        "",
    ]
    return "\n".join(code)


def shape(port):
    n = len(port["bits"])
    off = port.get("offset", 0)
    if n == 1 and not off and not port.get("upto"):
        return ""
    a, b = off + n - 1, off
    if port.get("upto"):
        a, b = b, a
    return f"[{a}:{b}] "


def port_decls(circuit):
    return [
        f"{p['direction']} wire {'signed ' if p.get('signed') else ''}{shape(p)}{name}"
        for name, p in circuit.ports.items()
    ]


def local_name(circuit, name):
    """DUT ports share the wrapper's namespace with generated declarations."""
    return "ww_" + name if name in circuit.ports else name


def instance(circuit, name="dut", module="ww_exposed", extra=()):
    name = local_name(circuit, name)
    kwargs = [(k, k) for k in circuit.ports] + list(extra)
    return (
        f"    {module} {name} (\n        "
        + ",\n        ".join(f".{k}({v})" for k, v in kwargs)
        + "\n    );"
    )


def relocate_initializers(module, formal):
    """Yosys may select an output alias as the reg in write_verilog.

    An init on an internal alias alone can disappear under -noattr. Copy
    bit values onto every alias, preserving vector order and unknown bits.
    The SAT miter instead quantifies over arbitrary entry state, even for a
    source with FPGA power-up values.
    """
    nets = module["netnames"].values()
    initial = {}
    for net in nets:
        attrs = net.get("attributes", {})
        value = attrs.pop("init", None)
        if value is None or formal:
            continue
        require(
            isinstance(value, str) and len(value) == len(net["bits"]),
            "Unexpected register initialization width",
        )
        for wire, bit in zip(net["bits"], reversed(value)):
            if type(wire) is int and bit in "01":
                require(initial.setdefault(wire, bit) == bit, "Conflicting register initial values")
    if initial:
        for net in nets:
            bits = net["bits"]
            if any(k in initial for k in bits):
                net.setdefault("attributes", {})["init"] = "".join(
                    initial.get(k, "x") for k in reversed(bits)
                )


def exposed(circuit, pins, extra=(), *, formal=False, state=()):
    """Preserve original port directions. Add explicit aliases, not hierarchical reads."""
    m = deepcopy(circuit.module)
    m["attributes"] = {}
    # The importer keeps aliases of temporary symbolic drivers in the
    # binding. A private name made solely of literal X bits has no fanout
    # through its name. Omit the dead declaration from the wrapper.
    for name, net in tuple(m["netnames"].items()):
        if (
            net.get("hide_name")
            and set(net.get("attributes", {})) <= {"keep"}
            and set(net["bits"]) == {"x"}
        ):
            del m["netnames"][name]

    def port(name, bits):
        require(name not in m["netnames"], f"{name} is reserved for instrumentation")
        m["ports"][name] = {"direction": "output", "bits": bits}
        m["netnames"][name] = {"hide_name": 0, "bits": bits, "attributes": {}}

    port("ww_taps", [circuit.wires(p["net"])[0] for p in pins] or ["0"])
    for i, k in enumerate(extra):
        port(f"ww_raw_{i}", list(circuit.wires(k)))
    if state:
        port("ww_domain", list(state))
    relocate_initializers(m, formal)
    return {"modules": {"ww_exposed": m}}


def clear_signal(spec):
    return "ww_clear" if spec.reset is None else spec.reset if spec.active else "!" + spec.reset


def wrapper_outputs(guard, masked, qualified, width):
    if qualified:
        require(masked, "A qualified monitor needs presence flags")
    if masked:
        require(width and not guard, "Masked monitors need live probes")
    if guard:
        return ("valid", *GUARD_OUTPUTS)
    return ("valid", "known", "alarm", "sticky") if qualified else ("valid", "alarm", "sticky")


def instrumented(w, d, *, guard=False, masked=False, qualified=False):
    pins = probe_map(w, d)
    outputs = wrapper_outputs(guard, masked, qualified, len(pins))
    circuit = w.circuit
    with TemporaryDirectory(prefix="ww-wrap-") as directory:
        work = Path(directory)
        (work / "exposed.json").write_text(json.dumps(exposed(circuit, pins)))
        execute(
            [
                tool("yosys"),
                "-q",
                "-p",
                "read_json exposed.json; check -assert; write_verilog -noattr -nodec exposed.v",
            ],
            cwd=work,
        )
        netlist = (work / "exposed.v").read_text()
        # The generated comment includes the platform and compiler install path.
        # Project.binding already covers the producing Yosys version and revision.
        if netlist.startswith("/* Generated by Yosys ") and netlist.splitlines()[0].endswith("*/"):
            netlist = netlist.partition("\n")[2].lstrip("\n")
    ports = port_decls(circuit)
    if w.spec.reset is None:
        ports.append("input wire ww_clear")
    if masked:
        ports.append(f"input wire [{len(pins) - 1}:0] ww_present")
    ports += [f"output wire ww_{k}" for k in outputs]
    observer = "ww_guard" if guard else "ww_monitor"
    connections = ", ".join(f".{k}(ww_{k})" for k in outputs)
    if masked:
        connections = ".present(ww_present), " + connections
    filename = "guard.sv" if guard else "monitor.sv"
    instance_name = local_name(circuit, "observer")
    wrapper = [
        f"// Compile this file and {filename}. Use ww_instrumented as top.",
        "module ww_instrumented (",
        "    " + ",\n    ".join(ports),
        ");",
        f"    wire [{max(1, len(pins)) - 1}:0] ww_taps;",
        instance(circuit, extra=[("ww_taps", "ww_taps")]),
        f"    {observer} {instance_name} (.clk({w.spec.clock}), .clear({clear_signal(w.spec)}), .probe(ww_taps),",
        f"                         {connections});",
        "endmodule",
        "",
    ]
    return netlist.rstrip() + "\n\n" + "\n".join(wrapper)


def property_sv(expr, sample, age):
    """Independent expression emitter. No host Boolean graph or proof terms."""
    op, args = expr.op, expr.args
    if op == "wire":
        return sample(args[0], age)
    if op == "number":
        return f"{args[1]}'d{args[0]}"
    if op == "past":
        return property_sv(args[0], sample, age + args[1])
    if op == "held":
        return "(" + " && ".join(property_sv(args[0], sample, age + j) for j in range(args[1])) + ")"
    a = property_sv(args[0], sample, age)
    if op in ("~", "!", "all", "any"):
        symbol = {"all": "&", "any": "|"}.get(op, op)
        return f"({symbol}({a}))"
    if op in ("rose", "fell", "changed", "stable"):
        b = property_sv(args[0], sample, age + 1)
        if op == "rose":
            return f"({a} && !{b})"
        if op == "fell":
            return f"(!{a} && {b})"
        return f"({a} {'!=' if op == 'changed' else '=='} {b})"
    b = property_sv(args[1], sample, age)
    return f"({a} {op} {b})"


def hardware_miter(w, d, *, guard=False, reference=False):
    """Equivalence at the final sample, with arbitrary input and DUT initial state."""
    s, c = w.spec, w.circuit
    pins = probe_map(w, d)
    raw = sorted({name for expr in (w.expr, *w.constraints) for name in expr.names()})
    names = {k: f"ww_raw_{i}" for i, k in enumerate(raw)}
    depth = defaultdict(int)

    def sample(name, age):
        depth[name] = max(age, depth[name])
        return names[name] + (f"_d{age}" if age else "")

    expected = property_sv(w.expr, sample, s.delay)
    legal = [property_sv(e, sample, 0) for e in w.constraints]
    if s.reset:
        legal.append("!(" + clear_signal(s) + ")")
    ports = port_decls(c) + [
        "input wire ww_start",
        "output wire ww_ok",
        "output wire ww_legal",
        "output wire ww_valid",
        "output wire ww_sticky_ok",
        "output wire ww_quiet",
    ]
    if guard:
        ports.remove("output wire ww_sticky_ok")
    code = [
        "module ww_check (",
        "    " + ",\n    ".join(ports),
        ");",
        f"    wire [{max(1, len(pins)) - 1}:0] ww_taps;",
    ]
    for k, v in names.items():
        width = len(c.wires(k))
        code.append(f"    wire [{width - 1}:0] {v};")
        for j in range(1, depth[k] + 1):
            prev = v if j == 1 else f"{v}_d{j - 1}"
            code += [
                f"    reg [{width - 1}:0] {v}_d{j};",
                f"    always @(posedge {s.clock}) {v}_d{j} <= {prev};",
            ]
    extra = [("ww_taps", "ww_taps")] + [(v, v) for v in names.values()]
    state = w.domain.registers if w.domain else ()
    if state:
        width = len(state)
        extra.append(("ww_domain", "ww_domain"))
        code.append(f"    wire [{width - 1}:0] ww_domain;")
        membership = " || ".join(f"(ww_domain == {width}'d{x})" for x in w.domain.states)
        legal.append("(" + membership + ")")
    code.append(instance(c, extra=extra))
    obs = local_name(c, "obs")
    subject = "ww_reference" if reference else "ww_monitor"
    if guard:
        can_fail, sure, uncertain, impossible, actual = (
            local_name(c, key) for key in ("can_fail", "sure", "uncertain", "impossible", "actual")
        )
        code += [
            f"    wire {can_fail}, {sure}, {uncertain}, {impossible};",
            f"    wire {actual} = {expected};",
            f"    ww_guard {obs} (.clk({s.clock}), .clear(ww_start), .probe(ww_taps), .valid(ww_valid),",
            f"                  .possible({can_fail}), .certain({sure}),",
            f"                  .ambiguous({uncertain}), .inconsistent({impossible}));",
            f"    assign ww_ok = ww_valid && !{impossible} && (!{actual} || {can_fail}) && (!{sure} || {actual});",
            "    assign ww_quiet = (!ww_start || !ww_valid) &&",
            f"        (ww_valid || !({can_fail} || {sure} || {uncertain} || {impossible})) &&",
            f"        ({can_fail} == ({sure} || {uncertain})) && !({sure} && {uncertain}) && !({impossible} && {can_fail});",
        ]
    else:
        code += [
            "    wire ww_alarm, ww_sticky;",
            "    reg ww_expected_sticky;",
            f"    always @(posedge {s.clock}) ww_expected_sticky <= !ww_start && (ww_alarm || ww_sticky);",
            "    assign ww_sticky_ok = (ww_expected_sticky == ww_sticky);",
            "    assign ww_quiet = (!ww_start || !ww_valid) && (ww_valid || !ww_alarm);",
            f"    {subject} {obs} (.clk({s.clock}), .clear(ww_start), .probe(ww_taps),",
            "                    .alarm(ww_alarm), .valid(ww_valid), .sticky(ww_sticky));",
            f"    assign ww_ok = ww_valid && (ww_alarm == ({expected}));",
        ]
    code += ["    assign ww_legal = " + (" && ".join(legal) or "1'b1") + ";", "endmodule", ""]
    n = s.last + 1
    filename = "guard.sv" if guard else "reference.sv" if reference else "monitor.sv"
    checks = [
        "read_json miter.json",
        f"read_verilog -sv {filename} check.sv",
        "prep -top ww_check -flatten",
        "async2sync",
        "dffunmap",
        "opt_clean",
    ]
    if s.start == "reset":
        checks += [
            (
                f"sat -verify -prove ww_ok 1 -seq {n + 1} -prove-skip {n} "
                f"-set ww_legal 1 -set-at 1 ww_legal 0 -set ww_start 0 -set-at 1 ww_start 1 "
                f"-set-at 1 {s.reset} {s.active}"
            ),
            f"sat -verify -seq {n + 2} -set ww_start 0 -set-at 1 ww_start 1 -prove-skip {n + 1} -prove ww_valid 0",
        ]
    else:
        checks += [
            f"sat -verify -prove ww_ok 1 -seq {n} -prove-skip {n - 1} -set ww_legal 1 -set ww_start 0"
        ]
    if s.last:
        checks += [f"sat -verify -seq {n} -set ww_start 0 -set-at 1 ww_start 1 -prove ww_valid 0"]
    checks += [
        f"sat -verify -seq {n + 1} -set ww_start 0 -set-at 1 ww_start 1 -prove-skip {n} -prove ww_valid 1"
    ]
    if not guard:
        checks.append("sat -verify -seq 2 -prove-skip 1 -prove ww_sticky_ok 1")
    checks.append("sat -verify -seq 1 -prove ww_quiet 1")
    return {
        "miter.json": json.dumps(exposed(c, pins, raw, formal=True, state=state), sort_keys=True)
        + "\n",
        "check.sv": "\n".join(code),
        "check.ys": "\n".join(checks) + "\n",
    }
