"""Rebuild finite control models from scratch and score all live probe groups.

Run in this directory with --root pointing at the WireWitness checkout.
The oracle never imports the compiler. All RTL input is selected from a pinned plan.
"""

import argparse
import hashlib
import json
import subprocess
from collections import deque
from pathlib import Path
from time import perf_counter

from delay_oracle import plans

HERE = Path(__file__).resolve().parent
PLAN = HERE


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signals(cfg):
    paid = [name for g in cfg.get("candidates", []) for name in g["signals"]]
    return list(dict.fromkeys([*cfg["observed"], *paid]))


def state_width(top):
    return {"sfifo": 6, "prim_filter": 4, "dispatch": 5, "axis_register": 3, "resource": 4}[top]


def origin(top):
    # FIFO state includes empty flag bit 0, full flag bit 1 and fill above both.
    return 1 if top == "sfifo" else 0


def pack(values):
    return sum(int(v) << i for i, v in enumerate(reversed(values)))


def model(config, state, inputs):
    """Independent control recurrences. Do not use synthesized state numbers."""
    cfg = config["project"]
    a, b = inputs & 1, inputs >> 1
    names = {name: (inputs >> k) & 1 for k, name in enumerate(config["inputs"])}
    top = cfg["top"]
    if top == "axis_register":
        ready, valid, temp = ((state >> k) & 1 for k in (2, 1, 0))
        names.update(s_axis_tready=ready, m_axis_tvalid=valid)
        # Packed occupancy of the skid and master stages. After the reset
        # bubble, upstream ready is high whenever the skid slot is empty.
        event = a and ready and valid and not b
        q = valid + temp + (a and ready) - (b and valid)
        nxt = pack((q < 2, q >= 1, q == 2))
    elif top == "prim_filter":
        if cfg.get("assume") and not b:
            return None
        level, history = state >> 3, state & 7
        names.update(filter_o=level if b else a, stored_value_q=level)
        last = (history << 1) | a
        after = a if last in (0, 15) else level
        event = not level and after
        nxt = (after << 3) | (last & 7)
    elif top == "sfifo":
        q = state >> 2
        assert (state & 3) == ((q == 8) << 1) | (q == 0)
        names.update(o_full=int(q == 8))
        event = q == 8 and b
        q += b * (q < 8) - a * (q > 0)
        nxt = (q << 2) | ((q == 8) << 1) | (q == 0)
    elif top == "dispatch":
        prev, accepted, parity, carry, status = ((state >> k) & 1 for k in (4, 3, 2, 1, 0))
        event = a and not b
        names.update(sent=accepted, toggle=parity, status=status)
        nxt = pack((a, a and b, parity ^ (prev and not accepted), parity, carry))
    elif top == "resource":
        n = cfg["parameters"]["STEPS"]
        event = state == n
        names.update(finishing=int(event))
        nxt = 0 if event else state + 1 if state or (a and b) else 0
    else:
        raise ValueError(top)
    word = sum(names[k] << j for j, k in enumerate(signals(cfg)))
    return word, int(event), nxt


def reach(config):
    cfg = config["project"]
    reset = origin(cfg["top"])
    seen = {reset: []}
    todo = deque([reset])
    rows = []
    while todo:
        current = todo.popleft()
        for x in range(4):
            edge = model(config, current, x)
            if edge is None:
                continue
            word, event, after = edge
            rows.append((current, x, word, event, after))
            if after not in seen:
                seen[after] = [*seen[current], x]
                todo.append(after)
    return seen, rows


def make_bench(config, rows):
    cfg = config["project"]
    top = cfg["top"]
    clk, rst = cfg["clock"], cfg["reset"]["signal"]
    taps = signals(cfg)
    trace = ",".join("dut." + k for k in reversed(taps))
    state = ",".join("dut." + s.strip() for s in config["pre_edge_state"].split(","))
    event = {
        "axis_register": "dut.genblk1.store_axis_input_to_temp && dut.s_axis_tvalid",
        "prim_filter": "!dut.stored_value_q && dut.update_stored_value && dut.filter_i",
        "sfifo": "dut.i_wr && dut.o_full",
        "dispatch": "dut.offer && !dut.ready",
        "resource": "dut.finishing",
    }[top]
    # Fixed binary data-path choices. Pins and controls are named, never positional.
    conn = [f".{clk}(clk)", f".{rst}(rst)"]
    conn += [f".{name}(u[{i}])" for i, name in enumerate(config["inputs"])]
    if top == "axis_register":
        conn += [f".s_axis_t{name}('0)" for name in ("data", "keep", "last", "id", "dest", "user")]
    if top == "sfifo":
        conn.append(".i_data(rst ? 8'h00 : 8'h2d)")
    params = ",".join(f".{name}({value})" for name, value in cfg.get("parameters", {}).items())
    p = f"#({params})" if params else ""
    active = cfg["reset"]["active"]
    return f"""module experiment;
    reg clk=0, rst;
    reg [1:0] u;
    integer status, fd, n, x, j;
    {top} {p} dut({",".join(conn)});
    wire [{state_width(top) - 1}:0] state={{{state}}};
    wire [{len(taps) - 1}:0] taps={{{trace}}};
    wire event_now={event};
    task edge_up;
        begin #1 clk=1; #1 clk=0; #1; end
    endtask
    initial begin
        fd=$fopen("inputs", "r");
        repeat ({len(rows)}) begin
            u=0; rst={active}; edge_up;
            rst={1 - active}; #1;
            if(state!=={state_width(top)}'d{origin(top)}) $fatal(1,"Wrong reset image");
            if($fscanf(fd,"%d",n)!=1) $fatal(1,"Bad path");
            for(j=0;j<n;j=j+1) begin
                if($fscanf(fd,"%d",x)!=1) $fatal(1,"Bad prefix");
                u=x; edge_up;
            end
            if($fscanf(fd,"%d",x)!=1) $fatal(1,"Bad target");
            u=x; #1;
            $write("ROW %0d %0d %0d %0d ",state,u,taps,event_now);
            edge_up;
            $display("%0d",state);
        end
        $finish;
    end
endmodule
"""


