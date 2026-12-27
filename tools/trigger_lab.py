"""Build and exercise the one-pin mailbox experiment from archived bytes."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from deps import ROOT
from mailbox_monitor import MONITOR, TOKENS

sys.path.insert(0, str(ROOT / "src"))
from wirewitness.common import digest
from wirewitness.spec import require
from wirewitness.viewer import STATIC, document, encoded, zip_files

PAGE = ROOT / "docs/trial.html"
SAMPLE = ROOT / "src/wirewitness/examples"
LAB = ROOT / "examples/trigger"
EVIDENCE = ROOT / "docs/evidence"


def experiment():
    study = json.loads((EVIDENCE / "conformance.json").read_bytes())
    proof = json.loads((EVIDENCE / "mailbox-stream.json").read_bytes())
    for record in (study["source_sha256"], proof["inputs"]):
        for key, sha in record.items():
            require(digest((ROOT / key).read_bytes()) == sha, f"Changed input {key}")
    require(
        proof["kernels"] == ["new", "proved"]
        and not proof["axioms"]
        and {"mb-two-readings", "mb-one-insufficient", "mb-five-necessary"}
        <= proof["statements"].keys()
        and study["icarus"]["programs"] == study["programs"] == 13824,
        "Missing proof or simulation coverage",
    )
    cfg = json.loads((SAMPLE / "mailbox.json").read_bytes())
    cfg["history"] = 0
    source = (ROOT / MONITOR).read_bytes()
    early = source[:524] + b"probe[0]" + source[530:]
    require(digest(early) == study["controls"]["link"]["sha256"], "Changed replacement fault")
    return {
        "monitor.sv": source,
        "early.sv": early,
        "mailbox.sv": (SAMPLE / "mailbox.sv").read_bytes(),
        "project.json": (json.dumps(cfg, indent=2) + "\n").encode(),
        "closed.ww": (EVIDENCE / "mailbox/closed.ww").read_bytes(),
        **{
            name: (EVIDENCE / name).read_bytes()
            for name in ("mailbox-stream.json", "conformance.json")
        },
        **{name: (LAB / name).read_bytes() for name in ("README.md", "trial.sv")},
        **{name: (ROOT / name).read_bytes() for name in ("NOTICE", "LICENSE")},
    }


def render(files):
    bundle = zip_files(files)
    record = json.loads(files["conformance.json"])
    return document(
        "trial.html",
        (STATIC / "trial.css").read_text(),
        "\n".join((STATIC / name).read_text() for name in ("trial-model.js", "trial.js")),
        {
            "tokens": TOKENS,
            "reference": files["monitor.sv"].decode("ascii"),
            "early": files["early.sv"].decode("ascii"),
            "record": record,
            "download": {"data": encoded(bundle), "bytes": len(bundle), "sha256": digest(bundle)},
        },
    )


def check(files):
    with tempfile.TemporaryDirectory(prefix="ww trigger ") as tmp:
        folder = Path(tmp)
        for name, data in files.items():
            (folder / name).write_bytes(data)
        for name, status, note in (
            ("monitor.sv", 0, "PASS sticky 01"),
            ("early.sv", 1, "observed 11"),
        ):
            subprocess.run(
                [
                    "iverilog",
                    "-g2012",
                    "-s",
                    "trial",
                    "-o",
                    "trial.vvp",
                    "mailbox.sv",
                    name,
                    "trial.sv",
                ],
                cwd=folder,
                check=True,
                timeout=90,
            )
            result = subprocess.run(
                ["vvp", "trial.vvp"],
                cwd=folder,
                capture_output=True,
                check=False,
                timeout=60,
                text=True,
            )
            require(result.returncode == status and note in result.stdout, f"{name} {result.stdout}")
        for args in (
            ["replay", "closed.ww"],
            ["build", "project.json", "--full-model", "-o", "rebuilt"],
            ["verify", "project.json", "rebuilt", "--full-model"],
        ):
            subprocess.run(
                [sys.executable, ROOT / "ww", *args, "--timeout", "300"],
                cwd=folder,
                check=True,
                timeout=420,
            )
        for name in ("closed.ww", "monitor.sv"):
            require((folder / "rebuilt" / name).read_bytes() == files[name], f"Different {name}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--render", action="store_true", help="regenerate standalone HTML")
    mode.add_argument("--replay", action="store_true", help="also use Icarus and both Rattle programs")
    args = p.parse_args()
    files = experiment()
    page = render(files)
    if args.render:
        PAGE.write_bytes(page)
    require(PAGE.read_bytes() == page, "Changed trial page. Regenerate with --render.")
    if args.replay:
        check(files)
    print(PAGE.name, len(page), "bytes, ZIP SHA-256", digest(zip_files(files)))


if __name__ == "__main__":
    main()
