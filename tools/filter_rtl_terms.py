"""Quote the two scalar monitor netlists and their exposed filter circuits.

Only closed names generated below can enter AnTT. The structural fingerprints
of instrumented.sv pin the declarations, always blocks, reset polarity, LHSs
and full top-level connections. The expressions are parsed separately.
"""

from __future__ import annotations

import re

from scan_terms import bit, bits, expect

from wirewitness.common import digest

LAYOUT = (
    "06f9abf30ab30c1daa4bd326460641a48abdafe1228af7b81277fa37b6d45868",
    "db00b5ce66da71064508313c303b65aefb392da258f5cd81cbe0d3c342fc90d2",
)
ASSIGN = re.compile(
    r"^  assign (\S+) = (.+);$|^    else (\S+) +<= (.+);$|^    if \(!rst_ni\) (\S+) +<= 1'h([01]);$",
    re.MULTILINE,
)


def exposed(raw, delay):
    """Lift scalar aliases, inverters, OR terms, muxes and five register updates."""
    expect(len(raw) <= 8192, "Oversized exposed circuit")
    nets, data, reset = {}, {}, {}

    def field(m):
        key, rhs = m[m.lastindex - 1], m[m.lastindex]
        group = (nets, data, reset)[m.lastindex // 2 - 1]
        expect(key not in group, "Repeated assignment")
        group[key] = rhs
        return m[0][: m.start(m.lastindex) - m.start()] + "?;"

    skeleton = ASSIGN.sub(field, raw.decode("ascii"))
    expect(digest(skeleton.encode()) == LAYOUT[delay], "Unexpected exposed module or wiring")
    registers = [rf"\stored_vector_q_reg[{i}]" for i in range(3)]
    registers.extend(["ww_taps" if delay else r"\ww_taps_reg[1]", "unused_stored_vector_q_msb"])
    expect(set(registers) == data.keys() == reset.keys(), "Unexpected register targets")
    names = dict(zip(registers, ("q.0", "q.1", "q.2", "q.3", "m"), strict=True))
    names.update(filter_i="x", enable_i="e", rst_ni="true")
    active = set()

    def ref(name):
        if name not in names:
            expect(name in nets and name not in active, "Unknown net or cycle in exposed circuit")
            active.add(name)
            names[name] = expression(nets[name])
            active.remove(name)
        return names[name]

    def expression(rhs):
        if "\\" in rhs:
            # The space terminates the escaped SV identifier.
            expect(rhs.endswith(" ") and rhs[:-1] in registers, "Invalid escaped identifier")
            return ref(rhs[:-1])
        fields = rhs.split(" ")
        if len(fields) == 1:
            term = f"(not {ref(rhs[1:])})" if rhs.startswith("~") else ref(rhs)
        elif len(fields) == 3 and fields[1] in ("|", "&"):
            a, op, b = fields
            term = f"({ref(a)} {op * 2} {ref(b)})"
        elif len(fields) == 5 and fields[1::2] == ["?", ":"]:
            term = f"(cond {ref(fields[0])} {ref(fields[2])} {ref(fields[4])})"
        else:
            raise ValueError("Unsupported exposed expression")
        expect(len(term) <= 1024, "Oversized expression")
        return term

    for signal in nets:
        ref(signal)
    taps = ref("ww_taps") if delay else f"({ref('ww_taps[0]')}, {ref('ww_taps[1]')})"
    reg = [expression(data[k]) for k in registers]
    clr = [bit(int(reset[k])) for k in registers]
    output = ref("filter_o")
    stored, update = ref("stored_value_q"), ref("update_stored_value")
    vectors = [", ".join(ref(f"stored_vector_{name}[{j}]") for j in range(4)) for name in ("q", "d")]
    ty = "Bool" if delay else "Duo"
    return f"""abbrev pub reset-{delay} : Quad × Bool
reset-{delay} = (({", ".join(clr[:4])}), {clr[4]})
abbrev pub net-{delay} : Quad → Bool → Bool → Bool → Image × {ty}
net-{delay} q m e x =
    (((q, (e, x, {output}, {stored}), (not {stored} && {update}) && x,
      ({", ".join(reg[:4])})), {reg[4]}, {update},
      ({vectors[0]}), ({vectors[1]}), {ref("filter_synced")}), {taps})"""


HEADER = """module ww_monitor (
    input  wire clk,
    input  wire clear,
    input  wire [{hi}:0] probe,
    output wire valid,
    output wire alarm,
    output reg  sticky
);
"""
FAST = r"""    reg \[1:0\] fill;
    always @\(posedge clk\) begin
        if \((?P<clr>!?clear)\) fill <= 0;
        else if \(fill < 2'd(?P<top>[0-3])\) fill <= fill \+ 1'b1;
    end
    assign valid = (?P<enable>!?clear) (?P<vop>&&|\|\|) \(fill >= 2'd(?P<threshold>[0-3])\);
    reg \[2:0\] past_0;
    always @\(posedge clk\) past_0 <= \{past_0\[(?P<slice>1:0|2:1)\], (?P<take>~?probe\[[01]\])\};
"""
LATE = r"""    reg \[0:0\] fill;
    always @\(posedge clk\) fill <= (?P<fill>!?clear);
    assign valid = (?P<enable>!?clear) (?P<vop>&&|\|\|) \(fill >= 1'd(?P<threshold>[01])\);
    reg \[0:0\] past_0;
    always @\(posedge clk\) past_0 <= (?P<take>~?probe\[0\]);
"""
TAIL = r"""    assign alarm = (?P<valid>!?valid) (?P<aop>&&|\|\|) (?P<gate>!?gate_[0-9]{1,2});
    always @\(posedge clk\) begin
        if \((?P<rst>!?clear)\) sticky <= 1'b(?P<zero>[01]);
        else if \((?P<set>!?alarm)\) sticky <= 1'b(?P<one>[01]);
    end
endmodule
"""


def monitor(raw, delay):
    """The whole module must match. Accept only previously bound, one-bit gate operands."""
    expect(len(raw) <= 2048, "Oversized monitor")
    text = raw.decode("ascii")
    pins = ["stored_value_q"] if delay else ["filter_i", "stored_value_q"]
    header = (
        "// WireWitness. Sample the combinational outputs just before each rising edge.\n"
        f"// Target age {delay}. Discard the first {1 if delay else 3} samples after clear.\n"
        "// Assert synchronous clear for at least one edge before use.\n"
        + "".join(f"// probe[{i}] = {name}\n" for i, name in enumerate(pins))
        + HEADER.format(hi=len(pins) - 1)
    )
    expect(text.startswith(header), "Unexpected monitor header or probe map")
    ids = [4] if delay else [7, 8, 9, 10]
    logic = "".join(
        rf"    wire gate_{k} = (?P<a{k}>\S+) (?P<op{k}>[&|]) (?P<b{k}>\S+);" + "\n" for k in ids
    )
    m = re.fullmatch((LATE if delay else FAST) + logic + TAIL, text[len(header) :])
    expect(m is not None, "Unsupported monitor module")
    refs = (
        {"probe[0]": "s", "past_0[0]": "q.1"}
        if delay
        else {"probe[0]": "x", "probe[1]": "s", **{f"past_0[{i}]": f"q.1.{i}" for i in range(3)}}
    )

    def wire(name, term=None):
        source = m[name]
        if term is None:
            term = refs.get(source.removeprefix("~").removeprefix("!"))
        expect(term is not None and not source.startswith(("~!", "!!")), "Unknown gate operand")
        return f"(not {term})" if source[0] in "!~" else term

    def op(name):
        return "&&" if m[name] in ("&", "&&") else "||"

    sample = wire("take")
    for k in ids:
        refs[f"gate_{k}"] = f"({wire(f'a{k}')} {op(f'op{k}')} {wire(f'b{k}')})"
    ty = "Lag" if delay else "Fast"
    args = "s" if delay else "x s"
    bools = "Bool" if delay else "Bool → Bool"
    if delay:
        fill = wire("fill", "c")
        valid = f"ge-one q.0 {bit(int(m['threshold']))}"
    else:
        threshold = bits(int(m["top"]), 2)
        fill = f"cond {wire('clr', 'c')} empty-count (cond (not (ge q.0 {threshold})) (increment q.0) q.0)"
        valid = f"ge q.0 {bits(int(m['threshold']), 2)}"
        start = int(m["slice"][-1])
        sample = f"({sample}, q.1.{start}, q.1.{start + 1})"
    alarm = f"(alarm-{delay} q c {args})"
    return f"""abbrev pub valid-{delay} : {ty} → Bool → Bool
valid-{delay} q c = {wire("enable", "c")} {op("vop")} {valid}

abbrev pub gate-{delay} : {ty} → {bools} → Bool
gate-{delay} q {args} = {wire("gate")}

abbrev pub alarm-{delay} : {ty} → Bool → {bools} → Bool
alarm-{delay} q c {args} = {wire("valid", f"(valid-{delay} q c)")} {op("aop")} gate-{delay} q {args}

abbrev pub step-{delay} : {ty} → Bool → {bools} → {ty}
step-{delay} q c {args} =
    ({fill}, {sample},
     cond {wire("rst", "c")} {bit(int(m["zero"]))} (cond {wire("set", alarm)} {bit(int(m["one"]))} q.2))"""


def detector(record, delay):
    """Lift the signed-edge AIG in the compact record separately from monitor.sv."""
    terms = (
        {"stored_value_q@0": "s", "stored_value_q@1": "q.1"}
        if delay
        else {
            "filter_i@0": "x",
            "stored_value_q@0": "s",
            **{f"filter_i@{j + 1}": f"q.1.{j}" for j in range(3)},
        }
    )
    nodes = record["nodes"]
    expect(isinstance(nodes, list) and len(nodes) == (3 if delay else 9), "Unexpected detector size")
    graph = {1: "true"}

    def ref(n):
        expect(type(n) is int and abs(n) in graph, "Invalid detector edge")
        return f"(not {graph[-n]})" if n < 0 else graph[n]

    for index, node in enumerate(nodes, 2):
        if isinstance(node, str):
            expect(node in terms, "Unknown or repeated detector input")
            graph[index] = terms.pop(node)
        else:
            expect(isinstance(node, list) and len(node) == 2, "Expected a two-input AND")
            graph[index] = f"({ref(node[0])} && {ref(node[1])})"
    expect(not terms, "Missing detector inputs")
    ty = "Lag → Bool" if delay else "Fast → Bool → Bool"
    inputs = "s" if delay else "x s"
    return (
        f"abbrev pub detector-{delay} : {ty} → Bool\n"
        f"detector-{delay} q {inputs} = {ref(record['root'])}"
    )
