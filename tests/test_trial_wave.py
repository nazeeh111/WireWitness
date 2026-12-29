"""Replay real browser exports and Icarus failures. Run from the WireWitness root."""

import base64
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from wirewitness.trial_wave import Error, Mismatch, Omitted, capture, replay

ROOT = Path(__file__).resolve().parents[1]
READER = ROOT / "ww"


def run_bench(folder, code, dut, report, site, expected_code):
    paths = [
        folder / f for f in ("experiment.sv", "instrumented.sv", "run.vvp", "report.json", "trial.vcd")
    ]
    assert not any(p.exists() or p.is_symlink() for p in paths), "Use an empty scratch directory"
    source, inst, _, saved, wave = paths
    try:
        source.write_text(code)
        inst.write_bytes(dut)
        saved.write_bytes(report)
        subprocess.run(
            ["iverilog", "-g2012", "-s", "ww_trial", "-o", "run.vvp", inst.name, source.name],
            cwd=folder,
            check=True,
            timeout=90,
        )
        sim = subprocess.run(
            ["vvp", "run.vvp", "+waves"], cwd=folder, check=False, capture_output=True, timeout=90
        )
        assert sim.returncode == int(expected_code == 1), sim
        message = sim.stdout.decode()
        data = wave.read_bytes()
        r = json.loads(report)
        x = r["readings"][site]
        i, pin = x["edge"], x["signal"]
        expected = r["steps"][i - 1][pin]
        if expected_code == 0:
            assert "EXPERIMENT MATCH" in message
            verdict = replay(r, data)
            assert verdict == f"MATCH edges={r['clocks']} reads={len(r['readings'])}"
        else:
            phase, offset = ("pre", 4000) if pin == "alarm" else ("post", 6000)
            tick = (i - 1) * 10000 + offset
            fragment = f"pin={pin} expected={expected} got={1 - expected}"
            if expected_code == 1:
                assert f"TRIAL MISMATCH edge={i} {fragment}" in message, message
                assert f"Time: {tick} " in message, message
            else:
                assert (
                    f"EXPERIMENT MATCH steps={r['clocks']} reads={len(r['readings']) - 1}" in message
                )
            try:
                replay(r, data)
            except (Omitted, Mismatch) as result:
                assert type(result) is (Omitted if expected_code == 2 else Mismatch)
                verdict = ("OMITTED " if expected_code == 2 else "MISMATCH ") + str(result)
                assert str(result) == f"edge={i} phase={phase} tick={tick} {fragment}", verdict
            else:
                raise AssertionError(f"Expected failure at edge {i} {pin}")
        cli = subprocess.run(
            [sys.executable, "-B", READER, "trial-wave", saved, wave],
            check=False,
            capture_output=True,
            timeout=90,
            text=True,
        )
        assert cli.returncode == expected_code and cli.stdout.strip() == verdict, cli
        structured = subprocess.run(
            [sys.executable, "-B", READER, "trial-wave", saved, wave, "--json"],
            check=False,
            capture_output=True,
            timeout=90,
            text=True,
        )
        result = json.loads(structured.stdout)
        assert structured.returncode == expected_code and result["scope"] == "simulation"
        assert result["status"] == ["match", "mismatch", "omitted"][expected_code]
        if expected_code:
            assert result["tick_ps"] == tick and result["signal"] == pin
            assert result["edge"] == i and result["observed"] == str(1 - expected)
        return data
    finally:
        for path in paths:
            path.unlink(missing_ok=True)


