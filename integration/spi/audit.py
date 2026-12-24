#!/usr/bin/env python3
"""Compare the registered SPI control with a fresh nine-build run."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VARIANTS = ("shift", "min", "counter")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(file):
    return json.loads(file.read_bytes())


def require(p, reason):
    if not p:
        raise ValueError(reason)


def stable(entry):
    # A fresh build may have a different checker hash. Keep every proof
    # word digest, EDA outcome, cell count and transition certificate.
    return {k: v for k, v in entry.items() if k not in ("kernel_sha256", "build", "replay")}


def check(folder):
    protocol = read(HERE / "protocol.json")
    first = read(HERE / "initial-results.json")
    new = read(HERE / "results.json")
    results = new["results"]
    require(
        sha(HERE / "protocol.json") == first["protocol_sha256"] == results["protocol_sha256"],
        "Protocol changed",
    )
    require(
        first["inputs"]
        == results["inputs"]
        == {
            n: sha(HERE / n) for n in ("SPI_Master.v", "LICENSE", "hand.sv", "spi_tb.sv", "probes.sv")
        },
        "Different controller or test fixture",
    )
    cases = protocol["cases"]
    require(set(first["cases"]) == set(results["cases"]) == set(cases), "Missing comparison")
    require(results["full_model_required"] == list(cases), "Joint proofs were not required")
    fresh = read(folder / "results.json") if folder else None
    if fresh is not None:
        require(
            all(fresh[k] == results[k] for k in ("protocol_sha256", "inputs", "full_model_required"))
            and set(fresh["cases"]) == set(cases),
            "Different SPI experiment",
        )
    for name, case in cases.items():
        previous = first["cases"][name]
        expected = case["expected"]
        row = results["cases"][name]
        reference = row["simulation"]
        require(
            reference == previous["simulation"]
            and row["hand"] == previous["hand"]
            and (reference["edges"], reference["replies"]) == (9820, 288),
            f"{name} control",
        )
        if fresh is not None:
            found = fresh["cases"][name]
            require(
                found["simulation"] == reference and found["hand"] == row["hand"],
                f"Changed {name} reference",
            )
        for method in VARIANTS:
            x = row[method]
            where = f"{name} {method}"
            require(
                x["certificate_path"] == "optimum"
                and x["proof"] == "rattle"
                and x["kernel_sha256"] == new["tools"]["checker_sha256"],
                f"No joint proof {where}",
            )
            require(x["metrics"]["history_ff"] == expected["shift_bits"], f"Shift bits {where}")
            if method != "shift":
                require(
                    x["eda"]["state_relation"] == "all_binary_transitions"
                    and x["distinct_alarm_sequences"] == expected["data_states"]
                    and all(x["memory"][key] == expected[key] for key in ("data_states", "data_bits")),
                    f"Wrong data minimum {where}",
                )
                if name == "idle_high":
                    require(x["delayed_miso_rejected"] is True, "Shifted sample was missed")
            if method != "counter":
                y = previous["joint" if name == "last_pair" else "standard"][method]
                if "limit" in y:
                    require(
                        (name, method) == ("idle_high", "min") and y["exit_code"] == 3,
                        "Unexpected limit",
                    )
                    y = previous["exploratory_min"]
                require(
                    all(x["sha256"][f] == y["sha256"][f] for f in ("monitor.sv", "attached.sv"))
                    and x["mapping"] == y["mapping"],
                    f"Changed measured RTL {where}",
                )
            if fresh is not None:
                require(stable(x) == stable(found[method]), f"Changed {where} proof, RTL or results")
                bundle = folder / (name + "-" + method)
                for file, digest in x["sha256"].items():
                    require(sha(bundle / file) == digest, f"Changed {where} {file}")
                require(
                    found[method]["kernel_sha256"] == read(bundle / "proof.json")["kernel_sha256"],
                    f"Wrong replay binary {where}",
                )
        m, c = row["min"], row["counter"]
        matched = "counter" in c["memory"]
        require(matched == (name != "last_pair"), "Recognition control changed")
        require(
            c["proof_questions"][: len(m["proof_questions"])] == m["proof_questions"]
            and len(c["proof_questions"]) == len(m["proof_questions"]) + matched,
            "Extra proof drift",
        )
        if not matched:
            require(stable(m) == stable(c), "Fallback changed")
        print(
            f"{name:10} {reference['alarms']:3} alarms, {expected['data_states']:2} states,"
            f" table {m['mapping']['lut4']} LUT4, {'counter' if matched else 'fallback'} {c['mapping']['lut4']} LUT4"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="fresh --full-model --counters directory")
    check(parser.parse_args().compare)
