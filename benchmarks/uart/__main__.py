"""Check every immediate UART menu and both emitted monitors on the upstream RTL."""

import argparse
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from run import ROOT, environment, obtain, usage

from wirewitness.capture import options
from wirewitness.common import digest, execute, tool
from wirewitness.diagnosis import Diagnosis
from wirewitness.engine import Project, verify_bundle
from wirewitness.spec import require

MENU = [
    ["rxd_reg"],
    ["bit_cnt"],
    ["prescale_reg"],
    ["m_axis_tvalid"],
    ["bit_cnt", "prescale_reg"],
]
# The order is hard-wired in compare.sv, independently of the compiler.
PINS = [
    *(f"bit_cnt[{i}]" for i in range(4)),
    "m_axis_tvalid",
    *sorted(f"prescale_reg[{i}]" for i in range(19)),
    "rxd_reg",
]


def script():
    trials = "\n".join(
        f"sat -seq 1 -set rst 0 -set bought {i} -prove collision 0 -show state_a -show state_b"
        for i in range(32)
    )
    return f"""read_verilog -sv uart_rx.v
proc
expose uart_rx/rxd_reg uart_rx/bit_cnt uart_rx/prescale_reg
read_verilog -sv now.sv
rename ww_monitor observer_now
read_verilog -sv late.sv
rename ww_monitor observer_late
read_verilog -sv compare.sv
hierarchy -check -top compare_uart
proc
setattr -unset init w:*
flatten
opt_clean
check -assert
{trials}
sat -seq 1 -set rst 0 -prove now_error 0 -verify
sat -seq 2 -set rst 0 -prove-skip 1 -prove late_error 0 -verify
sat -seq 2 -set rst 0 -prove-skip 1 -prove busy_collision 0 -falsify
"""


def unpack(states):
    """Re-evaluate both events on the specific upstream SAT witnesses."""
    words = []
    for state in states:
        word = [
            int(bits, 2) for bits in (state[0], state[1], state[2], state[3], state[4:8], state[8:])
        ]
        _, _, line, valid, count, timer = word
        event = bool(line and valid and count == 1 and timer == 0)
        groups = [line, count, timer, valid, (count, timer)]
        words.append((event, word, groups))
    (hit, bad, a), (other, clear, b) = sorted(words, reverse=True)
    require(hit and not other and bad[:2] == clear[:2], "Invalid opposing traces")
    different = sum(1 << i for i in range(5) if a[i] != b[i])
    return bad, clear, different


def outcomes(log, prices):
    parts = log.split("SAT proof finished - ")[1:]
    require(len(parts) == log.count("No constraints for initial state found.") == 35, "SAT count")
    results = [block.splitlines()[0] for block in parts]
    success, failure = "no model found: SUCCESS!", "model found: FAIL!"
    require(set(results) == {success, failure}, "Unexpected Yosys SAT status")
    require(results[32:] == [success, success, failure], "Wrong source control result")
    tests = []
    for mask, block in enumerate(parts[:32]):
        price = sum(p for i, p in enumerate(prices) if mask >> i & 1)
        row = {"mask": mask, "price": price, "sufficient": results[mask] == success}
        if not row["sufficient"]:
            pairs = re.findall(
                r"^\s*1\s+\\state_([ab])\s+\S+\s+\S+\s+([01]{27})\s*$", block, re.MULTILINE
            )
            require(len(pairs) == 2 and set(dict(pairs)) == {"a", "b"}, "Missing SAT witnesses")
            bad, clear, different = unpack([s for _, s in pairs])
            require(not mask & different, "Purchased groups differ")
            row.update({"hit": bad, "clear": clear})
        tests.append(row)
    return tests


def serial(args, design):
    """Replay the two monitors on actual serial input, with four ready schedules."""
    for original, name in (("now", "immediate"), ("late", "delayed")):
        text = (args.out / f"{original}.sv").read_text()
        require(text.count("module ww_monitor (") == 1, "Unexpected monitor declaration")
        changed = text.replace("module ww_monitor (", f"module observer_{original} (")
        (args.out / f"{name}.sv").write_text(changed)
    records = []
    for mode, name, first, second, alarms in (
        (0, "always", 83, 163, False),
        (1, "stalled", None, 166, True),
        (2, "at_target", 162, 166, True),
        (3, "one_earlier", 161, 166, False),
    ):
        execute(
            [
                tool("iverilog"),
                "-g2012",
                "-s",
                "uart_trial",
                f"-Puart_trial.MODE={mode}",
                "-o",
                "sim",
                "uart_rx.v",
                "immediate.sv",
                "delayed.sv",
                "serial_tb.sv",
            ],
            cwd=args.out,
            timeout=args.timeout,
        )
        output = execute([tool("vvp"), "sim"], cwd=args.out, timeout=args.timeout)
        lines = [s for s in output.splitlines() if not s.startswith("VCD info:")]
        accepted = [
            [int(t), int(x, 16)] for _, t, x in (s.split() for s in lines if s.startswith("ACCEPT "))
        ]
        now = [int(s.split()[1]) for s in lines if s.startswith("NOW ")]
        late = [int(s.split()[1]) for s in lines if s.startswith("LATE ")]
        require(lines[-1:] == ["END 170"], "Short serial run")
        expected = [[first, 0xA5]] if first is not None else []
        require(accepted == [*expected, [second, 0x3C]], "Wrong accepted UART bytes")
        require(now == ([162] if alarms else []) and late == ([163] if alarms else []), "Wrong alarms")
        records.append({"ready": name, "accepted": accepted, "immediate": now, "delayed": late})
    wave = args.out / "uart.vcd"
    raw = re.sub(rb"\A\$date\b.*?\$end\s*", b"", wave.read_bytes(), count=1, flags=re.DOTALL)
    wave.write_bytes(raw)
    verdicts = []
    for project, expected in (("uart_now", "ambiguous"), ("uart_rx", "failure")):
        trial = design[project].fresh()
        settings = options(trial.spec, "uart_trial", skip=162, reset="uart_trial.rst")
        result = Diagnosis(trial, raw, settings, timeout=args.timeout)
        result.certify(args.timeout)
        directory = args.out / project
        result.save(directory)
        checked = Diagnosis.replay(trial.fresh(), raw, settings, directory, args.timeout)
        require(
            checked.status == expected and checked.capture.unknown == 0, "Different capture verdict"
        )
        report = checked.report()
        verdicts.append(
            {
                "contract": project,
                "status": checked.status,
                "edge_times": report["edge_times"],
                "known_bits": report["known_bits"],
                "reason": report["reason"],
                "transcript_sha256": digest((directory / "closed.ww").read_bytes()),
                "replayed": True,
            }
        )
    return {"transfers": records, "capture_sha256": digest(raw), "diagnoses": verdicts}


