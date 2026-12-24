"""Check the long-delay pulse monitor on the AXI-Lite write example.

Run on locally generated, trusted hardware bundles. The original controller
and the exported RTL are compared via a protocol that fits in three bits.
No compiler imports, generated reference circuit, state graph or delay-table
semantics are used. This is an external PDR and SAT check.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import check_observer as reference
from check_observer import require

# Reviewed direct wrapper at the pin order below. Bind every port, the
# sampled reset and the clock without trusting a generated metadata claim.
ATTACHED = "c077db2742ea47ceb7462664064d6107559b33873cde75ce85fcb6c244c573b2"
PROJECT = "b9c4c63cca70e6ff410ed4b1b49ec5c0a012cc35597abac6746f0967b41cd776"
PINS = ["reg_wr_en", "s_axil_awready", "s_axil_wready"]

# Use the observer_miter interface to reuse clock, initialization, source
# and AIG input checks. This proof has no deadline-dependent state.
PROTOCOL = """`default_nettype none
module observer_miter #(parameter integer D=1)(
    input wire clk, rst, rearm,
    input wire [31:0] s_axil_awaddr, s_axil_wdata,
    input wire [2:0] s_axil_awprot,
    input wire [3:0] s_axil_wstrb,
    input wire s_axil_awvalid, s_axil_wvalid, s_axil_bready, reg_wr_wait, reg_wr_ack,
    output wire mismatch
);
    wire s_axil_awready, s_axil_wready, s_axil_bvalid, reg_wr_en;
    wire [31:0] reg_wr_addr, reg_wr_data;
    wire [1:0] s_axil_bresp;
    wire [3:0] reg_wr_strb;
    axil_reg_if_wr original(.*);
    wire queued = s_axil_awready && s_axil_awvalid && s_axil_wready
                 && s_axil_wvalid && s_axil_bvalid && !s_axil_bready;
    wire candidate = s_axil_awready && s_axil_wready;
    wire confirm = !s_axil_awready && !s_axil_wready && !reg_wr_en;
    wire clear = rst || rearm;
    reg sampled = 0;
    reg previous_candidate, recent, previous;
    always @(posedge clk) begin
        if (rst) sampled <= 1;
        previous_candidate <= !clear && candidate;
        recent <= !clear && queued;
        previous <= !clear && recent;
    end
    assign mismatch = sampled && !clear &&
        ((queued && !candidate) || (recent != (previous_candidate && confirm))
         || (candidate && (recent || previous)));
endmodule
`default_nettype wire
"""


def protocol():
    with tempfile.TemporaryDirectory() as tmp:
        wd = Path(tmp)
        dut = reference.DUT
        shutil.copyfile(reference.HERE / dut, wd / dut)
        require(reference.sha(wd / dut) == reference.SOURCE, "DUT revision changed")
        (wd / reference.MITER).write_text(PROTOCOL)
        return reference.prove(wd, 1, ["-DRESTART", dut])


YOSYS = """read_verilog -sv -noautowire monitor.sv
proc
select -assert-none ww_monitor/a:init
select -assert-count 3 ww_monitor/t:$dff
select -assert-count 3 ww_monitor/t:$dff ww_monitor/r:CLK_POLARITY=1'1 %i
select -assert-none ww_monitor/t:$dff ww_monitor/w:clk %co1:+[$dff,CLK] %d
expose ww_monitor/ww_memory ww_monitor/fill
read_verilog -sv -noautowire refine.sv
prep -top refine -flatten
memory_map
opt_clean
check -assert
sat -verify -seq 1 -enable_undef -set-def-inputs -set-init-def -prove now_ok 1
sat -verify -seq 2 -enable_undef -set-def-inputs -set-init-def -prove-skip 1 -prove step_ok 1
"""


def decode(sizes):
    """Independently rank all subsets with neighboring positions at least three apart."""
    seen = set()
    bits = ticks = 0
    code = []
    for k, span in enumerate(sizes):
        words = []
        for word in range(1 << span):
            ones = [i for i in range(span) if word & (1 << i)]
            if all(j - i >= 3 for i, j in itertools.pairwise(ones)):
                words.append(word)
        width = (len(words) - 1).bit_length()
        if span not in seen:
            seen.add(span)
            code.append(f"function [{span}:0] unpack_{span}(input [{width - 1}:0] q);")
            code.append("  case (q)")
            for i, word in enumerate(words):
                code.append(f"    {width}'d{i}: unpack_{span} = {span + 1}'d{(1 << span) + word};")
            code.extend([f"    default: unpack_{span} = 0;", "  endcase", "endfunction"])
        code.append(
            f"assign {{in_range[{k}], expanded[{ticks + span - 1}:{ticks}]}} = "
            f"unpack_{span}(ww_memory[{bits + width - 1}:{bits}]);"
        )
        bits += width
        ticks += span
    return bits, "\n".join(code)


def miter(sizes):
    d = sum(sizes)
    bits, body = decode(sizes)
    return f"""module refine(input wire clk, clear, queued, input wire [2:0] probe,
              output wire now_ok, step_ok);
    wire valid, alarm, sticky;
    wire [{bits - 1}:0] ww_memory;
    wire [{d.bit_length() - 1}:0] fill;
    ww_monitor dut(.*);
    // Three facts about the original device suffice. The first follows
    // by the definition of queued. The others follow from mismatch
    // in the PDR-checked protocol. They are ignored on clear.
    wire candidate = probe[1] && probe[2];
    wire confirm = !(|probe);
    reg previous_candidate;
    reg [{d - 1}:0] events, active;
    reg shadow_sticky;
    wire protocol = (!queued || candidate)
        && (events[0] == (previous_candidate && confirm))
        && !(candidate && |(events & 2'b11));

    wire [{d - 1}:0] expanded, required_activity;
    wire [{len(sizes) - 1}:0] in_range;
{body}
    genvar i;
    generate for (i=0; i<{d}; i=i+1) begin
        assign required_activity[i] = fill > i;
    end endgenerate
    // Only bit zero records an unresolved candidate. All older bits are
    // literally the queued-write events, even when a clear is imminent.
    wire [{d - 1}:0] unresolved = ((events >> 1) << 1) | previous_candidate;
    wire sparse = !(|(unresolved & ((unresolved >> 1) | (unresolved >> 2))));
    wire invariant = ((&in_range) && expanded == unresolved && sparse
        && (!events[0] || previous_candidate) && sticky == shadow_sticky
        && fill <= {d} && active == required_activity);

    // Establish the invariant from *any* state on clear. At an ordinary
    // edge, prove it is preserved under the protocol above. No serial
    // unrolling for D steps or assumptions about the DUT's initial FFs.
    wire applies = clear || (invariant && protocol);
    wire ready = !clear && active[{d - 1}];
    wire hit = ready && events[{d - 1}];
    assign now_ok = !applies || ((valid == ready) && (alarm == hit));
    reg applied;
    always @(posedge clk) begin
        applied <= applies;
        previous_candidate <= !clear && candidate;
        active <= clear ? 0 : (active << 1) | 1'b1;
        events <= clear ? 0 : (events << 1) | queued;
        shadow_sticky <= !clear && (shadow_sticky || hit);
    end
    assign step_ok = !applied || invariant;
endmodule
"""


def prove(source, prop, mutation=None):
    if mutation:
        old, new = mutation
        require(prop.count(old) == 1, "Mutation site changed")
        prop = prop.replace(old, new)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        (p / "monitor.sv").write_bytes(source)
        (p / "refine.sv").write_text(prop)
        (p / "refine.ys").write_text(YOSYS)
        result = subprocess.run(
            ["yosys", "-Q", "-s", "refine.ys"],
            cwd=p,
            timeout=300,
            env={**os.environ, "TMPDIR": "."},
            stderr=subprocess.STDOUT,
            stdout=subprocess.PIPE,
            text=True,
            check=False,
        )
    diagnostic = next(
        (s for s in result.stdout.splitlines() if "ERROR:" in s or "Resizing cell port" in s),
        result.stdout[-1000:],
    )
    if mutation:
        require(result.returncode != 0 and "proof did fail" in result.stdout, diagnostic)
    else:
        require(result.returncode == 0 and "Resizing cell port" not in result.stdout, diagnostic)
        require(
            result.stdout.count("SAT proof finished - no model found: SUCCESS!") == 2,
            "Missing induction proof",
        )
    return {
        "sha256": hashlib.sha256(prop.encode()).hexdigest(),
        "outcome": "counterexample" if mutation else "proved",
    }


def check(bundle, *, controls=False):
    report = json.loads((bundle / "report.json").read_bytes())
    model = json.loads((reference.HERE / "payload.json").read_bytes())
    # The literal queued predicate in both miters was reviewed for this
    # project. A matching edit to the report and input is insufficient.
    subject = json.dumps(model, sort_keys=True, separators=(",", ":")) + "\n"
    require(
        hashlib.sha256(subject.encode()).hexdigest() == PROJECT
        and report["binding"]["project"] == PROJECT
        and report["binding"]["sources"] == {reference.DUT: reference.SOURCE}
        and all(report[k] == model[k] for k in ("top", "clock", "reset", "event", "observed"))
        and not report["assume"]
        and report["sampling_phase"] == "before_rising_edge",
        "Expected the AXI-Lite write project",
    )
    require(reference.sha(bundle / "attached.sv") == ATTACHED, "Unrecognized direct attachment")
    spec = report["monitor"]
    sizes = spec["block_lengths"]
    require(
        spec["kind"] == "pulse"
        and spec["previous_samples"] == 0
        and spec["pulse_distance"] == 3
        and spec["candidate"] == [6, 7]
        and spec["confirm"] == [0]
        and spec["pins"] == [{"index": i, "net": k, "oldest": 0} for i, k in enumerate(PINS)],
        "Different pulse contract",
    )
    require(
        isinstance(sizes, list)
        and all(type(k) is int and 1 <= k <= 10 for k in sizes)
        and 1 <= sum(sizes) == spec["delay"] == report["implement"] <= 128,
        "Invalid partition",
    )
    source = (bundle / "monitor.sv").read_bytes()
    prop = miter(sizes)
    result = {
        "delay": spec["delay"],
        "partition": sizes,
        "monitor_sha256": hashlib.sha256(source).hexdigest(),
        "queue_refinement": prove(source, prop),
    }
    if controls:
        require(sum(sizes) >= 3, "Run controls at delay three or longer")
        result["mutations"] = {}
        for name, mutation in {
            "ignore_resolver": ("events[0] == (previous_candidate && confirm)", "1'b1"),
            "ignore_spacing": ("!(candidate && |(events & 2'b11))", "1'b1"),
            "ignore_event_origin": ("!queued || candidate", "1'b1"),
        }.items():
            result["mutations"][name] = prove(source, prop, mutation)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", nargs="+", type=Path)
    parser.add_argument(
        "--controls",
        action="store_true",
        help="Drop each premise separately and require a counterexample (delay >= 3).",
    )
    args = parser.parse_args()
    result = {
        "source_sha256": reference.SOURCE,
        "attached_sha256": ATTACHED,
        "protocol_sha256": hashlib.sha256(PROTOCOL.encode()).hexdigest(),
        "protocol_pdr": protocol(),
        "runs": [check(path, controls=args.controls) for path in args.bundle],
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
