#!/usr/bin/env python3
"""Check the candidate against the versioned checkout before executing it."""

import argparse
import gzip
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import zlib
from pathlib import Path

from release import CHECKER, PACKAGE, VERSION, checker_files, digest, files


def check(path: Path, notices=None, *, checker_only=False):
    expected = files(notices=notices)
    package = CHECKER if checker_only else PACKAGE
    if checker_only:
        expected = checker_files(expected)
    with tempfile.TemporaryDirectory(prefix="wirewitness release ") as temp:
        root = Path(temp).resolve() / package
        try:
            with gzip.open(path, "rb") as stream, tarfile.open(fileobj=stream, mode="r:") as archive:
                for item in archive:
                    name = item.name.removeprefix(package + "/")
                    if not item.isfile() or name == item.name or name not in expected:
                        raise SystemExit(f"Unexpected archive member {item.name!r}")
                    data, mode = expected.pop(name)
                    if (
                        item.size != len(data)
                        or item.mode != mode
                        or archive.extractfile(item).read() != data
                    ):
                        raise SystemExit(f"Changed archive member {name}")
                    dest = root / name
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open("xb") as f:
                        f.write(data)
                    dest.chmod(mode)
                # tarfile stops at the first zero block. Consume the second
                # block and record padding through EOF to validate the gzip CRC.
                tail = stream.read(tarfile.RECORDSIZE + 1)
                if (
                    not tarfile.BLOCKSIZE <= len(tail) <= tarfile.RECORDSIZE
                    or any(tail)
                    or stream.tell() % tarfile.RECORDSIZE
                ):
                    raise SystemExit("Invalid archive trailer")
        except (EOFError, OSError, tarfile.TarError, zlib.error) as exc:
            raise SystemExit(f"Invalid archive. {exc}") from exc
        if expected:
            raise SystemExit("Missing files " + ", ".join(sorted(expected)[:5]))
        if checker_only:
            env = {**os.environ, "WIREWITNESS_KERNEL": str(root / "wirewitness-kernel")}
            env.pop("WIREWITNESS_REPLAY", None)
            report = subprocess.run(
                [sys.executable, Path(__file__).resolve().parents[1] / "ww", "doctor"],
                env=env,
                timeout=240,
                check=True,
                text=True,
                stdout=subprocess.PIPE,
            )
            if (
                str(root / "wirewitness-replay") not in report.stdout
                or "Confined replay passed" not in report.stdout
            ):
                raise SystemExit("Doctor did not use the wheel companion's replay checker")
            print(report.stdout, flush=True)
        else:
            smoke(root, root.parent / "user workspace")


