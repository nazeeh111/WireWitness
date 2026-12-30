"""From archived hardware through real Icarus captures to a second measurement."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_trial import EDA, PAIR, ROOT, closes

from wirewitness import recovery_viewer, trial_wave
from wirewitness.common import Error, canonical, digest
from wirewitness.engine import Project
from wirewitness.spec import load_project
from wirewitness.trial import Trial
from wirewitness.trial_diagnose import Diagnosis

sys.path.insert(0, str(ROOT / "tools"))
import drive_lab


def run(folder, *cmd, code=0, data=None):
    p = subprocess.run(cmd, cwd=folder, input=data, check=False, timeout=240, capture_output=True)
    if p.returncode != code:
        raise ValueError((cmd, p.returncode, p.stderr[-500:], p.stdout[-500:]))
    return p.stdout


def setup(folder, slug):
    payload = drive_lab.PAGE.read_bytes().split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0]
    (item,) = (x for x in json.loads(payload)["items"] if x["slug"] == slug)
    project = drive_lab.project_files(slug)
    files = drive_lab.decode(item["bundle"], project)
    for k, v in project.items():
        (folder / k).write_bytes(v)
    out = folder / "evidence"
    out.mkdir()
    for k, v in files.items():
        (out / k).write_bytes(v)
    pairs = json.loads(
        run(
            folder,
            "node",
            ROOT / "tools/drive_samples.mjs",
            data=canonical({"r": item["r"], "bench": item["bench"]}),
        )
    )
    return item, pairs, files


def wave(folder, name, code, exit_code=0):
    (folder / (name + ".sv")).write_text(code)
    run(
        folder,
        "iverilog",
        "-g2012",
        "-s",
        "ww_trial",
        "-o",
        "sim.vvp",
        "evidence/instrumented.sv",
        name + ".sv",
    )
    run(folder, "vvp", "sim.vvp", "+waves", code=exit_code)
    src = folder / "trial.vcd"
    dst = folder / (name + ".vcd")
    src.rename(dst)
    return dst.read_bytes()


def burst(folder):
    item, pairs, files = setup(folder, "burst-boolean")
    monitor = item["r"]["readings"][0]["monitor"]
    dropped, restored = pairs[0]
    if not all(code.endswith(monitor) for code in pairs[0]):
        raise ValueError("Unexpected exported experiment")
    golden = files["monitor.sv"].decode()
    return files, {
        "fault": wave(folder, "fault", dropped),
        "gold": wave(folder, "gold", dropped.removesuffix(monitor) + golden),
        "mismatch": wave(folder, "mismatch", restored, 1),
        "complete": wave(folder, "complete", restored.removesuffix(monitor) + golden),
    }


def answers(folder, experiment, source):
    run(
        folder,
        "iverilog",
        "-g2012",
        "-s",
        "ww_readback",
        "-o",
        "read.vvp",
        "evidence/instrumented.sv",
        experiment,
        source,
    )
    return run(folder, "vvp", "read.vvp")


def cli(folder, *args, code=0):
    return run(
        folder,
        sys.executable,
        "-B",
        ROOT / "ww",
        "trial-diagnose",
        "project.json",
        "evidence",
        *args,
        "--json",
        code=code,
    )


@unittest.skipUnless(EDA and shutil.which("node"), "requires EDA and Node")
class TrialDiagnosisTests(unittest.TestCase):
    def test_experiment_matches_browser_and_keeps_drive(self):
        with tempfile.TemporaryDirectory(prefix="ww experiment ") as tmp:
            folder = Path(tmp)
            for slug in ("grant-boolean", "free-boolean", "burst-boolean"):
                work = folder / slug
                work.mkdir()
                item, pairs, files = setup(work, slug)
                project = Project(*load_project(work / "project.json"), port_aliases=True)
                trial = Trial(project, record=json.loads(files["trial.json"]))
                before = trial.files()["trial.sv"]
                sites = [f"{r['signal']}@{r['edge']}" for r in item["r"]["readings"]]
                for i, site in enumerate(sites):
                    experiment = trial.experiment([site])
                    self.assertEqual(experiment["experiment.sv"] + experiment["fault.sv"], pairs[i][0])
                kept = trial.experiment([], only=sites[1:])
                self.assertEqual(kept, trial.experiment(sites[:1]))
                self.assertEqual(trial.experiment([], only=sites), trial.experiment([]))
                for bad in (["sticky@1"], [sites[0], sites[0]]):
                    with self.assertRaises(Error):
                        trial.experiment([], only=bad)
                full = trial.experiment([])
                self.assertEqual(full["experiment.sv"] + full["fault.sv"], pairs[0][1])
                dropped = trial.experiment(sites)
                self.assertIn(" reads=0", dropped["experiment.sv"])
                self.assertEqual(before, files["trial.sv"])
                self.assertEqual(trial.files()["trial.sv"], before)
                self.assertEqual(
                    trial.report()["readings"], json.loads(files["report.json"])["readings"]
                )
                for invalid in ([sites[0], sites[0]], ["sticky@1"], ["sticky@-1"], ["alarm"]):
                    with self.assertRaises(Error):
                        trial.experiment(invalid)

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_cli_experiment_and_recovery(self):
        with tempfile.TemporaryDirectory(prefix="ww capture ") as tmp:
            folder = Path(tmp)
            _, pairs, _ = setup(folder, "grant-boolean")
            cmd = (sys.executable, "-B", ROOT / "ww", "trial", "project.json")
            omit = ("--omit", "sticky@10")
            run(folder, *cmd, "-o", "fresh", "--keep-pins", "--experiment", "capture", *omit)
            bench = folder / "capture/experiment.sv"
            fault = folder / "capture/fault.sv"
            self.assertEqual(bench.read_text() + fault.read_text(), pairs[0][0])
            run(
                folder,
                "iverilog",
                "-g2012",
                "-s",
                "ww_trial",
                "-o",
                "sim.vvp",
                "fresh/instrumented.sv",
                bench,
                fault,
            )
            self.assertIn(b"EXPERIMENT MATCH", run(folder, "vvp", "sim.vvp", "+waves"))
            diagnose = (
                sys.executable,
                "-B",
                ROOT / "ww",
                "trial-diagnose",
                "project.json",
                "fresh",
                "trial.vcd",
                "--json",
            )
            r = json.loads(run(folder, *diagnose, "-o", "follow"))
            self.assertEqual(r["matching_tables"], "1023")
            run(
                folder,
                "iverilog",
                "-g2012",
                "-s",
                "ww_readback",
                "-o",
                "read.vvp",
                "fresh/instrumented.sv",
                fault,
                "follow/readback.sv",
            )
            (folder / "answers.txt").write_bytes(run(folder, "vvp", "read.vvp"))
            get = (*diagnose, "--readback", "answers.txt")
            result = json.loads(run(folder, *get, "-o", "learned"))
            self.assertEqual(result["alarm_words"], [8, 12])
            self.assertEqual(json.loads(run(folder, *get, "--replay", "learned")), result)
            replay = (*cmd, "--replay", "fresh", "--no-eda")
            run(folder, *replay, "--experiment", "again", *omit)
            self.assertEqual(bench.read_bytes(), (folder / "again/experiment.sv").read_bytes())
            (folder / "link").symlink_to("missing", target_is_directory=True)
            (folder / "alias").symlink_to("fresh", target_is_directory=True)
            snapshots = {
                d: {p.name: p.read_bytes() for p in (folder / d).iterdir()}
                for d in ("fresh", "learned", "follow")
            }
            for args in (
                (*replay, *omit),
                (*replay, "--experiment", "capture"),
                (*replay, "--experiment", "link"),
                (*replay, "--experiment", "fresh/nested"),
                (*replay, "--experiment", "learned/after"),
                (*diagnose, "-o", "fresh/next"),
                (*diagnose, "-o", "alias/bin/next"),
                (*diagnose, "-o", "follow/more"),
                (*diagnose, "-o", "fresh/missing/../../unexpected"),
                (sys.executable, "-B", ROOT / "ww", "init", "learned"),
                (sys.executable, "-B", ROOT / "ww", "studio", "--offline", "follow/extra.html"),
                (*cmd, "-o", "same", "--experiment", "same"),
                (*cmd, "-o", "same/sub", "--experiment", "same"),
                (*replay, "--experiment", "same", "--omit", "sticky@1"),
                (*replay, "--experiment", "same", *omit, *omit),
            ):
                run(folder, *args, code=2)
            self.assertFalse((folder / "missing").exists())
            self.assertFalse((folder / "same").exists())
            self.assertFalse((folder / "fresh/nested").exists())
            self.assertFalse((folder / "unexpected").exists())
            for d, original in snapshots.items():
                self.assertEqual(original, {p.name: p.read_bytes() for p in (folder / d).iterdir()})
            self.assertEqual(json.loads(run(folder, *get, "--replay", "learned")), result)
            self.assertEqual(bench.read_text() + fault.read_text(), pairs[0][0])

    def test_recovery_viewer_preserves_enabled_sites_and_pre_edge_stop(self):
        root = ROOT / "examples/trial/branch_test"
        cfg, sources = load_project(root / "project.json")
        project = Project(cfg, sources, port_aliases=True)
        trial = Trial(project, keep_pins=True, limit=0)
        wave = (root / "capture.vcd").read_bytes()
        twice = Diagnosis(trial, [wave, wave])
        view = recovery_viewer.model(twice)
        self.assertTrue(view["history"])
        self.assertEqual(len(view["observations"]), 1)
        self.assertEqual([x["samples"] for x in view["captures"]], [[(31, "alarm", 1)]] * 2)
        self.assertEqual(view["initial"]["count"], "16384")
        self.assertEqual(view["steps"][-1][1], "1110")
        self.assertNotIn("final", view)
        empty = wave.replace(b"#300000\n1+", b"#300000\n0+")
        dropped = recovery_viewer.model(Diagnosis(trial, [empty]))
        self.assertEqual(dropped["captures"][0]["samples"], [])
        self.assertEqual(len(dropped["initial"]["free"]), 15)
        stop = wave.replace(b"#295000\n1$", b"#295000\n0$").split(b"#305000")[0] + b"#304000\n"
        early = recovery_viewer.model(Diagnosis(trial, [stop]))
        self.assertEqual(early["captures"][0]["terminal_mismatch_ps"], 304000)
        self.assertEqual(early["initial"]["off"], {"1110": 1})
        conflict = recovery_viewer.model(Diagnosis(trial, [wave, stop]))
        self.assertEqual(conflict["initial"]["conflict"], {"positive": 1, "negative": [2]})
        self.assertNotIn("follow", conflict)
        answers = (root / "readings.txt").read_bytes()
        final = recovery_viewer.model(Diagnosis(trial, [wave], answers))
        self.assertEqual(final["initial"], view["initial"])
        self.assertEqual(final["final"]["count"], "1")
        self.assertEqual(final["answer"], digest(answers))
        self.assertEqual([row["source"] for row in final["observations"]], [1] + ["readback"] * 14)
        self.assertEqual(len(final["follow"]), 28)
        self.assertEqual(final["final"]["free"], [])
        self.assertEqual(final["final"]["off"]["0000"], 2)

    def test_omitted_and_failing_measurements(self):
        with tempfile.TemporaryDirectory(prefix="ww diagnosis ") as tmp:
            folder = Path(tmp)
            files, waves = burst(folder)
            report = json.loads(files["report.json"])
            project = Project(*load_project(folder / "project.json"), port_aliases=True)
            trial = Trial(project, record=json.loads(files["trial.json"]))
            self.assertEqual(trial.bench.encode(), files["trial.sv"])

            def solve(*names, readback=None):
                d = Diagnosis(trial, [waves[x] for x in names], readback)
                self.assertEqual(d.report()["proof"], "unchecked")
                self.assertTrue(all(closes(q) for q in d.problems))
                return d

            a = solve("fault")
            b = solve("gold")
            # The hidden sticky values differ at edge 4. Only the 11 enabled
            # responses may constrain the unidentified implementation.
            observed = []
            for name in ("fault", "gold"):
                with self.assertRaises(trial_wave.Omitted) as error:
                    trial_wave.replay(report, waves[name])
                observed.append(error.exception.fields["observed"])
            self.assertEqual(observed, ["1", "0"])
            self.assertEqual(a.report()["observations"], b.report()["observations"])
            for d, source, expected in ((a, "fault.sv", [28, 32]), (b, "gold.sv", [32])):
                r = d.report()
                self.assertEqual(r["matching_tables"], "15")
                self.assertEqual(r["free"], [28, 29, 31, 32])
                plan = r["recovery"]
                self.assertEqual(
                    (plan["minimum_direct"], plan["minimum_readings"], plan["clocks"]), (0, 4, 8)
                )
                self.assertEqual(plan["first_split"], {"if_low": "7", "if_high": "8"})
                (folder / "next.sv").write_bytes(d.extra["readback.sv"])
                output = answers(folder, source, "next.sv")
                self.assertEqual(
                    solve(source.removesuffix(".sv"), readback=output).report()["alarm_words"],
                    expected,
                )
                with self.assertRaisesRegex(Error, "readback"):
                    solve("gold" if d is a else "fault", readback=output)
            mismatch = solve("mismatch").report()
            self.assertEqual(mismatch["captures"][0]["terminal_mismatch_ps"], 36000)
            self.assertEqual(mismatch["matching_tables"], str(7 * 2**30))
            self.assertFalse(mismatch["reference_fits"])
            self.assertEqual(solve("fault", "mismatch").report()["matching_tables"], "14")
            self.assertEqual(solve("complete").report()["alarm_words"], [32])
            conflict = solve("complete", "mismatch").report()
            self.assertEqual(conflict["conflict"], {"positive": 13, "negative": [1]})
            self.assertEqual(conflict["matching_tables"], "0")
            self.assertNotIn("recovery", conflict)
            # An expected channel is only a testbench annotation. Renaming
            # it cannot affect inference. A trace stopping before the
            # measured mismatch, or on a matching value, is incomplete.
            marked = waves["fault"].replace(b"ww_expected_", b"ignored_")
            self.assertEqual(
                trial_wave.measurements(report, marked),
                trial_wave.measurements(report, waves["fault"]),
            )
            for data in (
                waves["mismatch"].split(b"#36000")[0],
                waves["gold"].split(b"#40000")[0] + b"#36000\n",
            ):
                with self.assertRaises(Error):
                    trial_wave.measurements(report, data)
            names, _ = trial_wave.capture.header(iter(waves["mismatch"].decode().split()))
            sticky = names["ww_trial.ww_sticky"].key.encode()
            for value in (b"0", b"x", b"z"):
                with self.assertRaises(Error):
                    trial_wave.measurements(report, waves["mismatch"] + value + sticky + b"\n")

    def test_provenance_and_races(self):
        with tempfile.TemporaryDirectory(prefix="ww provenance ") as tmp:
            files, waves = burst(Path(tmp))
            report = json.loads(files["report.json"])
            ref = waves["complete"]
            names, _ = trial_wave.capture.header(iter(ref.decode().split()))

            def key(name):
                return names["ww_trial.ww_" + name].key.encode()

            def measure(data):
                return trial_wave.measurements(report, data)

            def at(data, tick, change):
                import re

                marker = next(
                    m.start() for m in re.finditer(rb"(?m)^#([0-9]+)$", data) if int(m[1]) > tick
                )
                return data[:marker] + f"#{tick}\n".encode() + change + b"\n" + data[marker:]

            # A disabled toggle and an altered annotation supply no answers.
            self.assertEqual(measure(at(ref, 46000, b"x" + key("expected_sticky"))), measure(ref))
            self.assertEqual(
                measure(at(waves["gold"], 36000, b"x" + key("sticky"))), measure(waves["gold"])
            )
            for name in ("sticky", "sample_sticky"):
                old = b"1 " + key(name) + b" ww_" + name.encode() + b" "
                self.assertEqual(ref.count(old), 1)
                alias = ref.replace(
                    old,
                    b"1 "
                    + key(name)
                    + b" original $end\n$var wire 1 "
                    + key("expected_sticky")
                    + b" ww_"
                    + name.encode()
                    + b" ",
                )
                with self.subTest(name=name), self.assertRaisesRegex(Error, "Aliased"):
                    measure(alias)
            # Simulate a missing rise, both before and at the sample.
            changed = at(ref, 45999, b"0" + key("sticky"))
            with self.assertRaisesRegex(Error, "continues after"):
                measure(changed)
            stopped = changed.split(b"#50000")[0] + b"#46000\n"
            self.assertEqual(measure(stopped), ([(4, "sticky", 0), (5, "sticky", 0)], 46000))
            with self.assertRaisesRegex(Error, "Unsettled"):
                measure(at(ref, 46000, b"0" + key("sticky")))
            with self.assertRaisesRegex(Error, "Unsettled"):
                measure(at(ref, 44000, b"b0 " + key("probe_word")))
            miss = waves["mismatch"]
            names, _ = trial_wave.capture.header(iter(miss.decode().split()))
            for value in (b"x", b"0"):
                transition = value + key("sticky") + b"\n#36000\n1" + key("sticky") + b"\n"
                with self.subTest(value=value), self.assertRaisesRegex(Error, "Unsettled"):
                    measure(miss + transition)

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_cli_replay_and_rehashed_recommendation(self):
        with tempfile.TemporaryDirectory(prefix="ww diagnosis ") as tmp:
            folder = Path(tmp)
            burst(folder)
            r = json.loads(cli(folder, "fault.vcd", "-o", "next"))
            self.assertEqual(r["proof"], "rattle")
            self.assertEqual(json.loads(cli(folder, "fault.vcd", "--replay", "next")), r)
            output = answers(folder, "fault.sv", "next/readback.sv")
            (folder / "answers.txt").write_bytes(output)
            args = ("fault.vcd", "--readback", "answers.txt")
            final = json.loads(cli(folder, *args, "-o", "done"))
            self.assertEqual(final["alarm_words"], [28, 32])
            self.assertEqual(json.loads(cli(folder, *args, "--replay", "done")), final)
            self.assertEqual(answers(folder, "done/recovered.sv", "next/readback.sv"), output)
            for kind in ("maximum", "without"):
                witness = answers(folder, f"next/{kind}.sv", "next/readback.sv")
                self.assertEqual(witness.splitlines()[1][-1:], b"1" if kind == "maximum" else b"0")
            run(folder, sys.executable, "-B", ROOT / "ww", "replay", "done/closed.ww")
            conflict = json.loads(cli(folder, "complete.vcd", "mismatch.vcd", "-o", "bad", code=1))
            self.assertEqual(conflict["status"], "inconsistent")
            self.assertEqual(
                json.loads(cli(folder, "complete.vcd", "mismatch.vcd", "--replay", "bad", code=1)),
                conflict,
            )
            for filename in ("report.json", "readback.sv", "report.html"):
                out = folder / "next"
                target = out / filename
                original = target.read_bytes()
                body = (
                    original.replace(b'"minimum_readings":4', b'"minimum_readings":3')
                    if filename == "report.json"
                    else original + b"// changed\n"
                )
                self.assertNotEqual(original, body)
                index = out / "manifest.json"
                before = index.read_bytes()
                doc = json.loads(before)
                doc["files"][filename] = digest(body)
                index.write_bytes(canonical(doc))
                target.write_bytes(body)
                cli(folder, "fault.vcd", "--replay", "next", code=2)
                index.write_bytes(before)
                target.write_bytes(original)

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_arbiter_tradeoff_and_answer_binding(self):
        with tempfile.TemporaryDirectory(prefix="ww arbiter ") as tmp:
            folder = Path(tmp)
            _, pairs, _ = setup(folder, "grant-boolean")
            wave(folder, "grant", pairs[0][0])
            previous = None
            for allowance, used, length in ((7, 8, 12), (8, 8, 12), (9, 9, 11), (10, 9, 11)):
                args = ("grant.vcd", "--raw-budget", str(allowance))
                out = f"plan{allowance}"
                r = json.loads(cli(folder, *args, "-o", out))
                plan = r["recovery"]
                self.assertEqual(r["matching_tables"], "1023")
                self.assertEqual(plan["minimum_direct"], 8)
                self.assertEqual(plan["minimum_readings"], 10)
                self.assertEqual(plan["within_budget"], allowance >= 8)
                self.assertEqual(plan["direct_readings"], used)
                self.assertEqual(plan["clock_bound_at_direct"], max(8, allowance))
                self.assertEqual((plan["clocks"], plan["clock_lower"]), (length, length))
                self.assertTrue(plan["clock_optimal"])
                output = answers(folder, "grant.sv", out + "/readback.sv")
                if previous:
                    # A valid response from a different allowance is not evidence for this run.
                    self.assertNotEqual(output, previous)
                    cli(folder, *args, "--readback", "grant.txt", code=2)
                previous = output
                (folder / "grant.txt").write_bytes(output)
                learned = json.loads(cli(folder, *args, "--readback", "grant.txt"))
                self.assertEqual(learned["alarm_words"], [8, 12])
                self.assertEqual(r, json.loads(cli(folder, *args, "--replay", out)))
            for bad in ("-1", "257"):
                cli(folder, "grant.vcd", "--raw-budget", bad, code=2)

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_branch_and_startup_prices(self):
        for example, selection, cap, old, lower, clocks, states, table in [
            ("branch_test", ["alarm@31"], 7, 42, 21, 28, 15, [0, 1, 2, 3, 4, 5, 14]),
            ("startup_check", ["sticky@35", "sticky@80"], 14, 70, 18, 70, 49, [18, 31]),
        ]:
            with self.subTest(example=example), tempfile.TemporaryDirectory(prefix="ww gaps ") as tmp:
                folder = Path(tmp)
                for source in (ROOT / "examples/trial" / example).iterdir():
                    shutil.copy(source, folder)
                cmd = (sys.executable, "-B", ROOT / "ww", "trial", "project.json")
                enable = [item for name in selection for item in ("--only", name)]
                run(folder, *cmd, "--keep-pins", "-o", "evidence", "--experiment", "single", *enable)
                parts = [
                    (folder / "single" / name).read_text() for name in ("experiment.sv", "fault.sv")
                ]
                wave(folder, "partial", "".join(parts))
                args = ("partial.vcd", "--raw-budget", str(cap))
                r = json.loads(cli(folder, *args, "-o", "next"))
                self.assertEqual((r["matching_tables"], r["proof"]), ("16384", "rattle"))
                plan = r["recovery"]
                self.assertEqual((plan["prior_clocks"], plan["setup_lower"]), (old, lower))
                self.assertEqual((plan["clocks"], plan["clock_lower"]), (clocks, clocks))
                self.assertTrue(plan["clock_optimal"])
                self.assertEqual(plan["entry_states"], states)
                self.assertEqual(len(plan["tests"]), 14)
                self.assertEqual(r, json.loads(cli(folder, *args, "--replay", "next")))
                data = answers(folder, "single/fault.sv", "next/readback.sv")
                (folder / "answer.txt").write_bytes(data)
                args2 = (*args, "--readback", "answer.txt")
                final = json.loads(cli(folder, *args2, "-o", "done"))
                self.assertEqual(final["alarm_words"], table)
                self.assertEqual(answers(folder, "done/recovered.sv", "next/readback.sv"), data)
                self.assertEqual(final, json.loads(cli(folder, *args2, "--replay", "done")))
                body = folder / "next/entry.json"
                ledger = json.loads(body.read_bytes())
                self.assertEqual(len(ledger["certificate"]["ranks"]), states)
                ledger["certificate"]["lower"] += 1
                body.write_bytes(canonical(ledger))
                index = folder / "next/manifest.json"
                manifest = json.loads(index.read_bytes())
                manifest["files"][body.name] = digest(body.read_bytes())
                index.write_bytes(canonical(manifest))
                cli(folder, *args, "--replay", "next", code=2)

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_axi_distance_certificate(self):
        with tempfile.TemporaryDirectory(prefix="ww axis distance ") as tmp:
            folder = Path(tmp)
            setup(folder, "free-boolean")
            run(
                folder,
                sys.executable,
                "-B",
                ROOT / "ww",
                "trial",
                "project.json",
                "--replay",
                "evidence",
                "--experiment",
                "two",
                "--omit",
                "alarm@7",
                "--omit",
                "sticky@19",
            )
            pair = "".join(
                (folder / "two" / name).read_text() for name in ("experiment.sv", "fault.sv")
            )
            wave(folder, "missing", pair)
            r = json.loads(cli(folder, "missing.vcd", "-o", "price"))
            self.assertEqual((r["matching_tables"], r["free"]), ("4", [1, 10]))
            plan = r["recovery"]
            self.assertEqual((plan["clocks"], plan["clock_lower"], plan["setup_lower"]), (5, 5, 3))
            self.assertEqual((plan["minimum_direct"], plan["minimum_readings"]), (1, 2))
            self.assertTrue(plan["clock_optimal"])
            self.assertEqual(plan["distance_rows"], 9)
            self.assertEqual(r, json.loads(cli(folder, "missing.vcd", "--replay", "price")))
            output = answers(folder, "two/fault.sv", "price/readback.sv")
            (folder / "reply.txt").write_bytes(output)
            learned = json.loads(cli(folder, "missing.vcd", "--readback", "reply.txt"))
            self.assertEqual(learned["alarm_words"], [10, 14])
            out = folder / "price"
            cut = json.loads((out / "clock.json").read_bytes())
            self.assertEqual(cut["free_words"], [1, 10])
            self.assertEqual(len(cut["ranks"]), plan["distance_rows"])
            cut["ranks"].pop()
            body = canonical(cut)
            (out / "clock.json").write_bytes(body)
            index = out / "manifest.json"
            manifest = json.loads(index.read_bytes())
            manifest["files"]["clock.json"] = digest(body)
            index.write_bytes(canonical(manifest))
            cli(folder, "missing.vcd", "--replay", "price", code=2)

    @unittest.skipUnless(PAIR, "requires both native programs")
    def test_direct_alarm_on_real_axi(self):
        with tempfile.TemporaryDirectory(prefix="ww diagnosis ") as tmp:
            folder = Path(tmp)
            item, pairs, _ = setup(folder, "free-boolean")
            i = next(j for j, r in enumerate(item["r"]["readings"]) if r["signal"] == "alarm")
            dropped, restored = pairs[i]
            wave(folder, "axi", dropped)
            wave(folder, "axi_fail", restored, 1)
            r = json.loads(cli(folder, "axi.vcd", "-o", "next"))
            self.assertEqual(r["status"], "ambiguous")
            self.assertGreater(r["recovery"]["minimum_direct"], 0)
            output = answers(folder, "axi.sv", "next/readback.sv")
            self.assertIn(b" alarm ", output)
            (folder / "answers.txt").write_bytes(output)
            answer = json.loads(cli(folder, "axi.vcd", "--readback", "answers.txt"))
            self.assertEqual(answer["status"], "identified")
            self.assertFalse(answer["reference_fits"])
            failure = json.loads(cli(folder, "axi_fail.vcd"))
            edge = item["r"]["readings"][i]["edge"]
            self.assertEqual(failure["captures"][0]["terminal_mismatch_ps"], 10000 * (edge - 1) + 4000)
            self.assertFalse(failure["reference_fits"])