def controls(r, wave):
    names, _ = capture.header(iter(wave.decode().split()))

    def edit(name, tick, value):
        key = names["ww_trial." + name].key
        change = value + key if len(value) == 1 else "b" + value + " " + key
        # Repeated #N groups belong to the same timestamp.
        j = next(m.start() for m in re.finditer(rb"(?m)^#(\d+)$", wave) if int(m[1]) > tick)
        return wave[:j] + f"#{tick}\n{change}\n".encode() + wave[j:]

    def invalid(data, fragment, report=r):
        try:
            replay(report, data)
        except Error as e:
            assert type(e) is Error and fragment in str(e), (e, fragment)
        else:
            raise AssertionError("Expected " + fragment)

    invalid(wave.replace(b"1ps", b"1ns"), "timescale")
    invalid(wave.replace(b"#45000", b"#44999"), "clock")
    invalid(wave + b"#75000\n", "Extra data")
    invalid(wave.split(b"#65000")[0], "Truncated")
    invalid(wave.split(b"#70000")[0], "Truncated")
    invalid(wave + b"$dumpoff\n$end\n", "gaps")
    invalid(edit("clk", 40001, "x"), "clock")
    invalid(edit("clk", 45000, "0"), "clock")
    invalid(edit("rst", 51000, "1"), "Unstable command")
    invalid(edit("s_axis_tvalid", 41000, "z"), "Unstable command")
    invalid(edit("ww_expected_alarm", 60001, "1"), "Unstable command")
    invalid(edit("ww_sample_alarm", 61000, "0"), "Unstable command")
    invalid(edit("ww_sample_sticky", 55000, "0"), "Unstable command")
    invalid(edit("ww_probe_word", 24000, "x100"), "ww_probe_word")
    invalid(edit("ww_probe_word", 64500, "1001"), "Unstable pre-edge bus")
    invalid(edit("ww_alarm", 64999, "1"), "Unstable pre-edge bus")
    invalid(edit("ww_alarm", 64000, "x"), "Unknown response")
    invalid(edit("ww_sticky", 56000, "z"), "Unknown response")
    invalid(edit("ww_sticky", 6000, "1"), "ww_sticky")
    alarm_key = names["ww_trial.ww_alarm"].key.encode()
    sticky_key = names["ww_trial.ww_sticky"].key.encode()
    invalid(
        wave.replace(b"1 " + alarm_key + b" ww_alarm", b"1 " + sticky_key + b" ww_alarm"), "Aliased"
    )
    # A later update to the expected bit at the same timestamp cannot
    # resolve a race with the sampling task. Check both sample phases.
    for pin, tick, final in [("ww_alarm", 64000, "0"), ("ww_sticky", 56000, "1")]:
        key = names["ww_trial." + pin].key
        for other in ("x", str(1 - int(final))):
            timestamp = f"#{tick}\n".encode()
            sample = edit(pin, tick, other)
            token = timestamp + (other + key + "\n").encode()
            toggled = sample.replace(token, token + timestamp + (final + key + "\n").encode(), 1)
            invalid(toggled, "Unsettled " + pin)
        # No transition occurred if the dump reasserted the current level.
        assert replay(r, edit(pin, tick, final)).startswith("MATCH")
    invalid(wave, "Bad readings", {**r, "readings": []})
    invalid(wave, "Inconsistent raw_edges", {**r, "raw_edges": []})
    invalid(wave, "pin=rst", {**r, "reset": {"signal": "rst", "active": 0}})
    invalid(wave, "s_axis_tvalid", {**r, "inputs_lsb": list(reversed(r["inputs_lsb"]))})
    reset_x = edit("ww_probe_word", 4000, "xxxx").replace(
        b"#5000\n", b"#5000\nb0 " + names["ww_trial.ww_probe_word"].key.encode() + b"\n"
    )
    assert replay(r, reset_x).startswith("MATCH")
    # A sticky change strictly after the selected sample does not alter that sample.
    assert replay(r, edit("ww_sticky", 56001, "0")).startswith("MATCH")
    # A later bad response must never overwrite an earlier discrepancy.
    bad = edit("ww_sticky", 55999, "0").replace(b"#65000", b"#64000\n1" + alarm_key + b"\n#65000")
    try:
        replay(r, bad)
    except Mismatch as e:
        assert str(e) == "edge=6 phase=post tick=56000 pin=sticky expected=1 got=0"
    else:
        raise AssertionError("Post-rise value must be sampled at +1 ns")


@unittest.skipUnless(
    all(shutil.which(p) for p in ("node", "iverilog", "vvp")), "requires Node and Icarus"
)
class TrialWave(unittest.TestCase):
    def test_reference_and_all_changes_in_the_first_lab(self):
        if not __debug__:
            self.fail("The waveform controls require Python assertions")
        page = (ROOT / "docs/drive.html").read_bytes()
        item = json.loads(page.split(b'id="experiment">', 1)[1].split(b"</script>", 1)[0])["items"][0]
        self.assertEqual(item["slug"], "quiet-cube")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(item["bundle"]))) as archive:
            report = archive.read("evidence/report.json")
            dut = archive.read("evidence/instrumented.sv")
            reference = archive.read("evidence/monitor.sv").decode()
        samples = subprocess.check_output(
            ["node", ROOT / "tools/drive_samples.mjs"],
            input=json.dumps({"r": item["r"], "bench": item["bench"]}).encode(),
            timeout=90,
        )
        pairs = json.loads(samples)
        first = pairs[0][1]
        fault = item["r"]["readings"][0]["monitor"]
        self.assertTrue(first.endswith(fault))
        golden = first.removesuffix(fault) + reference
        with TemporaryDirectory(prefix="ww waves ") as tmp:
            folder = Path(tmp)
            data = run_bench(folder, golden, dut, report, 0, 0)
            controls(json.loads(report), data)
            self.assertEqual(len(pairs), 3)
            for j, (omitted, full) in enumerate(pairs):
                for code, status in ((omitted, 2), (full, 1)):
                    with self.subTest(index=j, verdict=status):
                        run_bench(folder, code, dut, report, j, status)


if __name__ == "__main__":
    unittest.main()