def main():
    start = time.monotonic()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "build" / "upstream")
    p.add_argument("--bundles", type=Path, default=ROOT / "build" / "bench")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "uart-source")
    p.add_argument("--timeout", type=int, default=600)
    args = p.parse_args()
    args.out.mkdir(parents=True)
    data = {
        "format": "wirewitness.uart/1",
        **environment(args.out),
        "timeout_s": args.timeout,
        "driver_sha256": digest(Path(__file__).read_bytes()),
    }
    directory = HERE.parent
    meta = json.loads((directory / "sources.json").read_bytes())
    require(meta["uart_now"]["sha256"] == meta["uart_rx"]["sha256"], "Source mismatch")
    rtl_input = {"uart_rx.v": obtain(meta["uart_rx"], args.cache)}
    sources = dict(rtl_input)
    immediate = json.loads((directory / "cases/uart_now.json").read_bytes())
    records, designs = {}, {}
    for name, rtl, expected in (
        ("uart_now", "now.sv", PINS),
        ("uart_rx", "late.sv", ["overrun_error"]),
    ):
        cfg = json.loads((directory / "cases" / f"{name}.json").read_bytes())
        require({**cfg, "delay": 0} == immediate, "Contracts must differ only in delay")
        project = Project(cfg, rtl_input, seconds=args.timeout)
        designs[name] = project
        bundle = args.bundles / name
        trial = verify_bundle(project, bundle, eda=False, timeout=args.timeout)
        report = trial.report()
        require([pin["net"] for pin in report["pins"]] == expected, "Unexpected observer pins")
        require(report["observed"] == ["overrun_error", "busy"], "Free bits changed")
        require([a["signals"] for a in report["actions"]] == MENU, "Different menu")
        require(report["start"] == "any" and report["history"] == 0, "Expected arbitrary entry")
        require(report["delay"] == int(name == "uart_rx") and not report["assume"], "Changed window")
        sources[rtl] = trial.hardware()["monitor.sv"]
        records[name] = {
            "binding": project.binding,
            "monitor_sha256": digest(sources[rtl].encode()),
            "transcript_sha256": digest((bundle / "closed.ww").read_bytes()),
            "selected": report["selected"],
            "cost": trial.cost,
            "cut_depth": trial.record["cut"],
        }
    for filename in ("compare.sv", "serial_tb.sv"):
        sources[filename] = (HERE / filename).read_text()
    sources["check.ys"] = script()
    for filename, text in sources.items():
        (args.out / filename).write_text(text)
    log = execute([tool("yosys"), "-Q", "-T", "check.ys"], cwd=args.out, timeout=args.timeout)
    prices = [action["cost"] for action in immediate["candidates"]]
    tests = outcomes(log, prices)
    optimum = min(t["price"] for t in tests if t["sufficient"])
    best = [t["mask"] for t in tests if t["price"] == optimum and t["sufficient"]]
    now = records["uart_now"]
    require(now["cost"] == optimum and records["uart_rx"]["cost"] == 0, "Wrong prices")
    require(sum(1 << i for i in now["selected"]) in best, "Immediate plan failed")
    data.update(
        {
            "source": meta["uart_rx"],
            "inputs_sha256": {k: digest(v.encode()) for k, v in sources.items()},
            "plans": records,
            "witness_fields": [
                "overrun_error",
                "busy",
                "rxd_reg",
                "m_axis_tvalid",
                "bit_cnt",
                "prescale_reg",
            ],
            "tests": tests,
            "minimum": optimum,
            "minimum_masks": best,
            "immediate_exact": True,
            "delayed_exact": True,
            "busy_collision": True,
            "serial": serial(args, designs),
            **usage(start),
        }
    )
    (args.out / "results.json").write_text(json.dumps(data, indent=2) + "\n")
    print("Sufficient masks", [t["mask"] for t in tests if t["sufficient"]], "minimum", optimum)


if __name__ == "__main__":
    main()