def smoke(root, work):
    """Use only the extracted CLI and checker from a fresh, unrelated working directory."""
    work.mkdir()
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "WIREWITNESS_KERNEL", "WIREWITNESS_REPLAY"):
        env.pop(key, None)
    env["PYTHONNOUSERSITE"] = env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PATH"] = str(root / "build") + os.pathsep + env["PATH"]
    kernel = root / "build/wirewitness-kernel"
    kernel_hash = digest(kernel.read_bytes())
    companion = root / "build/wirewitness-replay"
    replay_hash = digest(companion.read_bytes())

    def run(*args):
        return subprocess.run(
            [root / "ww", *args], env=env, cwd=work, check=True, text=True, stdout=subprocess.PIPE
        ).stdout

    def proof(bundle):
        folder = work / bundle
        receipt = json.loads((folder / "proof.json").read_bytes())
        transcript = folder / "closed.ww"
        if (
            receipt["kernel_sha256"] != kernel_hash
            or receipt["replay_sha256"] != replay_hash
            or receipt["transcript_sha256"] != digest(transcript.read_bytes())
        ):
            raise SystemExit(f"Unexpected checker or transcript in {bundle}")

    def compile_and_replay(command, example, *flags):
        run("init", example, "--example", example)
        args = [command, example + "/project.json", *flags, "--timeout", "300", "--json"]
        bundle = example + "-result"
        built = json.loads(run(*args, "--synth", "-o", bundle))
        proof(bundle)
        replayed = json.loads(run(*args, "--replay", bundle))
        # Replay revalidates the RTL but does not regenerate mapping estimates.
        mapping = built.pop("mapping")
        if (
            replayed.pop("mapping") is not None
            or replayed != built
            or built["proof"] != "rattle"
            or not built["questions"]
        ):
            raise SystemExit(f"Unexpected {example} replay")
        print(f"{command} replayed {built['questions']} native obligations", flush=True)
        return built, mapping

    if run("--version").strip() != VERSION:
        raise SystemExit("The extracted CLI version differs from the archive")
    doctor = run("doctor")
    print(doctor, flush=True)
    if str(kernel) not in doctor or str(companion) not in doctor or replay_hash not in doctor:
        raise SystemExit("Doctor did not find and run both packaged checkers")
    example = root / "docs/evidence/mailbox/closed.ww"
    if json.loads(run("replay", example, "--json")) != {
        "format": "wirewitness.replay/1",
        "status": "accepted",
        "scope": "transcript",
        "transcript_sha256": digest(example.read_bytes()),
        "bytes": example.stat().st_size,
        "replay_sha256": replay_hash,
    }:
        raise SystemExit("Standalone replay did not bind the shipped mailbox bytes and checker")
    run("init", "project")
    run("build", "project/project.json", "-o", "result", "--timeout", "300")
    proof("result")
    result = json.loads(run("verify", "project/project.json", "result", "--json", "--timeout", "300"))
    if result["cost"] != 2 or result["proof"] != "rattle" or not result["eda"]["monitor_replay"]:
        raise SystemExit("Unexpected installed smoke test result")

    # Run unedited RTL shipped in the archive, outside the checkout.
    def trial(example, output, expected, *flags):
        common = ["trial", root / example, "--timeout", "300", "--json"]
        record = json.loads(run(*common, *flags, "-o", output))
        proof(output)
        replayed = json.loads(run(*common, "--replay", output))
        tape = work / output / "closed.ww"
        replay = json.loads(run("replay", tape, "--json"))
        actual = (
            record["minimum_raw"],
            len(record["raw_edges"]),
            len(record["sticky_edges"]),
            record["clocks"],
        )
        if (
            actual != expected
            or record != replayed
            or not record["clock_optimal"]
            or not record["read_optimal"]
            or record["proof"] != "rattle"
            or not record["eda"]["alternative_rejected"]
            or replay["transcript_sha256"] != digest(tape.read_bytes())
            or replay["replay_sha256"] != replay_hash
            or b'id="experiment">' not in (work / output / "report.html").read_bytes()
        ):
            raise SystemExit(f"Unexpected packaged trial {output} at {actual}")
        return record

    reserve = "examples/trial/reserve/project.json"
    short = trial(reserve, "five", (1, 2, 1, 5), "--family", "cube", "--raw-budget", "2")
    long = trial(reserve, "nine", (1, 1, 2, 9), "--family", "cube", "--raw-budget", "0")
    if long["status"] != "over_budget" or short["status"] == "over_budget":
        raise SystemExit("The trial did not report insufficient direct access")
    adapter = trial(
        "integration/width_trial/project.json",
        "adapter",
        (4, 4, 2, 14),
        "--family",
        "boolean",
        "--keep-pins",
    )
    if not adapter["normalization"] or len(adapter["pins_lsb"]) != 4:
        raise SystemExit("No verified dormant projection on the packaged width converter")
    # No mixing issued experiments and a different project during replay.
    crossed = subprocess.run(
        [root / "ww", "trial", root / reserve, "--replay", "adapter", "--no-eda"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if crossed.returncode != 2 or "Yosys netlist changed" not in crossed.stderr:
        raise SystemExit("Replayed the width converter test against the wrong circuit")
    print("Replayed both trial budgets and the four-pin width converter", flush=True)

    sweep = json.loads(run("sweep", "project/project.json", "--through", "2", "--json"))
    if [(r["delay"], r["cost"], r["proof"]) for r in sweep] != [
        (0, 2, "rattle"),
        (1, 0, "rattle"),
        (2, 0, "rattle"),
    ]:
        raise SystemExit("Unexpected mailbox frontier in the quick start")
    quick = ["project/project.json", "--delay", "1", "--full-model", "--json", "--timeout", "300"]
    build = json.loads(run("build", *quick, "--synth", "-o", "quick"))
    proof("quick")
    again = json.loads(run("verify", quick[0], "quick", *quick[1:]))
    if (
        build["cost"] != 0
        or build["certificate_path"] != "optimum"
        or not build["mapping"]["lut4"]
        or again != {**build, "mapping": None}
        or not (work / "quick/report.html").is_file()
    ):
        raise SystemExit("Unexpected delayed mailbox detector in the quick start")
    print("Quick start replayed both detector and price", flush=True)

    filters = root / "integration/filters"
    config = filters / "marginal.json"
    args = ["allocate", config, "--json", "--timeout", "480"]
    curve = json.loads(run(*args, "--delay", "0", "--history", "4", "-o", "curve"))
    proof("curve")
    choice = json.loads(run(*args, "--replay", "curve", "--data-bits", "2"))
    if (
        curve.pop("decision")["name"] != "s5"
        or choice.pop("decision")["name"] != "s3"
        or choice != curve
        or not curve["complete"]
        or [(p["states"], p["cost"]) for p in curve["points"]] != [(1, 4), (2, 2), (3, 1), (5, 0)]
        or not (work / "curve/report.html").is_file()
    ):
        raise SystemExit("Unexpected probe allocation in the filter example")
    for name, expect in (("s5", "ambiguous"), ("s3", "failure")):
        args = [
            "scan",
            config,
            filters / f"near-miss-{name}.vcd",
            "--from-allocation",
            "curve",
            "--plan",
            name,
            "--tap-bus",
            "near_miss.captured",
            "--scope",
            "near_miss",
            "--skip",
            "1",
            "--anchor",
            "reset",
            "--reset-net",
            "near_miss.rst_ni",
            "--at",
            "4",
            "--timeout",
            "480",
            "--json",
        ]
        capture = json.loads(run(*args, "-o", name))
        proof(name)
        if (
            capture["focus"]["verdict"] != expect
            or capture["unknown"] != 1
            or capture != json.loads(run(*args, "--replay", name))
        ):
            raise SystemExit(f"Unexpected allocation recording on {name}")
    print("Four filter allocations and two recordings replayed", flush=True)

    run("init", "trial", "--example", "denied")
    args = ["allocate", "trial/project.json", "--json", "--timeout", "420"]
    installed = json.loads(
        run(
            *args,
            "--pipeline",
            "--delay",
            "5",
            "--history",
            "2",
            "--erasures",
            "1",
            "--data-bits",
            "4",
            "-o",
            "monitors",
        )
    )
    proof("monitors")
    changed = json.loads(run(*args, "--replay", "monitors", "--data-states", "15"))
    if (
        installed.pop("decision")["name"] != "b4"
        or changed.pop("decision")["name"] != "b3"
        or installed != changed
        or not installed["complete"]
        or [(q["bits"], q["cost"]) for q in installed["points"]] != [(3, 18), (4, 7)]
    ):
        raise SystemExit("Unexpected masked pipeline allocation")
    for name, lost in (("fixed", 0), ("switched", 1)):
        args = [
            "scan",
            "trial/project.json",
            root / f"integration/erasures/{name}.vcd",
            "--from-allocation",
            "monitors",
            "--plan",
            "b4",
            "--tap-bus",
            "top.tap",
            "--present-bus",
            "top.present",
            "--clock",
            "top.clk",
            "--reset-net",
            "top.reset",
            "--skip",
            "1",
            "--anchor",
            "reset",
            "--at",
            "4",
            "--timeout",
            "420",
            "--json",
        ]
        report = json.loads(run(*args, "-o", name))
        proof(name)
        if (
            report["focus"]["verdict"] != ("ambiguous" if lost else "failure")
            or report["focus"]["decided_at"] != (None if lost else 6)
            or report["delivery"]["lost"] != lost
            or report["delivery"]["received"] != 14 - lost
            or report != json.loads(run(*args, "--replay", name))
        ):
            raise SystemExit(f"Unexpected masked capture on {name}")
    print("Replayed one-erasure prices and both packed delivery masks", flush=True)

    run("init", "timing", "--example", "alignment")
    args = ["horizon", "timing/project.json", "--json", "--timeout", "300"]
    plan = json.loads(
        run(*args, "--lookback", "finite", "--implement", "1", "--synth", "-o", "window")
    )
    proof("window")
    checked = json.loads(run(*args, "--replay", "window"))
    mapped = plan.pop("mapping")
    if (
        checked.pop("mapping") is not None
        or plan != checked
        or not mapped["lut4"]
        or plan["proof"] != "rattle"
        or [(b["start"], b["cost"], b["minimum_history"]) for b in plan["bands"]]
        != [(0, None, None), (1, 0, 1)]
        or plan["monitor"]["history_bits"] != 2
        or not plan["eda"]["monitor_replay"]
        or not (work / "window/report.html").is_file()
    ):
        raise SystemExit("Unexpected history or delay in the pipeline example")
    print(f"horizon replayed {plan['questions']} native obligations", flush=True)

    subprocess.run(
        [sys.executable, root / "integration/dispatch/check.py", "--out", work / "bus"],
        env=env,
        cwd=work,
        check=True,
        stdout=subprocess.PIPE,
        timeout=900,
    )
    for key in ("monitor", "dut.ww_taps", "ascending", "shifted", "obscured"):
        proof("bus/" + key)
    print("Packed bus captured, decoded and replayed", flush=True)

    wide = root / "integration/axil_write"
    args = ["horizon", wide / "payload.json", "--json", "--timeout", "600"]
    model = json.loads(run(*args, "--lookback", "finite", "--implement", "1", "-o", "wide"))
    proof("wide")
    if (
        model != json.loads(run(*args, "--replay", "wide"))
        or len(model["control"]["independent_inputs"]) != 71
        or model["control"]["concrete_moves"] != str(208 << 71)
        or [(b["start"], b["cost"]) for b in model["bands"]] != [(0, 5), (1, 2)]
        or model["eda"]["dut_preservation"]["dut_output_bits"] != 74
    ):
        raise SystemExit("Unexpected projected AXI-Lite horizon")
    subprocess.run(
        [
            sys.executable,
            wide / "check_wide_axi.py",
            work / "wide",
            "--out",
            work / "writes",
            "--native",
        ],
        env=env,
        cwd=work,
        check=True,
        stdout=subprocess.PIPE,
        timeout=1800,
    )
    for name in ("complete", "complete-controls", "masked", "masked-controls", "masked-partial"):
        proof("writes/" + name)
    observation = work / "writes"
    observed = json.loads((observation / "results.json").read_bytes())
    expected = json.loads((wide / "payload-results.json").read_bytes())["capture"]
    if observed != expected:
        raise SystemExit("Different witnesses, transfer checks or simulation in the wide capture")
    print("Five projected captures and six physical histories replayed", flush=True)

    serv = root / "integration/serv"
    args = ["horizon", serv / "stray.json", "--json", "--timeout", "480"]
    coded = json.loads(
        run(
            *args, "--lookback", "finite", "--implement", "64", "--delay-ram", "--synth", "-o", "coded"
        )
    )
    proof("coded")
    study = json.loads((serv / "coded.json").read_bytes())["compiler"]["trials"]["stray-ram"]
    if (
        json.loads(run(*args, "--replay", "coded")) != {**coded, "mapping": None}
        or coded["monitor"] != study["monitor"]
        or coded["proof"] != "rattle"
        or coded["questions"] != study["questions"]
        or coded["mapping"] != study["mapping"]
        or any(digest((work / "coded" / k).read_bytes()) != v for k, v in study["sha256"].items())
        or b'id="handoff"' not in (work / "coded/report.html").read_bytes()
    ):
        raise SystemExit("Packaged SERV monitor differs from the proof inputs")
    print("SERV controller, two-bit message, hardware and native transcript reproduced", flush=True)

    pipe, mapping = compile_and_replay("track", "pipeline")
    if (
        pipe["cost"] != 0
        or pipe["lookback"]["previous_samples"] != 2
        or pipe["memory"]["states"] != 4
        or not pipe["memory"]["minimal_for_pins"]
        or pipe["eda"]["simulated_rules"] != 16
        or pipe["eda"]["yosys_step_checks"] != 2
        or pipe["eda"]["dut_preservation"]["state_bits"] != 2
        or not mapping["ff"]
    ):
        raise SystemExit("Unexpected packaged pipeline result")

    bus, mapping = compile_and_replay(
        "encode",
        "requests",
        "--send",
        "high",
        "mem_wstrb",
        "--also",
        "mem_valid && !mem_instr && !mem_ready && high && write",
        "--also",
        "mem_valid && !mem_instr && mem_ready && high && partial",
        "--lut4",
    )
    if (
        bus["width"] != 2
        or len(bus["raw"]) != 5
        or bus["messages"] != 4
        or set(bus.get("lut4", ())) != {"sender", "receiver", "raw"}
        or bus["eda"]["simulated_rows"] != 256
        or bus["eda"]["yosys_sat_checks"] != 4
        or not bus["eda"]["raw_checked"]
        or any(not mapping[block]["lut4"] for block in ("sender", "receiver", "raw"))
    ):
        raise SystemExit("Unexpected packaged channel result")

    capture = [
        root / "src/wirewitness/examples/router.json",
        root / "integration/router/router.vcd",
        "--scope",
        "router_tb",
        "--skip",
        "1",
        "--reset-net",
        "router_tb.rst",
        "--timeout",
        "300",
        "--json",
    ]
    if json.loads(run("diagnose", *capture))["status"] != "ambiguous":
        raise SystemExit("Unexpected packaged capture result")
    menu = ["lane[0]@0=1", "lane[1]@0=1", *(f"full[{i}]@1=1" for i in range(4))]
    args = [word for key in menu for word in ("--read", key)]
    reads = json.loads(
        run(
            "resolve",
            *capture,
            *args,
            "--replay",
            root / "docs/evidence/router/bundle",
            "--answers",
            "011",
        )
    )
    if (reads["fixed_cost"], reads["worst_cost"], reads["status"]) != (6, 3, "failure"):
        raise SystemExit("Unexpected packaged policy replay")
    fifo = root / "integration/stream_fifo/project.json"
    replay = json.loads(
        run("track", fifo, "--replay", root / "docs/evidence/recurrence", "--json", "--timeout", "420")
    )
    if (
        replay["cost"] != 1
        or replay["memory"]["states"] != 9
        or replay["recurrence"]["bands"] != [[8, 8, 12]]
        or replay["questions"] != 76
        or replay["eda"]["simulated_rules"] != 36
    ):
        raise SystemExit("Unexpected arithmetic observer replay")
    filt = root / "integration/filters/vector.json"
    args = ["track", filt, "--json", "--timeout", "420"]
    issued = json.loads(run(*args, "--async-clear", "-o", "async"))
    proof("async")
    if (
        issued != json.loads(run(*args, "--replay", "async"))
        or issued.get("async_clear") is not True
        or issued["eda"].get("simulated_reset_pulses") != 16
        or (work / "async/monitor.sv").read_bytes()
        != (root / "docs/evidence/restart/monitor.sv").read_bytes()
    ):
        raise SystemExit("Unexpected asynchronous observer replay")
    print("Checked counter and asynchronous restart with the packaged verifier", flush=True)
    lab = root / "integration/axis_scan"
    flags = [
        "--scope",
        "axis_bench.probe",
        "--skip",
        "1",
        "--reset-net",
        "axis_bench.probe.rst",
        "--anchor",
        "reset",
        "--at",
        "2",
        "--timeout",
        "300",
        "--json",
    ]
    args = ["scan", lab / "project.json", lab / "refill.vcd", *flags]
    sample = json.loads(run(*args, "-o", "scan-result"))
    proof("scan-result")
    again = json.loads(run(*args, "--replay", "scan-result"))
    published = json.loads(run(*args, "--replay", root / "docs/evidence/axis_scan/refill"))
    if (
        sample != again
        or sample != published
        or sample["focus"]["verdict"] != "failure"
        or sample["focus"]["decided_at"] != 6
        or sample["focus"]["single_reads"] != 4
        or not (work / "scan-result/report.html").is_file()
    ):
        raise SystemExit("Unexpected packaged capture scan")
    print(f"scan replayed {sample['questions']} native obligations", flush=True)
    run("studio", "--offline", "tour.html")
    if (work / "tour.html").read_bytes() != (root / "docs/demo.html").read_bytes():
        raise SystemExit("The packaged demo differs from its sources")
    print(
        "Verified archive, checker, mailbox, delay, bus, tracking, channel, capture, policy, scan and studio"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--notices", type=Path)
    p.add_argument("--checker-only", action="store_true")
    args = p.parse_args()
    check(args.archive, args.notices, checker_only=args.checker_only)
