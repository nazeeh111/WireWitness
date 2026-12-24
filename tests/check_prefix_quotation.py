"""Recheck three small joint proofs. Five false premises must fail at the right terms."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_quote import audit
from deps import ROOT, check_source
from quote import document, settings
from test_optimum_quotation import (
    CUT,
    CUT_ALARM,
    CUT_BILL,
    CUT_MODEL,
    CUT_SPLIT,
    PREFIX,
    SPLIT,
    TAG,
    batch,
)


def controls():
    primary = TAG + CUT_MODEL + CUT_BILL + CUT_ALARM + SPLIT
    whole = PREFIX + [0, 0, 0, 3, 1, 2, 2, 1, 3, 1, 3, 0, 2] + CUT_SPLIT
    valid = [CUT, primary, whole]
    wrong_split = CUT[: -len(CUT_SPLIT)] + SPLIT
    wrong_alarm = PREFIX + CUT_MODEL + CUT_BILL + [1, 0, 2] + CUT_SPLIT
    wrong_pair = PREFIX + CUT_MODEL + CUT_BILL[:-1] + [1] + CUT_ALARM + CUT_SPLIT
    wrong_price = PREFIX + CUT_MODEL[:2] + [2] + CUT_MODEL[3:] + CUT_BILL + CUT_ALARM + CUT_SPLIT
    # NAND(x, 0) makes the event constant false. The detector still works,
    # but the previously charged bad run can no longer witness the price.
    wrong_graph = PREFIX + CUT_MODEL[:6] + [0] + CUT_MODEL[7:] + CUT_BILL + CUT_ALARM + CUT_SPLIT
    return valid, [CUT, wrong_split, wrong_alarm, wrong_pair, wrong_price, wrong_graph]


def reject(folder):
    run = subprocess.run(
        ["antt", "report", "--no-cache", "--declared", "--arena-nodes", "4194304", "-j", "1", "src"],
        cwd=folder,
        capture_output=True,
        timeout=300,
        check=False,
    )
    if run.returncode != 1:
        raise SystemExit(f"Expected rejected prefix mutations, got {run.returncode}")
    result = json.loads(run.stdout)
    (module,) = [m for m in result["modules"] if m["name"] == "certificate"]
    expected = {"question1", "question2", "collisions3", "payment4", "collisions5"}
    failures = {
        item["name"]
        for item in module["declaration_reports"]
        if item["status"] == "rejected" and [e["kind"] for e in item["errors"]] == ["TypeMismatch"]
    }
    blocked = {
        item["name"]
        for item in module["declaration_reports"]
        if item["status"] == "skipped"
        and [e["kind"] for e in item["errors"]] == ["DependsOnUnadmitted"]
    }
    # The failures in the three last premises also block their conclusions.
    if (
        result["verdict"] != "rejected:user"
        or failures != expected
        or blocked != {"question3", "question4", "question5"}
        or len(module["declaration_reports"]) != len(failures) + len(blocked)
        or module["counts"]["with_holes"]
    ):
        raise SystemExit(f"Unexpected AnTT rejection report for the prefix questions: {failures}")
    print("AnTT rejected five changes to the split, detector, input pair, price and source prefix")


def check(folder, upstream):
    check_source(upstream)
    good, bad = controls()
    (folder / "antt-project.json").write_text(json.dumps(settings(upstream)))
    (folder / "src").mkdir()
    (folder / "cache").mkdir()
    src = folder / "src/Lib.antt"
    src.write_bytes(document(batch(*good), range(len(good))))
    result = audit(folder, folder / "cache", "antt", "antt-core", None)
    if set(result["statements"]) != {"question0", "question1", "question2"}:
        raise SystemExit("Missing AnTT optimum statement")
    print(json.dumps(result, sort_keys=True))
    src.write_bytes(document(batch(*bad), range(len(bad))))
    reject(folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    with tempfile.TemporaryDirectory(prefix="ww-prefix-") as d:
        check(Path(d), parser.parse_args().upstream.resolve())