def simulate(cfg, seen, rows, source, folder):
    folder.mkdir()
    (folder / "project.json").write_text(json.dumps(cfg["project"], indent=2, sort_keys=True) + "\n")
    (folder / source.name).write_bytes(source.read_bytes())

    def execute(*args):
        result = subprocess.run(
            args, check=False, cwd=folder, text=True, capture_output=True, timeout=90
        )
        if result.returncode:
            raise RuntimeError(f"Failure {args}: {result.stderr[-600:]} {result.stdout[-300:]}")
        return result.stdout

    (folder / "tb.sv").write_text(make_bench(cfg, rows))
    (folder / "inputs").write_text(
        "".join(" ".join(map(str, (len(seen[s]), *seen[s], x))) + "\n" for s, x, _, _, _ in rows)
    )
    execute("iverilog", "-g2012", "-s", "experiment", "-o", "bench", source, "tb.sv")
    output = execute("vvp", "bench")
    (folder / "output.log").write_text(output)
    physical = [
        tuple(map(int, line.split()[1:])) for line in output.splitlines() if line.startswith("ROW ")
    ]
    if physical != rows:
        for a, b in zip(physical, rows, strict=True):
            if a != b:
                raise ValueError((a, b))
        raise ValueError("Incomplete Icarus table")
    return {
        "paths": len(rows),
        "rows_sha256": hashlib.sha256(json.dumps(physical).encode()).hexdigest(),
    }


def compile_case(config, source, folder):
    cfg = config["project"]
    taps = signals(cfg)
    paths, rows = reach(config)
    independent = simulate(config, paths, rows, source, folder)
    # Densify state IDs. The first reachable element is reset by construction.
    ids = {s: i for i, s in enumerate(paths)}
    graph = sorted({(ids[s], word, event, ids[d]) for s, _, word, event, d in rows})

    def mask(names):
        return sum(1 << taps.index(k) for k in set(names))

    free = mask(cfg["observed"])
    groups = [(mask(g["signals"]), g["cost"]) for g in cfg.get("candidates", [])]
    start = perf_counter()
    scores = plans(graph, 1, free, groups)
    timing = round((perf_counter() - start) * 1000, 3)
    return {
        "source_sha256": sha(source),
        "signals": taps,
        "free": free,
        "groups": groups,
        "control_values": list(ids),
        "moves": graph,
        "initial": 1,
        "reset_paths": list(paths.values()),
        "verified_icarus": independent,
        "score_ms": timing,
        "prediction_match": scores["frontier"] == config["prediction"],
        **scores,
    }


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--root", required=True, type=Path)
    args.add_argument("--out", required=True, type=Path)
    options = args.parse_args()
    run = options.out.resolve()
    run.mkdir(parents=True)
    manifest = json.loads((PLAN / "protocol.json").read_bytes())
    pins = {
        path: digest
        for digest, path in (l.split() for l in (PLAN / "sources.txt").read_text().splitlines())
    }
    if sha(PLAN / "protocol.json") != pins["benchmarks/horizon/protocol.json"]:
        raise ValueError("Reference protocol changed")
    measurements = {"protocol_sha256": sha(PLAN / "protocol.json"), "profiles": {}}
    for name, config in manifest["cases"].items():
        file = config["file"]
        source = {
            "dispatch.sv": "src/wirewitness/examples/dispatch.sv",
            "resource.sv": "benchmarks/horizon/resource.sv",
        }.get(file, file)
        src = (options.root / source).resolve()
        if sha(src) != pins[source]:
            raise ValueError("RTL file changed: " + str(src))
        try:
            result = compile_case(config, src, run / name)
            print(
                name,
                len(result["control_values"]),
                len(result["moves"]),
                result["frontier"],
                max(r["beliefs"] for r in result["projections"]),
                max(r["pairs"] for r in result["projections"]),
                result["score_ms"],
                "PASS" if result["prediction_match"] else "PREDICTION FAILED",
                flush=True,
            )
        except (TimeoutError, ValueError, RuntimeError) as exc:
            result = {"error": str(exc), "prediction_match": False}
            print(name, result, flush=True)
        measurements["profiles"][name] = result
    (run / "results.json").write_text(json.dumps(measurements, indent=2, sort_keys=True) + "\n")
    if not all(v["prediction_match"] for v in measurements["profiles"].values()):
        raise SystemExit("Some predictions were unconfirmed.")


if __name__ == "__main__":
    main()
