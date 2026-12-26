"""Observe top-level ports while leaving the user's source hierarchy intact."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .common import execute, tool
from .hardware import clear_signal, instance, port_decls, wrapper_outputs
from .rtl import port_labels
from .spec import require


def _ports(circuit):
    """Return source spelling and bit *position*. A scalar needs no subscript."""
    lookup = {}
    for name, port in circuit.ports.items():
        scalar = len(port["bits"]) == 1
        for index, label in enumerate(port_labels(name, port)):
            lookup[label] = (name if scalar else label, name, index)
        if scalar:
            lookup[name] = (name, name, 0)
            if port_labels(name, port) == [name]:
                lookup[name + "[0]"] = (name, name, 0)
    return lookup


def unavailable_pins(circuit, pins):
    """List unresolved names. Never guess that an internal alias is an external tap."""
    lookup = _ports(circuit)
    absent = []
    for index, pin in enumerate(pins):
        require(pin["index"] == index, "Out-of-order observer pins")
        name = pin["net"]
        if name not in lookup:
            absent.append(name)
            continue
        _, port, bit = lookup[name]
        wire = circuit.ports[port]["bits"][bit]
        require(circuit.wires(name) == (wire,), f"Port binding differs for {name}")
    return absent


def subject(circuit):
    """Use the same explicit parameter overrides as the original RTL import."""
    s = circuit.spec
    params = ", ".join(f".{k}({v})" for k, v in sorted(s.parameters.items()))
    module = s.top + (f" #({params})" if params else "")
    return instance(circuit, name="ww_subject", module=module)


def source_attachment(circuit, pins, *, guard=False, masked=False, qualified=False):
    """Return a synthesizable wrapper, or None when probes require internal nets."""
    outputs = wrapper_outputs(guard, masked, qualified, len(pins))
    if unavailable_pins(circuit, pins):
        return None
    s = circuit.spec
    lookup = _ports(circuit)
    signals = [lookup[p["net"]][0] for p in pins]
    probe = "{" + ", ".join(reversed(signals)) + "}" if signals else "1'b0"
    # A concatenation covering an entire signed bus can collapse back
    # to that signed wire in Yosys. Make the unsigned boundary explicit.
    adapter = []
    if any(circuit.ports[lookup[p["net"]][1]].get("signed") for p in pins):
        adapter.append(f"    wire [{len(signals) - 1}:0] ww_samples = {probe};")
        probe = "ww_samples"
    ports = port_decls(circuit)
    if s.reset is None:
        ports.append("input wire ww_clear")
    if masked:
        ports.append(f"input wire [{len(pins) - 1}:0] ww_present")
    ports.extend(f"output wire ww_{k}" for k in outputs)
    observer = "ww_guard" if guard else "ww_monitor"
    filename = "guard.sv" if guard else "monitor.sv"
    connections = [f".clk({s.clock})", f".clear({clear_signal(s)})", f".probe({probe})"]
    if masked:
        connections.append(".present(ww_present)")
    connections.extend(f".{k}(ww_{k})" for k in outputs)
    return "\n".join(
        [
            f"// Compile with the original RTL and {filename}. Use ww_attached as top.",
            "module ww_attached (",
            "    " + ",\n    ".join(ports),
            ");",
            *adapter,
            subject(circuit),
            f"    {observer} ww_observer (",
            "        " + ",\n        ".join(connections),
            "    );",
            "endmodule",
            "",
        ]
    )


def _elaborate(sources, observer_text, wrapper_text, timeout):
    with TemporaryDirectory(prefix="ww-ports-") as directory:
        wd = Path(directory)
        inputs = []
        for i, text in enumerate([*sources.values(), observer_text, wrapper_text]):
            name = f"input{i}.sv"
            (wd / name).write_text(text)
            inputs.append(name)
        script = (
            f"read_verilog -sv -defer {' '.join(inputs)}; "
            "hierarchy -check -top ww_attached; proc; write_json attached.json"
        )
        execute([tool("yosys"), "-Q", "-p", script], cwd=wd, timeout=timeout)
        return json.loads((wd / "attached.json").read_bytes())["modules"]


def _shape(port):
    return (
        port["direction"],
        len(port["bits"]),
        port.get("offset", 0),
        port.get("upto", 0),
        port.get("signed", 0),
    )


def check_qualified_ports(modules, width):
    """A named connection alone does not fix direction or vector indexing."""
    ports = modules["ww_monitor"]["ports"]
    expected = {
        "clk": ("input", 1, 0, 0, 0),
        "clear": ("input", 1, 0, 0, 0),
        "probe": ("input", width, 0, 0, 0),
        "present": ("input", width, 0, 0, 0),
        **{k: ("output", 1, 0, 0, 0) for k in ("valid", "known", "alarm", "sticky")},
    }
    require({k: _shape(p) for k, p in ports.items()} == expected, "Qualified monitor ports changed")


def _connection(ports, token):
    """Resolve an original index independently of the generated concatenation."""
    if "[" not in token:
        bits = ports[token]["bits"]
        require(len(bits) == 1, "Expected a scalar observation")
        return bits[0]
    name, number = token[:-1].split("[")
    port = ports[name]
    i = int(number) - port.get("offset", 0)
    require(0 <= i < len(port["bits"]), "Out-of-range attached tap")
    return port["bits"][-1 - i if port.get("upto") else i]


def check_attachment(
    circuit,
    pins,
    sources,
    observer_text,
    wrapper_text,
    *,
    guard=False,
    masked=False,
    qualified=False,
    timeout=120,
):
    """Re-elaborate. Check wiring and parameters, separately from observer correctness."""
    outputs = wrapper_outputs(guard, masked, qualified, len(pins))
    s = circuit.spec
    require(not unavailable_pins(circuit, pins), "Internal net in source attachment")
    require(set(sources) == set(s.sources), "Source list differs from project")
    inputs = {name: sources[name] for name in s.sources}
    modules = _elaborate(inputs, observer_text, wrapper_text, timeout)
    top = modules["ww_attached"]
    ports, cells = top["ports"], dict(top["cells"])
    expected = {name: _shape(port) for name, port in circuit.ports.items()}
    if s.reset is None:
        expected["ww_clear"] = ("input", 1, 0, 0, 0)
    if masked:
        expected["ww_present"] = ("input", len(pins), 0, 0, 0)
    for name in outputs:
        expected["ww_" + name] = ("output", 1, 0, 0, 0)
    require({name: _shape(p) for name, p in ports.items()} == expected, "Changed source interface")
    ids = [bit for p in ports.values() for bit in p["bits"]]
    require(all(type(bit) is int for bit in ids) and len(set(ids)) == len(ids), "Aliased port bits")
    dut, observer = cells.pop("ww_subject", None), cells.pop("ww_observer", None)
    require(dut and observer, "Missing source or observer instance")
    original = modules[dut["type"]]
    require(
        original["attributes"].get("hdlname", dut["type"]) == s.top
        and original.get("parameter_default_values") == circuit.module.get("parameter_default_values")
        and {name: _shape(p) for name, p in original["ports"].items()}
        == {name: _shape(p) for name, p in circuit.ports.items()},
        "Original module or effective parameters changed",
    )
    require(
        dut["connections"] == {name: ports[name]["bits"] for name in circuit.ports},
        "Original DUT port connections changed",
    )
    clear = ports[s.reset or "ww_clear"]["bits"]
    if s.reset and not s.active:
        require(len(cells) == 1, "Expected an active-low reset inverter")
        _, inverter = cells.popitem()
        require(
            inverter["type"] in ("$logic_not", "$not") and inverter["connections"]["A"] == clear,
            "Reset inversion changed",
        )
        clear = inverter["connections"]["Y"]
    require(not cells, "Unexpected logic in source attachment")
    nets = [p["net"] for p in pins]
    expected_connections = {
        "clk": ports[s.clock]["bits"],
        "clear": clear,
        "probe": [_connection(ports, k) for k in nets] or ["0"],
        **({"present": ports["ww_present"]["bits"]} if masked else {}),
        **{k: ports["ww_" + k]["bits"] for k in outputs},
    }
    require(
        observer["type"] == ("ww_guard" if guard else "ww_monitor")
        and observer["connections"] == expected_connections,
        "Observer or probe wiring changed",
    )
    if qualified:
        check_qualified_ports(modules, len(pins))
    return {"dut_ports": len(circuit.ports), "pin_bits": len(nets)}
