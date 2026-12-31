"""Replay seven-lane alarm recovery and verify the published diagnosis."""

import argparse
import json
import re
import subprocess
import sys
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

from deps import ROOT
from trial_receipts import compare_lab, producers

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import canonical, parse_json
from wirewitness.engine import manifest, write_files
from wirewitness.spec import require

EXAMPLE = ROOT / "examples/trial/branch_test"
PAGE = ROOT / "docs/recover.html"


def run(work, *args):
    return subprocess.check_output(args, cwd=work, timeout=300)


def simulate(work, top, monitor, bench, *flags):
    run(
        work,
        "iverilog",
        "-g2012",
        "-s",
        top,
        "-o",
        "test.vvp",
        "evidence/instrumented.sv",
        monitor,
        bench,
    )
    return run(work, "vvp", "test.vvp", *flags)


def compare(work):
    """Prove reset, legal steps, the off-domain difference and the controller domain."""
    learned = (work / "learned/recovered.sv").read_bytes()
    require(learned.count(b"module ww_monitor ") == 1, "Unexpected recovered module")
    (work / "learned.sv").write_bytes(
        learned.replace(b"module ww_monitor ", b"module learned_monitor ")
    )
    args = ["yosys", "-s", "check.ys"]
    require(run(work, *args).count(b"SUCCESS!") == 4, "Expected four SAT checks")
    # Each mutation must reach its intended failing proof, not just fail to compile.
    for name, old, new, passed in (
        ("device.sv", b"probe[0] ||", b"!probe[0] ||", 1),
        ("branch_test.sv", b"4'd14", b"4'd15", 3),
    ):
        source = (EXAMPLE / name).read_bytes()
        require(source.count(old) == 1, f"Changed mutation site in {name}")
        (work / name).write_bytes(source.replace(old, new))
        result = subprocess.run(args, cwd=work, timeout=60, capture_output=True, check=False)
        require(
            result.returncode == 1
            and result.stdout.count(b"SUCCESS!") == passed
            and b"proof did fail" in result.stderr,
            f"Unexpected SAT result for changed {name}",
        )
        (work / name).write_bytes(source)


def recover(work):
    for name in ("project.json", "branch_test.sv", "device.sv", "compare.sv", "check.ys"):
        (work / name).write_bytes((EXAMPLE / name).read_bytes())
    ww = (sys.executable, "-B", ROOT / "ww")
    run(
        work,
        *ww,
        "trial",
        "project.json",
        "--keep-pins",
        "--drive-limit",
        "0",
        "--experiment",
        "capture",
        "--only",
        "alarm@31",
        "-o",
        "evidence",
    )
    log = simulate(work, "ww_trial", "device.sv", "capture/experiment.sv", "+waves")
    require(b"EXPERIMENT MATCH" in log, "Hand-written device failed the initial reading")
    # Bind both diagnoses to the same capture bytes across runs.
    wave = (work / "trial.vcd").read_bytes()
    capture = EXAMPLE / "capture.vcd"
    require(
        re.sub(rb"^\$date\n[^\n]*\n\$end\n", b"", wave) == capture.read_bytes(),
        "Changed Icarus capture",
    )
    args = (*ww, "trial-diagnose", "project.json", "evidence", capture, "--json")

    def diagnose(folder, *extra):
        report = json.loads(run(work, *args, *extra, "-o", folder))
        replay = json.loads(run(work, *args, *extra, "--replay", folder))
        require(report["proof"] == "rattle" and replay == report, f"Changed {folder} replay")
        return report

    first = diagnose("next")
    plan = first["recovery"]
    require(
        first["matching_tables"] == "16384"
        and first["legal_words"] == list(range(15))
        and plan["minimum_readings"] == 14
        and plan["direct_readings"] == plan["minimum_direct"] == 7
        and plan["clocks"] == plan["clock_lower"] == 28,
        "Changed seven-lane recovery plan",
    )
    readings = EXAMPLE / "readings.txt"

    def check_readings(monitor):
        answers = simulate(work, "ww_readback", monitor, "next/readback.sv")
        require(answers == readings.read_bytes(), f"Changed readings for {monitor}")

    check_readings("device.sv")
    final = diagnose("learned", "--readback", readings)
    require(
        final["status"] == "identified" and final["alarm_words"] == [1, 3, 5, 7, 9, 11, 13, 14],
        "Unexpected recovered alarm",
    )
    check_readings("learned/recovered.sv")
    compare(work)
    print("Replayed both diagnoses, matched both devices, passed four SAT checks and two controls.")


def archived_files(page, *, prices="entry.json"):
    marker = b'id="experiment">'
    require(page.count(marker) == 1, "Expected one recovery payload")
    payload = parse_json(page.split(marker)[1].split(b"</script>", 1)[0].decode("utf-8"))
    names = {
        "manifest.json",
        "proof.json",
        "report.json",
        "readback.sv",
        "recovered.sv",
        "closed.ww",
        prices,
    }
    with ZipFile(BytesIO(b64decode(payload["bundle"], validate=True))) as z:
        require(
            len(z.infolist()) == len(names)
            and set(z.namelist()) == names
            and all(
                x.compress_type == ZIP_STORED
                and x.file_size < (8 if prices == "tighten.json" else 1) << 20
                for x in z.infolist()
            ),
            "Unexpected files in recovery lab",
        )
        archived = {k: z.read(k) for k in names}
    members = archived.copy()
    index = members.pop("manifest.json")
    binding = parse_json(members["report.json"].decode())["binding"]
    require(index == canonical(manifest(binding, members)), "Changed ZIP manifest")
    require(
        {k: b64decode(v, validate=True) for k, v in payload["sv"].items()}
        == {k: v for k, v in members.items() if k.endswith(".sv")},
        "Displayed SystemVerilog differs from the ZIP",
    )
    return archived


def check_page(work, page, *, example=EXAMPLE, prices="entry.json"):
    """Replay the original ZIP and compare against a separately generated diagnosis."""
    archived = archived_files(page, prices=prices)
    fresh = {
        p.name: p.read_bytes()
        for p in (work / "learned").iterdir()
        if p.name not in ("manifest.json", "report.html")
    }
    fresh["manifest.json"] = canonical(manifest(json.loads(fresh["report.json"])["binding"], fresh))
    compare_lab(archived, fresh, producers())
    files = archived.copy()
    binding = json.loads(files.pop("manifest.json"))["binding"]
    # Rebuild the page using the recorded producer identities and check
    # every other byte against regeneration with the installed programs.
    write_files(work / "published", binding, {**files, "report.html": page})
    run(
        work,
        sys.executable,
        "-B",
        ROOT / "ww",
        "trial-diagnose",
        "project.json",
        "evidence",
        example / "capture.vcd",
        "--readback",
        example / "readings.txt",
        "--replay",
        "published",
    )
    print("Replayed the published report and the original ZIP.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--render", action="store_true", help="update docs/recover.html")
    mode.add_argument("--check-hardware", action="store_true", help="skip the published page")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="ww recovery ") as tmp:
        work = Path(tmp)
        recover(work)
        if args.check_hardware:
            return
        report = (work / "learned/report.html").read_bytes() if args.render else PAGE.read_bytes()
        check_page(work, report)
    if args.render:
        require(not PAGE.is_symlink(), "Refusing to overwrite a linked page")
        PAGE.write_bytes(report)
    require(PAGE.read_bytes() == report, "Changed recovery lab. Regenerate with --render.")


if __name__ == "__main__":
    main()
