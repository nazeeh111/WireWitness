#!/usr/bin/env python3
"""Require direct AnTT rejections after changes to memory and pricing equations."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_access_quote import LIBRARIES, stage_libraries
from deps import ROOT, check_source
from scan_terms import expect

CASES = {
    "keep-old-cursor": ("cursor = l.advance r.cursor;", "cursor = r.cursor;", "cursor"),
    "premature-warm": (
        "filled = false; prior = candidate x;",
        "filled = true; prior = candidate x;",
        "before",
    ),
    "lost-fill-on-wrap": (
        "filled = r.filled || l.stop r.cursor;",
        "filled = l.stop r.cursor;",
        "before",
    ),
    "wrong-candidate-sample": (
        "ram = store l r (resolve r.prior x);",
        "ram = store l r (resolve (candidate x) x);",
        "in-flight",
    ),
    "read-after-increment": (
        "readout = r.ram (l.head r.cursor); sticky = (output r false).1 || r.sticky",
        "readout = r.ram (l.head (l.advance r.cursor)); sticky = (output r false).1 || r.sticky",
        "registered",
    ),
    "missing-reset-mask": (
        "output r true = (false, false)",
        "output r true = (r.filled, r.readout)",
        "interrupted",
    ),
    "sticky-does-not-hold": (
        "sticky = (output r false).1 || r.sticky",
        "sticky = (output r false).1",
        "sticky-exact",
    ),
    "off-by-one-wrap": (
        "advance = λ q. (suc q.0 % n, mod-lt (suc q.0) nonempty);",
        "advance = λ q. (suc (suc q.0) % n, mod-lt (suc (suc q.0)) nonempty);",
        "pointer",
    ),
    "aliased-address": (
        "head = λ q. ((q.0 + (n - k)) % n, mod-lt (q.0 + (n - k)) nonempty);",
        "head = λ q. q;",
        "address",
    ),
    "wrong-stop": (
        "stop = λ q. ite (ℕ_discrete q.0 f) true false;",
        "stop = λ q. ite (ℕ_discrete q.0 (suc f)) true false;",
        "circular",
    ),
    "dropped-clear-clock": (
        "execute (clear w ∷ xs) = tick l candidate resolve (execute xs) true w",
        "execute (clear w ∷ xs) = execute xs",
        "restart",
    ),
    "wrong-delay": (
        "event hit (drop (suc k) xs))\n\n    abbrev pub fired",
        "event hit (drop k xs))\n\n    abbrev pub fired",
        "pre-edge",
    ),
    "wrong-capacity": (
        "↔ (prior + suc (suc (suc d)) ≤ n)",
        "↔ (prior + suc (suc d) ≤ n)",
        "depth-iff",
    ),
    "swapped-order": (
        "pair (x ∷ y ∷ xs) = resolve (candidate y) x",
        "pair (x ∷ y ∷ xs) = resolve (candidate x) y",
        "adjacent",
    ),
    "wrong-clique-source": (
        "first-word row = see row.2",
        "first-word row = see row.3",
        "pending-bits",
    ),
    "overstated-width": (
        "Resolves p hit see f g) ↔ (k ≤ capacity w)",
        "Resolves p hit see f g) ↔ (suc k ≤ capacity w)",
        "pending-width",
    ),
}

SERV_CASES = {
    "bad-row": (
        "run false true true, run false false true",
        "run false true false, run false false true",
        "triangle",
    ),
    "wrong-phase": ("answer (inr (inr (inl a))) q = not q", "answer (inr (inr (inl a))) q = q", "law"),
    "wrong-hit": ("stray x = advance x && not x.4", "stray x = advance x && x.4", "resolves"),
    "undersized-encoding": ("enough : Works two", "enough : Works one", "enough"),
    "aliased-active-code": ("pack (inl i) = c", "pack (inl i) = a", "encoder"),
    "swapped-reply": (
        "cond m.0 (not (phase w)) (phase w)",
        "cond m.0 (phase w) (not (phase w))",
        "decoder",
    ),
    "one-early": ("lag = depth - two", "lag = depth - one", "ports"),
}


STICKY_CASES = {
    "premature-alarm": (
        "(gate (dec_le warm (length xs)) (event (drop d (x ∷ xs)))).1 || fired xs",
        "event (drop d (x ∷ xs)) || fired xs",
        "matches",
    ),
    "prefix-varies": ("map see a.1 ≡ ws", "map see a.1 ≡ map see a.1", "reply"),
    "free-sticky": (
        "fired event d warm a.1 ≡ flag",
        "fired event d warm a.1 ≡ fired event d warm a.1",
        "reply",
    ),
    "last-alarm-only": (
        "(m.answer n q.0 q.1 x)).1 || q.1",
        "(m.answer n q.0 q.1 x)).1 || false",
        "latch",
    ),
    "public-time": (
        "m.answer (length ys + cut) state.0 state.1 y",
        "m.answer cut state.0 state.1 y",
        "factors",
    ),
}


ALLOCATION_CASES = {
    "ignore-last-word": (
        "(see a.2 ≡ see b.2) × (target",
        "(see a.2 ≡ see a.2) × (target",
        "impossible",
    ),
    "reversed-mask": ("complement n row i = not (row i)", "complement n row i = row i", "mask"),
    "aliased-codes": (
        "pub inject : Injective save",
        "pub inject : (x : Memory) → save x ≡ save x",
        "master",
    ),
    "capacity-tie": (
        "credit (states k) c a = ite (dec_le k c) zero a",
        "credit (states k) c a = ite (dec_le (suc k) c) zero a",
        "expired",
    ),
    "unfunded-actions": (
        "total r (λ j. fee (row j i) (charge j)) ≤ scale * cost i",
        "total r (λ j. zero) ≤ scale * cost i",
        "scaled-dual",
    ),
    "round-equality": (
        "scale * bound < earned r need charge c →\n            (buy : Plan n)",
        "scale * bound ≤ earned r need charge c →\n            (buy : Plan n)",
        "rounded",
    ),
    "zero-tariff": (
        "pub joint : (rate : ℕ) → one ≤ rate",
        "pub joint : (rate : ℕ) → zero ≤ rate",
        "joint",
    ),
}


PLAN_CASES = {
    "changed-upper": (
        "initial = idx; output = λ q x. x; update",
        "initial = idx; output = λ q x. false; update",
        "tap-correct",
    ),
    "spare-overclaim": (
        "direct two (suc-le-suc (suc-le-suc (suc-le-suc zero-le)))",
        "direct one (suc-le-suc (suc-le-suc (suc-le-suc zero-le)))",
        "spare-code",
    ),
    "overlap": (
        "tri-paid : Funded three three triangle unit two unit",
        "tri-paid : Funded three three triangle unit one unit",
        "tri-paid",
    ),
    "wrong-plateau": (
        "price three unit q ≤ two → twenty-four ≤ c",
        "price three unit q ≤ three → twenty-four ≤ c",
        "required-at-two",
    ),
}


SCHEDULE_CASES = {
    "wrap-to-zero": (
        "step i (no last) = (l, suc-le-suc (le-add_right l p))",
        "step i (no last) = (zero, suc-le-suc zero-le)",
        "periodic",
    ),
    "cold-reentry": ("(steady : warm ≤ l) where", "(steady : zero ≤ l) where", "ready"),
    "raw-latch": ("(output r w).1 || r.2", "(read r w).1 || r.2", "one-step"),
    "stale-clear": ("edge r clear = initial l p k", "edge r clear = r", "rearm"),
    "wrong-successor": (
        "R (advance l p k table warm r (see x)) (plant.next x)",
        "R (advance l p k table warm r (see x)) (plant.source x)",
        "linked",
    ),
    "first-alarm-missing": ("((warm ≤ r.0.0) → (read", "((suc warm ≤ r.0.0) → (read", "accurate"),
    "unseen-old-sticky": (
        "answer = λ t q old w. (table (phase l p t) q old w).1",
        "answer = λ t q old w. (table (phase l p t) q false w).1",
        "one-step",
    ),
    "fresh-not-delayed": ("lag d (queue d xs) (hit x) ≡ event", "hit x ≡ event", "due"),
}


SUITES = {
    "ring": CASES,
    "serv": SERV_CASES,
    "sticky": STICKY_CASES,
    "allocation": ALLOCATION_CASES,
    "plans": PLAN_CASES,
    "scheduled": SCHEDULE_CASES,
}


def elaborate(folder):
    run = subprocess.run(
        [
            "antt",
            "report",
            "--declared",
            "--no-cache",
            "--arena-nodes",
            "4194304",
            "--memory-limit",
            "492MiB",
            "-j",
            "1",
            "src",
        ],
        cwd=folder,
        check=False,
        timeout=420,
        capture_output=True,
        env={**os.environ, "ANTT_CACHE_DIR": str(folder.parent / "cache")},
    )
    report = json.loads(run.stdout)
    (item,) = [m for m in report["modules"] if m["name"] == "certificate"]
    expect(not item["counts"]["with_holes"] and not item["stopped"], "Incomplete AnTT check")
    return run.returncode, report, item


def run(out, upstream, name, cases):
    lib = ROOT / "theory" / name / "Lib.antt"
    good = lib.read_text()
    # The SERV proof imports the unmodified, independently checked ring.
    libs = dict(LIBRARIES)
    if name == "serv":
        libs["ring/src/Lib.antt"] = "theory/ring/Lib.antt"
    if name in ("allocation", "plans", "scheduled"):
        libs["sticky/src/Lib.antt"] = "theory/sticky/Lib.antt"
    if name in ("plans", "scheduled"):
        libs["allocation/src/Lib.antt"] = "theory/allocation/Lib.antt"
    project, contents = stage_libraries(out, upstream, good, libs)
    (out / "cache").mkdir()
    source = project / "src/Lib.antt"
    code, report, item = elaborate(project)
    expect(
        code == 0
        and report["verdict"] == "accepted"
        and report["trust"]["clean"]
        and item["kernel_checked"]
        and not item["counts"]["axioms"],
        f"Unmodified {name} theory was rejected",
    )
    try:
        for case, (old, change, goal) in cases.items():
            expect(good.count(old) == 1, f"Missing mutation site for {case}")
            source.write_text(good.replace(old, change))
            code, report, item = elaborate(project)
            direct = {
                d["name"]: {e["kind"] for e in d["errors"]}
                for d in item["declaration_reports"]
                if d["status"] == "rejected"
            }
            # Skipped dependents never count as direct rejections.
            kind = (
                "BoundaryMismatch"
                if goal in ("one-step", "sticky-exact", "latch", "matches", "factors", "mask")
                else "TypeMismatch"
            )
            # The raw probe theorem compares the delayed answer to an
            # independently indexed pair. Require its failure as well.
            if case == "wrong-delay":
                expect(
                    direct.pop("agreement", None) == {"BoundaryMismatch"},
                    "The incorrect delay escaped the raw-pair comparison",
                )
            if case == "aliased-codes":
                for f in ("binary", "installed"):
                    expect(
                        direct.pop(f, None) == {"ExpectedFunctionType"},
                        f"Lost code injection check in {f}",
                    )
            expect(
                code == 1
                and report["verdict"] == "rejected:user"
                and direct.get(goal) == {kind}
                and all(err == {kind} for err in direct.values()),
                f"Expected a direct rejection at {goal}, got {direct}",
            )
            print(name, case, goal, flush=True)
    finally:
        source.write_text(good)
    expect(all(p.read_bytes() == body for p, body in contents.items()), "Changed AnTT stage")
    expect(lib.read_text() == good, f"Changed {name} source")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True, help="fresh proof staging directory")
    cli.add_argument("--upstream", type=Path, default=ROOT / "build/rattle")
    cli.add_argument(
        "--only", action="append", choices=sorted(k for cases in SUITES.values() for k in cases)
    )
    args = cli.parse_args()
    upstream = args.upstream.resolve()
    check_source(upstream)
    out = args.out.resolve()
    out.mkdir(parents=True)
    for name, cases in SUITES.items():
        selected = {k: v for k, v in cases.items() if not args.only or k in args.only}
        if selected:
            run(out / name, upstream, name, selected)


if __name__ == "__main__":
    main()
