"""Require the named type error after each change to the site and reading proofs."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import check_antt

CASES = [
    ("keep", "take _ false tail = tail", "take _ false tail = []"),
    ("step", "step true p q eq = inl refl", "step true p q eq = inr (refl, true≢false)"),
    (
        "site-coverage",
        "mark e x false → f x ≡ true → hit l e ≡ true",
        "mark e x true → f x ≡ true → hit l e ≡ true",
    ),
    ("site-clocks", "(le_trans costs budget)", "(le_trans budget costs)"),
]


COVER = [
    (
        "Residual.antt",
        "residual-bound",
        "r d ≡ true → a d ≡ false",
        "r d ≡ true → a d ≡ true",
    ),
    (
        "Lib.antt",
        "advance",
        "frontier t b × Sub a b",
        "frontier t b × Sub b a",
    ),
    (
        "Lib.antt",
        "end-site",
        "path true = checks.2 path.0 w s path.1",
        "path true = offer s (latched f (w ∷ xs)) (λ c. latched (alarm c) (w ∷ xs)) (follow s (w ∷ xs) path)",
    ),
]


CAPACITY = [
    ("Lib.antt", "history", "credit s + bill w ≤ credit t", "credit t ≤ credit s + bill w"),
    ("Lib.antt", "scaled-clocks", "q * b + cap + credit s < total", "q * b + cap + credit s ≤ total"),
    ("Lib.antt", "three", "(false,1,false), (false,0,false)", "(false,1,false), (false,1,false)"),
]


CYCLES = [
    ("Lib.antt", "minimum", "length selected ≡ 3", "length selected ≡ 2"),
    (
        "Lib.antt",
        "minimum",
        "clocks program [ false, true ] ≡ 6",
        "clocks program [ false, true ] ≡ 5",
    ),
]

VISITS = [
    ("Lib.antt", "joint", "q * r < total (bank f) cs", "q * r ≤ total (bank f) cs"),
    ("Lib.antt", "joint", "q * k < total (bank f) cs", "q * k ≤ total (bank f) cs"),
]

REFILL = [
    ("Lib.antt", "checked", "quote V6 = (6,V,true)", "quote V6 = (6,V,false)"),
    ("Lib.antt", "sufficient", "chosen = [ D5, D6, S6, D7 ]", "chosen = [ V5, D6, S6, D7 ]"),
    ("Lib.antt", "opposing", "rival a7 = shared", "rival a7 = actual"),
    ("Lib.antt", "checked", "loss a6 = 6", "loss a6 = 7"),
    ("Lib.antt", "lower", "Safe xs → 4 ≤ length xs", "Safe xs → 5 ≤ length xs"),
    (
        "Lib.antt",
        "sufficient",
        "insert x = (read (before x 7) (x 7)).2.0",
        "insert x = (read (before x 7) (x 7)).2.1",
    ),
]

LASTPIXEL = [
    ("Lib.antt", "timing", "pin done (row x t7) ≡", "pin done (row x t6) ≡"),
    (
        "Lib.antt",
        "sufficient",
        "chosen = [ (t5,drawing), (t7,done) ]",
        "chosen = [ (t4,drawing), (t7,done) ]",
    ),
    (
        "Lib.antt",
        "recorded",
        "quote t7 = (true,true,false,false,true)",
        "quote t7 = (true,true,false,false,false)",
    ),
    ("Lib.antt", "rivals", "rivals t1 = inr refl", "rivals t1 = inl refl"),
    ("Lib.antt", "lower", "Forces xs → 2 ≤ length xs", "Forces xs → 3 ≤ length xs"),
    (
        "Lib.antt",
        "ambiguous-low",
        "(pin done (row held t7) ≡ false)",
        "(pin done (row held t7) ≡ true)",
    ),
    ("Lib.antt", "alternative", "Forces [ (t5,oe), (t7,done) ]", "Forces [ (t5,busy), (t7,done) ]"),
]

PRIORITY = [
    ("Lib.antt", "opponent", "read none none = true", "read none none = false"),
    ("Lib.antt", "real", "(report (not b)) (report b)", "(report (not b)) (report (not b))"),
    ("Lib.antt", "projection", "erase (ask none h l) = erase l", "erase (ask none h l) = erase h"),
    ("Lib.antt", "payment", "Split d (plain t a)", "Split (d + 1) (plain t a)"),
    ("Lib.antt", "strip", "target none = not (label a)", "target none = label a"),
    ("Lib.antt", "caps", "(w - c) w ↔ TwoCaps w c", "(c - w) w ↔ TwoCaps w c"),
]

DISPATCH = [
    (
        "Lib.antt",
        "feasible",
        "quote t4 = (true,true,false,true)",
        "quote t4 = (true,true,false,false)",
    ),
    ("Lib.antt", "sufficient", "chosen = [ (A,t1), (A,t2) ]", "chosen = [ (A,t1), (B,t2) ]"),
    ("Lib.antt", "account", "alert x.0 t4 && not (req x.0 t4)", "alert x.0 t4 && not (tag x t4)"),
    ("Lib.antt", "lower", "Forces xs → 2 ≤ length xs", "Forces xs → 3 ≤ length xs"),
    (
        "Lib.antt",
        "sensitivity",
        "low t4 = (third.0,(false,true,true,true,false))",
        "low t4 = (third.0,(false,true,true,false,false))",
    ),
    ("Lib.antt", "fixed-lower", "Exact xs → 5 ≤ length xs", "Exact xs → 6 ≤ length xs"),
    ("Lib.antt", "single", "rival (A,t1) = first", "rival (A,t1) = second"),
]

INCIDENT = [
    ("Lib.antt", "policies", "(cost count actual ≡ 4)", "(cost count actual ≡ 3)"),
    ("Lib.antt", "worst", "Exact t → Expensive t 5", "Exact t → Expensive t 6"),
    ("Lib.antt", "incident", "Exact t → 2 ≤ cost t actual", "Exact t → 3 ≤ cost t actual"),
    (
        "Lib.antt",
        "frontier",
        "((2 ≤ cost t actual) × Expensive t 7)",
        "((2 ≤ cost t actual) × Expensive t 8)",
    ),
    ("Lib.antt", "correct", "full w = threshold w (w t4)", "full w = threshold w true"),
]

QUEUE = [
    ("Lib.antt", "alerts", "D.alert w D.t3 ≡ four w", "D.alert w D.t2 ≡ four w"),
    ("Lib.antt", "event", "D.deficit x ≡ I.deficit (view x)", "D.deficit x ≡ I.full (word x.0)"),
    ("Lib.antt", "answer", "cell (I.a t) = (D.A,slot t)", "cell (I.a t) = (D.B,slot t)"),
    ("Lib.antt", "policies", "Worst I.shortcut 7", "Worst I.shortcut 6"),
    ("Lib.antt", "frontier", "Expensive t 7)", "Expensive t 8)"),
    ("Lib.antt", "actual", "view D.actual ≡ I.actual", "view (D.actual.1,D.actual.0) ≡ I.actual"),
]

FETCHCASE = [
    (
        "Lib.antt",
        "source",
        "before x t3 ≡ (true,read x (upper2,t1))",
        "before x t3 ≡ (true,read x (upper2,t2))",
    ),
    (
        "Lib.antt",
        "sufficient",
        "chosen = [ (beat,t1), (upper2,t1), (low6,t3) ]",
        "chosen = [ (beat,t2), (upper2,t1), (low6,t3) ]",
    ),
    (
        "Lib.antt",
        "collision",
        "early = (false,(true,false,false,true)",
        "early = (false,(false,true,false,true)",
    ),
    ("Lib.antt", "lower", "Forces xs → 3 ≤ length xs", "Forces xs → 4 ≤ length xs"),
    ("Lib.antt", "held-lower", "Settles xs → 2 ≤ length xs", "Settles xs → 3 ≤ length xs"),
    ("Lib.antt", "unstable", "(settled early true ≡ true)", "(settled early false ≡ true)"),
]

WRITES = [
    ("Lib.antt", "replace", "(d r) (ok r p) i", "(d r) refl i"),
    ("Lib.antt", "trajectory", "run s [] = [ s ]", "run s [] = []"),
    ("Lib.antt", "rows", "AND (line slot) (input enable)", "line slot"),
    ("Lib.antt", "stored", "eval p u (cell b) ≡", "eval p u (cell (not b)) ≡"),
    ("Lib.antt", "exposed", "unguarded = MUX (input (old true)) datum addr", "unguarded = cell true"),
    ("Lib.antt", "model", "reference (λ b. update b x.0 x.1 x.2 (q b)) xs", "reference q xs"),
]

READBACK = [
    ("Lib.antt", "transfer", "((not blocked.2,x.0.2,x.1.2),u.2)", "((true,x.0.2,x.1.2),u.2)"),
    ("Lib.antt", "source", "(seen x).3 && get_or ys 3 zeroes", "(seen x).3 && get_or ys 4 zeroes"),
    (
        "Lib.antt",
        "recorded",
        "observed = (false,false,true,true)",
        "observed = (false,false,true,false)",
    ),
    (
        "Lib.antt",
        "rivals",
        "rivals last markers = (swap,refl,refl,refl,refl)",
        "rivals last markers = (other,refl,refl,refl,refl)",
    ),
    ("Lib.antt", "lower", "Forces xs → 3 ≤ length xs", "Forces xs → 4 ≤ length xs"),
    ("Lib.antt", "final", "&& get_or ys 4 zeroes x.0.3", "&& get_or ys 3 zeroes x.0.3"),
]

AGGREGATE = [
    ("Lib.antt", "ceiling", "total t xs ≤ k * length xs", "total t xs ≤ k"),
    ("Lib.antt", "partition", "Fits (ask q h l) xs (suc k) →", "Fits (ask q h l) xs (suc (suc k)) →"),
    ("Lib.antt", "constant", "(raise t ys k ok)", "ok"),
    ("Lib.antt", "combine", "(n ≤ length xs + (a + b))", "(n ≤ suc (length xs) + (a + b))"),
    (
        "Lib.antt",
        "impossible",
        "k * length xs < n → (t : Policy Q)",
        "k * length xs ≤ n → (t : Policy Q)",
    ),
    ("Lib.antt", "minimum", "total p xs ≤ total t xs", "suc (total p xs) ≤ total t xs"),
]

REASON = [
    ("Lib.antt", "test", "not lost && not (beq a b)", "not (beq a b)"),
    ("Lib.antt", "reference", "nor [] = true", "nor [] = false"),
    ("Lib.antt", "upper", "label none = true", "label none = false"),
    ("Lib.antt", "necessary", "fits s.0.0 s.0.1 s.0.2", "fits s.0.0 s.0.1 refl"),
    (
        "Lib.antt",
        "minimum",
        "Robust (menu q) → quote p ≤ quote q",
        "Robust (menu q) → quote q ≤ quote p",
    ),
    ("Lib.antt", "one-iff", "loss (group p.0) (group p.1)", "loss (group p.0) (group p.0)"),
]

DIAGNOSE = [
    ("Lib.antt", "raw-or-sticky", "slice (x ∷ xs) true = [ x ]", "slice (x ∷ xs) true = x ∷ xs"),
    ("Lib.antt", "dropped", "without x y = erase (eq y x) (maximum y)", "without x y = maximum y"),
]

STRATEGY = [
    ("Lib.antt", "two", "2 ≤ length (path pair t", "3 ≤ length (path pair t"),
    ("Lib.antt", "two", "1 ≤ total direct (path pair t", "2 ≤ total direct (path pair t"),
    ("Lib.antt", "plans", "take true = (false,0,true)", "take true = (false,0,false)"),
    (
        "Lib.antt",
        "freeze",
        "Exact legal (decoder (path drive t top)) ×",
        "Exact legal (decoder (path drive t (λ _. false))) ×",
    ),
]

CLOCK = [
    (
        "Lib.antt",
        "minimum",
        "length xs + max 1 (length xs - limit)",
        "length xs + max 2 (length xs - limit)",
    ),
    ("Lib.antt", "tradeoff", "total p xs - q * limit", "total p xs - 0"),
    (
        "Lib.antt",
        "joint",
        "(raw ≤ total direct (schedule drive lows highs eq plan xs) →",
        "(raw ≤ suc (total direct (schedule drive lows highs eq plan xs)) →",
    ),
    ("Lib.antt", "low-prefix", "≤ 0 → 3 ≤ clocks pair ds", "≤ 0 → 4 ≤ clocks pair ds"),
    (
        "Lib.antt",
        "high-prefix",
        "    3 ≤ clocks pair ds\nhigh-prefix",
        "    4 ≤ clocks pair ds\nhigh-prefix",
    ),
    ("Lib.antt", "simultaneous", "(clocks pair [ false ] ≡ 3)", "(clocks pair [ false ] ≡ 4)"),
]

CUTOFF = [
    (
        "Lib.antt",
        "four",
        "pub four : Cut arc false equal goal off 0 4 dist",
        "pub four : Cut arc false equal goal off 0 5 dist",
    ),
    (
        "Lib.antt",
        "sharp",
        "total direct (path pair t (maximum pair [] [] equal)) ≤ 0",
        "total direct (path pair t (maximum pair [] [] equal)) ≤ 1",
    ),
    (
        "Lib.antt",
        "late",
        "hit pair [] [] equal false ((false,true),0,false)",
        "hit pair [] [] equal false ((true,true),0,false)",
    ),
    ("Lib.antt", "move-ok", "debit n true = suc n", "debit n true = n"),
    ("Lib.antt", "cheaper-drive", "clocks pair single ≡ 3", "clocks pair single ≡ 4"),
]

ENTRY = [
    ("Lib.antt", "settle", "b - (d + t) ≤ suc (a - d)", "b - d ≤ suc (a - d)"),
    (
        "Lib.antt",
        "stay",
        "room t (quiet clean (forced w)) b ≤ suc (room s clean a)",
        "room t (quiet clean (forced w)) b ≤ room s clean a",
    ),
    ("Lib.antt", "affordable", "p x + r t x ≤ suc (q s)", "p x ≤ suc (q s)"),
    ("Lib.antt", "affordable", "p x + r t x ≤ suc (h x s)", "p x ≤ suc (h x s)"),
    ("Lib.antt", "paid-step", "h x t ≤ r t w", "h x t ≤ suc (r t w)"),
    (
        "Lib.antt",
        "net-step",
        "(grant eq goal a w clean raw) (debit i raw) ≤",
        "(grant eq goal a w clean raw) i ≤",
    ),
    (
        "Lib.antt",
        "joint-cut",
        "Cut arc root eq goal forced limit (total p xs - tax * limit) net",
        "Cut arc root eq goal forced limit (suc (total p xs - tax * limit)) net",
    ),
    ("Lib.antt", "joint-residual", "total p xs - tax * limit ≤ k", "total p xs ≤ k"),
]

ANCHOR = [
    ("Lib.antt", "switch", "g ≡ w → Price s w t false true", "g ≡ w → Price s w t false false"),
    (
        "Lib.antt",
        "stay",
        "level t (quiet clean (forced w)) b ≤",
        "level t (quiet clean (forced w)) true ≤",
    ),
    ("Lib.antt", "affordable", "p w + h after t ≤ suc (q before s)", "p w ≤ suc (q before s)"),
    (
        "Lib.antt",
        "affordable",
        "p w + h after t ≤ suc (h before s) + tax",
        "p w + h after t ≤ suc (h after s) + tax",
    ),
    ("Lib.antt", "joint-cut", "((b : Bool) → q b root ≤ 1)", "((b : Bool) → q b root ≤ 2)"),
    (
        "Lib.antt",
        "joint-cut",
        "Cut arc root eq goal forced limit (total p xs - tax * limit) net",
        "Cut arc root eq goal forced limit (total p xs) net",
    ),
]

FORK = [
    ("Lib.antt", "skipped", "Empty x false false x ≡ false", "Empty x false false x ≡ true"),
    ("Lib.antt", "credited", "Empty x false true x ≡ true", "Empty x false true x ≡ false"),
    ("Lib.antt", "upper", "clocks drive [ tt ] ≡ 5", "clocks drive [ tt ] ≡ 4"),
    ("Lib.antt", "one-phase", "total fee words - tax * 3 ≤ 4", "total fee words - tax * 3 ≤ 3"),
]

BROADCASTER = [
    ("Lib.antt", "checked", "(29,15,22)", "(29,15,24)"),
    ("Lib.antt", "flexible", "(first,0,false)", "(first,0,true)"),
    ("Lib.antt", "minimum", "23 ≤ k", "24 ≤ k"),
    ("Lib.antt", "first-four", "(0,3,1)", "(0,13,1)"),
    ("Lib.antt", "access", "16 ≤ length (path drive t largest)", "17 ≤ length (path drive t largest)"),
    (
        "Lib.antt",
        "access",
        "12 ≤ total direct (path drive t largest)",
        "13 ≤ total direct (path drive t largest)",
    ),
]

INSTRUMENT = [
    ("Lib.antt", "program", "(5,skip), (0,sticky)", "(4,skip), (0,sticky)"),
    ("Lib.antt", "counts", "clocks drive order ≡ 23", "clocks drive order ≡ 22"),
    ("Lib.antt", "counts", "total direct sites ≡ 12", "total direct sites ≡ 11"),
    (
        "Lib.antt",
        "recorded",
        "alarm w = truth (member w [ 7,13 ])",
        "alarm w = truth (member w [ 13 ])",
    ),
    (
        "Bytes.antt",
        "issued",
        "51,39,98,49,49,49,44,32,52,39,98,48,48,49,49",
        "51,39,98,49,49,48,44,32,52,39,98,48,48,49,49",
    ),
    ("Bytes.antt", "recorded", "48,49,49,49,32,49,10", "48,49,49,49,32,48,10"),
]

ENTRYPACK = [
    (
        "Lib.antt",
        "cap",
        "→ peak s ≤ n → (w : W)",
        "→ base s ≤ n → (w : W)",
    ),
    (
        "Lib.antt",
        "grow",
        "peak t ≤ suc (level (key t) s) → (w : W)",
        "peak t ≤ suc (peak s) → (w : W)",
    ),
    (
        "Lib.antt",
        "grow",
        "(s t : S) → base t ≤ suc (base s)",
        "(s t : S) → base t ≤ suc (suc (base s))",
    ),
    (
        "Lib.antt",
        "clear",
        "choose (eq (key t) x) (peak t) (base t) ≡ 0",
        "base t ≡ 0",
    ),
    (
        "Lib.antt",
        "expand",
        "(p w ≤ suc (level w s) + tax)",
        "(p w ≤ suc (level w s) + suc tax)",
    ),
    ("Lib.antt", "remain", "choose (eq (key t) x) (peak t) (base t) ≤ n", "base t ≤ n"),
    ("Lib.antt", "expand-residual", "(p w + r t w ≤ suc (q s))", "(p w ≤ suc (q s))"),
    (
        "Lib.antt",
        "expand-residual",
        "(p w + r t w ≤ suc (level w s) + tax)",
        "(p w ≤ suc (level w s) + tax)",
    ),
]

LANES = [
    ("Model.antt", "minimum", "28 ≤ k\nminimum t", "29 ≤ k\nminimum t"),
    ("Model.antt", "optimal", "(total direct sites ≡ 7)", "(total direct sites ≡ 6)"),
    (
        "Bytes.antt",
        "issued",
        "40,50,44,32,49,39,98,48,44,32,51,39,98,48,48,48,44,32,52,39,98,48,48,48,48,44,32,49,39,98,48,44,32,49,39,98,49,41,59,10 ],",
        "40,50,44,32,49,39,98,48,44,32,51,39,98,48,48,48,44,32,52,39,98,48,48,48,48,44,32,49,39,98,48,44,32,49,39,98,48,41,59,10 ],",
    ),
    ("Bytes.antt", "recorded", "48,48,48,48,32,48,10", "48,48,48,48,32,49,10"),
    ("Lib.antt", "aligned", "cond t.2 (Aligned select ts)", "cond t.2 (Aligned (hold 0) ts)"),
    (
        "Bytes.antt",
        "source",
        "32,61,32,33,99,108,101,97,114,59,10",
        "32,61,32,33,99,108,101,97,114,59,13",
    ),
    (
        "Monitor.antt",
        "reset",
        "update clear old x = cond clear false",
        "update clear old x = cond clear true",
    ),
    ("Monitor.antt", "replay", "cond t.0 8 0", "cond t.0 4 0"),
    ("Monitor.antt", "edge", "cond (alarm clear x) true old", "cond (alarm clear x) true false"),
]

ELEVEN = [
    ("Lib.antt", "seven", "(first,1,false)", "(first,0,false)"),
]

COMPONENTS = [
    ("Copy.antt", "witness", "smaller = [ (0,1), (2,1) ]", "smaller = [ (0,1), (2,0) ]"),
    (
        "Lib.antt",
        "copied-false",
        "q.full q.cone q.original q.root xs desc",
        "q.full q.cone q.original q.original xs desc",
    ),
    (
        "Lib.antt",
        "component-laws",
        "Obligation (λ _ _. true) m.allow",
        "Obligation m.allow m.allow",
    ),
    (
        "Lib.antt",
        "component-laws",
        "Obligation m.allow (λ s u. projected (m.step s u) i)",
        "Obligation m.allow (λ s u. projected s i)",
    ),
]


def check(folder, library, cases):
    (job,) = [job for job in check_antt.JOBS if job[0] == library]
    args = SimpleNamespace(upstream=ROOT / "build/rattle", antt="antt", core="antt-core", runner=None)
    # First require a successful elaboration and both kernel checks of
    # the unchanged theorem in the same fresh project.
    with patch.object(check_antt, "JOBS", [job]):
        result = check_antt.check(args, folder)
    work = folder / library
    for file, claim, old, new in cases:
        source = work / "src" / file
        original = source.read_text()
        if original.count(old) != 1:
            raise ValueError(f"{claim} mutation is no longer unique")
        source.write_text(original.replace(old, new))
        r = subprocess.run(
            [check_antt.resolve("antt"), "check", "--arena-nodes", "4194304", "-j", "1", "src"],
            cwd=work,
            check=False,
            text=True,
            capture_output=True,
            timeout=120,
            env={**os.environ, "ANTT_CACHE_DIR": str(work / "artifacts")},
        )
        source.write_text(original)
        expected = f"in `{claim}`"
        if r.returncode != 1 or not any(
            "TypeMismatch" in line and expected in line for line in (r.stdout + r.stderr).splitlines()
        ):
            raise ValueError(f"Expected a type error in {claim}\n{(r.stdout + r.stderr)[-1500:]}")
        print(f"Rejected changed {claim}", flush=True)
    return result


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ww-sites-") as name:
        check(Path(name), "sites", [("Lib.antt", *case) for case in CASES])
        check(Path(name), "envelope", COVER)
        check(Path(name), "components", COMPONENTS)
        check(Path(name), "capacity", CAPACITY)
        check(Path(name), "cycles", CYCLES)
        check(Path(name), "visits", VISITS)
        check(Path(name), "diagnose", DIAGNOSE)
        check(Path(name), "reason", REASON)
        check(Path(name), "readback", READBACK)
        check(Path(name), "aggregate", AGGREGATE)
        check(Path(name), "writes", WRITES)
        check(Path(name), "fetchcase", FETCHCASE)
        check(Path(name), "refill", REFILL)
        check(Path(name), "lastpixel", LASTPIXEL)
        check(Path(name), "priority", PRIORITY)
        check(Path(name), "dispatch", DISPATCH)
        check(Path(name), "incident", INCIDENT)
        check(Path(name), "queue", QUEUE)
        check(Path(name), "strategy", STRATEGY)
        check(Path(name), "clock", CLOCK)
        check(Path(name), "cutoff", CUTOFF)
        check(Path(name), "entry", ENTRY)
        check(Path(name), "anchor", ANCHOR)
        check(Path(name), "fork", FORK)
        check(Path(name), "broadcaster", BROADCASTER)
        check(Path(name), "instrument", INSTRUMENT)
        check(Path(name), "entrypack", ENTRYPACK)
        check(Path(name), "lanes", LANES)
        check(Path(name), "eleven", ELEVEN)
