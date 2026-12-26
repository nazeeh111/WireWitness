"""Prepare pinned transport projects and exercise a one-tap monitor with Icarus."""

import argparse
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import NamedTuple
from urllib.request import urlopen

from reference import evaluate

HERE = Path(__file__).resolve().parent


class Source(NamedTuple):
    upstream: str
    rev: str
    path: str
    digest: str
    ages: tuple[int, ...]
    default: int

    def load(self, folder):
        if folder is None:
            url = f"https://raw.githubusercontent.com/{self.upstream}/{self.rev}/{self.path}"
            with urlopen(url, timeout=60) as response:
                data = response.read(65536)
        else:
            location = folder / self.path
            if not location.exists():
                location = folder / Path(self.path).name
            data = location.read_bytes()
        if sha(data) != self.digest:
            raise ValueError(f"Unexpected SHA-256 for {self.path} at {self.rev}")
        return data


UPSTREAM = {
    "jpeg": Source(
        "ultraembedded/core_jpeg",
        "bb03cce45d0b7459d395486e9e1db3de1b416bd2",
        "src_v/jpeg_idct_x.v",
        "61644de7c6b5718b05b381b1f268889a59e2a075041af86ff2f629f6912058af",
        (1, 2, 3, 4),
        1,
    ),
    "cordic": Source(
        "ZipCPU/cordic",
        "8ede08a1865d87a357a3a2c188206e843dd9bde6",
        "rtl/cordic.v",
        "b6f31f02ccb26f9e1e1456897ed1c352cd4f238a6cd6abaed3dd12e741549d0d",
        (1, 5, 9, 17, 18),
        9,
    ),
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inputs(which, source):
    project = (HERE / f"{which}.json").read_bytes()
    cfg = json.loads(project)
    files = {cfg["sources"][0]: UPSTREAM[which].load(source)}
    if which == "cordic":
        files["cordic_stream.v"] = (HERE / "cordic_stream.v").read_bytes()
    return files, project


def materialize(which, source, folder):
    files, project = inputs(which, source)
    design = UPSTREAM[which]
    single = json.loads(project)
    single["candidates"] = [single["candidates"][design.ages.index(design.default)]]
    files[f"{which}.json"] = project
    files["single.json"] = (json.dumps(single, indent=2) + "\n").encode()
    folder.mkdir(mode=0o700)
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        if path.read_bytes() != data:
            raise OSError(f"Failed to verify {name}")
    return {
        "revision": design.rev,
        "age": design.default,
        "sha256": {k: sha(v) for k, v in files.items()},
    }


def write_capture(path, samples, age):
    """Re-clock one real episode and mask two readings."""
    if [t for t, _, _ in samples] != list(range(-1, age + 12)):
        raise ValueError("Missing capture sample")
    lines = [
        "$timescale 1ns $end",
        "$scope module top $end",
        "$var wire 1 c clk $end",
        "$var wire 1 r reset $end",
        "$var wire 1 p tap $end",
        "$var wire 1 e truth $end",
        "$upscope $end",
        "$enddefinitions $end",
    ]
    lost = [age, age + 3]
    for t, tap, truth in samples:
        stamp = 10 * (t + 1)
        value = "x" if t in lost else str(tap)
        lines.extend(
            [f"#{stamp}", "0c", f"{int(t < 0)}r", f"{value}p", f"{truth}e", f"#{stamp + 5}", "1c"]
        )
    data = ("\n".join(lines) + "\n").encode("ascii")
    with path.open("xb") as out:
        out.write(data)
    return {"sha256": sha(data), "active_samples": len(samples) - 1, "lost_tap_samples": lost}


def checked_run(cmd, wd):
    start = time.monotonic()
    p = subprocess.run(cmd, cwd=wd, capture_output=True, text=True, timeout=900, check=False)
    if p.returncode:
        raise RuntimeError((p.stderr + p.stdout)[-1000:])
    return p.stdout, round(time.monotonic() - start, 3)


def simulate(which, source, age, delay, monitor=None):
    if age not in UPSTREAM[which].ages or not age <= delay <= 512:
        raise ValueError(
            f"Choose a tap age from {UPSTREAM[which].ages} and a deadline from that age to 512"
        )
    files, _ = inputs(which, source)
    instrument = (monitor or HERE / "baseline.sv").read_bytes()
    with tempfile.TemporaryDirectory(prefix="transport-") as tmp:
        wd = Path(tmp)
        build = {
            **files,
            "device.vh": (HERE / (which + ".vh")).read_bytes(),
            "bench.sv": (HERE / "bench.sv").read_bytes(),
            "monitor.sv": instrument,
        }
        for name, data in build.items():
            path = wd / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        flags = [f"-Pwitness.A={age}", f"-Pwitness.D={delay}"]
        if not monitor:
            flags += [f"-DTAP_AGE={age}", f"-DDEADLINE={delay}"]
        _, compile_time = checked_run(
            [
                "iverilog",
                "-g2012",
                "-s",
                "witness",
                *flags,
                "-o",
                "sim",
                *files,
                "monitor.sv",
                "bench.sv",
            ],
            wd,
        )
        out, vvp_time = checked_run(["vvp", "-n", "sim"], wd)
        return {
            "source": UPSTREAM[which].digest,
            "monitor": sha(instrument),
            "age": age,
            "delay": delay,
            "compile_s": compile_time,
            "vvp_s": vvp_time,
            "out": out,
        }


def summarize(which, capture, vcd=None):
    raw = dict(capture)
    lines = raw.pop("out").splitlines()

    def rows(token):
        return [list(map(int, line.split()[1:])) for line in lines if line.startswith(token + " ")]

    last = UPSTREAM[which].ages[-1]
    delay = raw["delay"]
    full = max(delay + 20, last + 10)
    words = 512 if which == "jpeg" else 256
    active = (words + 3) * full + 2 * delay - 1
    expected = [words + 5, active, (words + 3) * (full - delay), words * 4 + 3, active - full, full]
    if raw["source"] != UPSTREAM[which].digest or rows("pass") != [expected]:
        raise ValueError("Missing complete run or wrong source digest")
    raw["samples"] = dict(
        zip(("resets", "active", "valid", "alarm", "miter", "paired"), expected, strict=True)
    )
    raw["pulse"] = rows("pulse")
    if raw["pulse"] != [[i, i] for i in range(1, last + 1)]:
        raise ValueError("Wrong pulse latency")
    checks = {"flush": 4, "noflush": 11} if which == "jpeg" else {"stall": 0, "enabled": 18}
    for key, t in checks.items():
        if rows(key) != [[t]]:
            raise ValueError("Missing control " + key)
    raw["controls"] = checks
    raw["adapter"] = (
        "handwritten" if raw["monitor"] == sha((HERE / "baseline.sv").read_bytes()) else "supplied"
    )
    if which == "jpeg":
        if [i for i, _ in rows("row")] != list(range(32)):
            raise ValueError("Missing valid transitions")
        raw["transition"] = [v for _, v in rows("row")]
        raw["reference"] = evaluate(raw["transition"])
    raw["revision"] = UPSTREAM[which].rev
    if vcd:
        raw["capture"] = write_capture(vcd, rows("sample"), raw["age"])
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("which", choices=UPSTREAM)
    origin = parser.add_mutually_exclusive_group(required=True)
    origin.add_argument("--source-dir", type=Path, help="Upstream checkout or prepared input folder")
    origin.add_argument("--fetch", action="store_true", help="Fetch only the pinned upstream RTL file")
    parser.add_argument("--materialize", type=Path, help="Only write projects into a new directory")
    parser.add_argument(
        "--monitor", type=Path, help="Standalone ww_monitor RTL (default handwritten FIFO)"
    )
    parser.add_argument("--age", type=int, help="Raw tap age (default JPEG 1, CORDIC 9)")
    parser.add_argument("--delay", type=int, help="Report deadline (default 127)")
    parser.add_argument(
        "--vcd", type=Path, help="Save one sampled episode with two masked tap readings"
    )
    a = parser.parse_args()
    if a.materialize and any(v is not None for v in (a.monitor, a.age, a.delay, a.vcd)):
        parser.error("Materialization takes no simulation flags")
    if a.vcd and a.vcd.exists():
        parser.error(f"Capture already exists at {a.vcd}")
    try:
        if a.materialize:
            result = materialize(a.which, a.source_dir, a.materialize)
        else:
            age = a.age if a.age is not None else UPSTREAM[a.which].default
            delay = a.delay if a.delay is not None else 127
            result = summarize(a.which, simulate(a.which, a.source_dir, age, delay, a.monitor), a.vcd)
    except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"Holdout failed: {exc}\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
