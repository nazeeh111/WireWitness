"""Use an unmodified v0.13.0 import. No diagnosis, follow-up or pricing."""

import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from wirewitness.engine import Project
from wirewitness.spec import load_project, require
from wirewitness.trial import Trial

HERE = Path(__file__).resolve().parent
ROOT = Path.cwd()


def stage(folder):
    pin = json.loads((HERE / "frozen.json").read_bytes())
    blobs = {}
    for name, expected in pin["sources"].items():
        source = (
            ROOT / "integration/spi" / name
            if name in ("protocol.json", "LICENSE", "SPI_Master.v")
            else HERE / name
        )
        data = source.read_bytes()
        require(hashlib.sha256(data).hexdigest() == expected, f"Changed frozen file {name}")
        blobs[name] = data
    folder.mkdir(exist_ok=False, parents=True)
    for name in ("SPI_Master.v", "LICENSE", "spi_admission.sv", "project.json"):
        (folder / name).write_bytes(blobs[name])


def oracle(c, folder, swap=False):
    root = c.start // 2
    paths = {root: []}
    todo = [root]
    for s in todo:
        for src, _, _, target, drive in c.moves:
            if src == s and target not in paths:
                paths[target] = [*paths[s], drive]
                todo.append(target)
    stimuli = []
    cases = [(s, d) for s in todo for d in range(4)]
    for s, d in cases:
        stimuli.extend([0, *(4 + x for x in paths[s]), 12 + d])
    (folder / "stimulus.txt").write_text("".join(f"{i:04b}\n" for i in stimuli))
    wrapper = (folder / "spi_admission.sv").read_text()
    if swap:
        wrapper = wrapper.replace(".i_TX_DV(request && ready)", ".i_TX_DV(miso && ready)")
    (folder / "under_test.sv").write_text(wrapper)
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "transitions",
            "-o",
            "run.vvp",
            "SPI_Master.v",
            "under_test.sv",
            HERE / "transitions.sv",
        ],
        cwd=folder,
        check=True,
        timeout=120,
    )
    rows = subprocess.check_output(["vvp", "run.vvp"], cwd=folder, timeout=120).splitlines()
    states, samples = {}, {}
    for (s, d), row in zip(cases, rows, strict=True):
        tag, word, dest = map(int, row.split())
        if states.setdefault(tag, s) != s:
            return False
        samples[s, d] = (word, dest)
    if len(states) != len(paths) or len(samples) != len(c.moves):
        return False
    return all(
        (samples[s, d][0], states.get(samples[s, d][1]), int(w == 10)) == (w, t, y)
        for s, w, y, t, d in c.moves
    )


def assess(t, folder):
    c = t.c
    r = t.report()
    require(len(set(c.table.values())) == 2 and 8 <= len(c.table) <= 16, "Ineligible words")
    require(
        r["pins_lsb"] == ["done", "miso", "ready", "request"]
        and r["inputs_lsb"] == ["miso", "request"],
        "Unexpected bit order",
    )
    require(5 <= r["states"] <= 60 and len(c.moves) < 450, "Ineligible control graph")
    require(oracle(c, folder), "SPI transition mismatch")
    require(not oracle(c, folder, True), "Unexpected match after replacing TX valid with MISO")
    return {
        "states": r["states"],
        "moves": len(c.moves),
        "legal": len(c.table),
        "initial_sites": len(r["readings"]),
        "control_samples": r["states"] * 4,
        "mutant_rejected": True,
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="ww spi trial ") as tmp:
        folder = Path(tmp) / "src"
        stage(folder)
        t = Trial(
            Project(*load_project(folder / "project.json"), port_aliases=True, seconds=240),
            keep_pins=True,
            limit=0,
            timeout=480,
        )
        print(json.dumps(assess(t, folder), sort_keys=True, indent=2))
