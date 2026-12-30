"""Keep one reference reading at a time on the three third-party Boolean labs.

Run from the repository root. Reuse the published drives and legal graphs.
No RTL elaboration or waveform parsing is part of this screen.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / d) for d in ("tools", "src", "benchmarks/trial")]
import drive_lab
from recovery import Receipts

from wirewitness import trial_inference as infer
from wirewitness import trial_inference_claims as checks
from wirewitness.spec import require
from wirewitness.trial_diagnose import _route
from wirewitness.trial_model import Campaign


def labs():
    page = drive_lab.PAGE.read_bytes()
    data = json.loads(page.split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0])
    for item in data["items"]:
        slug = item["slug"]
        if slug not in ("free-boolean", "quiet-boolean", "grant-boolean"):
            continue
        project = drive_lab.project_files(slug)
        files = drive_lab.decode(item["bundle"], project)
        report = drive_lab.inspect(slug, files, project)["r"]
        require(report == item["r"], "Experiment differs from the archived evidence")
        graph = report["followup"]

        def arc(s, j, t, drive, report=report):
            word = report["legal_words"][j]
            return (s, int(word, 2), int(word in report["alarm_words"]), t, int(drive, 2))

        c = Campaign(
            len(report["pins_lsb"]), [graph["start"]], [arc(*row) for row in graph["moves"]], "boolean"
        )
        yield slug, c, json.loads(files["report.json"])["steps"]


def table_bits(c):
    """One bit per possible table. Column j has alternating blocks of 2**j zeros and ones."""
    require(0 < len(c.table) <= 16, "Screen expects at most 16 legal words")
    all_tables = (1 << (1 << len(c.table))) - 1
    columns = {}
    for j, w in enumerate(sorted(c.table)):
        block = 1 << j
        columns[w] = (all_tables // ((1 << block) + 1)) << block
    return all_tables, columns


def simulate(c, steps, columns):
    """Run the actual sticky latch for all tables and check every drive transition."""
    legal = {(s, d): (w, t) for s, w, _, t, d in c.moves}
    require(len(legal) == len(c.moves) and steps[0] is None, "Unexpected controller")
    for i, s in enumerate(steps, 1):
        if s is None:
            state = c.start // 2
            sticky = 0
            continue
        w, state = legal[state, s["drive"]]
        require(w == s["word"], "Illegal move")
        alarm = columns[w]
        sticky |= alarm
        if s["raw"]:
            yield i, "alarm", w, alarm
        if s["read"]:
            yield i, "sticky", w, sticky


def verify(c, steps, columns, live, free, cap):
    seen = set()
    direct = 0
    for _, signal, w, values in simulate(c, steps, columns):
        require(w not in seen and not (values ^ columns[w]) & live, "Unisolated target")
        direct += signal == "alarm"
        seen.add(w)
    require(seen == free and direct <= cap, "Invalid recovery")
    return direct


def screen(receipts):
    for slug, c, steps in labs():
        universe, columns = table_bits(c)
        for edge, signal, _, values in simulate(c, steps, columns):
            value = steps[edge - 1][signal]
            live = values if value else universe ^ values
            rows = infer.samples(steps, [[(edge, signal, value)]])
            f = infer.classify(set(c.table), rows)
            count, low = infer.count(rows, f)
            free = {w for w, bits in columns.items() if 0 < bits & live < live}
            require(live.bit_count() == count and free == f.free, "Different surviving tables")
            reach, minimum = infer.recovery(c, f, low)
            floor = sum(q.raw for q in minimum)
            for cap in sorted({floor, len(free)}):
                ordered = infer.with_access(c, f, minimum, cap)
                setup = infer.clock_bound(c, f, minimum, cap).lower
                before = infer.commands(c, ordered)
                verify(c, before, columns, live, free, cap)
                plan, follow, ev = _route(c, f, minimum, ordered, cap, low, {}, None, False)
                direct = verify(c, follow, columns, live, free, cap)
                base = plan if cap == floor else minimum
                receipts.add(checks.isolates(c, f, reach, base))
                for q in checks.tradeoff(c, f, reach, base, plan, cap):
                    receipts.add(q)
                prior = lower = setup
                if ev:
                    name, question, record = ev
                    if question:
                        receipts.add(question)
                    if name == "clock.json":
                        prior = lower = len(before)
                    elif record["certificate"]:
                        lower = record["certificate"]["lower"]
                require(prior <= lower <= len(follow) <= len(before), "Regressed")
                yield {
                    "lab": slug,
                    "site": f"{signal}@{edge}",
                    "value": value,
                    "tables": count,
                    "free": len(free),
                    "minimum_direct": floor,
                    "cap": cap,
                    "direct": direct,
                    "prior_lower": prior,
                    "prior_clocks": len(before),
                    "lower": lower,
                    "clocks": len(follow),
                }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--native", action="store_true", help="check the new plans and prices using both programs"
    )
    receipts = Receipts(parser.parse_args().native)
    out = list(screen(receipts))
    require(len(out) == 36, "Changed cases")
    print(json.dumps({"comparisons": out, "transcripts": receipts.report()}, sort_keys=True, indent=2))
