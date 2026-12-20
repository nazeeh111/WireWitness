#!/usr/bin/env python3
"""Audit fixed inputs, Linux results and optional fresh replay of the filter comparison."""

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
RECORDED = "2160c64d705552937d317f8df3ffb3d19d03157026c62bacd22f4e675656e9c9"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(ok, why):
    if not ok:
        raise SystemExit(why)


def audit(build=None):
    record = HERE / "results.json"
    require(sha(record) == RECORDED, "Different bytes from both public Linux receipts")
    doc = json.loads(record.read_bytes())
    data = doc["results"]
    protocol = HERE / "protocol.json"
    require(sha(protocol) == data["protocol"], "Changed sampling protocol")
    for file, digest in json.loads(protocol.read_bytes())["source"]["files"].items():
        require(sha(HERE / Path(file).name) == digest, f"Changed OpenTitan source {file}")
    for name, states in (("vector", 16), ("counter", 14)):
        case = data[name]
        require(sha(HERE / f"{name}.json") == case["project_sha256"], f"Changed project {name}")
        require(
            case["control_states"] == states and case["states"] == 8 and len(case["cases"]) == 10,
            f"Wrong control table or scan set in {name}",
        )
        for subject in (case, case["async_clear"]):
            proof = subject["pdr"]
            require(
                subject["proof"] == "rattle" and proof["proved"] and len(proof["faults"]) == 4,
                f"Missing replay or negative controls in {name}",
            )
    require(
        data["simulation"]["sampled_edges"] == 524288
        and data["reset"]["between_edges"] == "0000"
        and data["async_reset"]["between_edges"] == "0001",
        "Missing reset or trajectory control",
    )
    if build:
        actual = json.loads((build / "filter-study/results.json").read_bytes())
        require(data == actual, "Fresh filter results differ from the Linux measurement")
    for key, receipt in doc["proofs"].items():
        require(
            receipt["kernels"] == ["new", "proved"]
            and receipt["axioms"] == receipt["extensions"] == [],
            f"Unexpected AnTT trust assumptions for {key}",
        )
        if key in ("late", "missing"):
            mode, scan = ("vector", "accepted") if key == "late" else ("counter", "extra_io")
            require(
                receipt["inputs"]["timeline.csv"] == data[mode]["cases"][scan]["timeline_sha256"],
                f"Unbound timeline for {key}",
            )
        if build:
            fresh = json.loads((build / f"filter-{key}.json").read_bytes())
            # The enclosing manifest also covers the HTML and the locally
            # built checker's identity. Keep every quoted input and theorem.
            if "inputs" in receipt:
                for item in (receipt, fresh):
                    item["inputs"].pop("manifest.json")
            require(receipt == fresh, f"Fresh theorem receipt differs for {key}")
    print("Filter results and four dual-kernel receipts agree" + (" with replay." if build else "."))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="build directory after make filters filter-proof")
    audit(parser.parse_args().compare)
