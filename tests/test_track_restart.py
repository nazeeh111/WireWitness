"""Check the byte-to-table boundary of the optional monitor quotation."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from check_track import source

BUNDLE = ROOT / "docs/evidence/pipeline/bundle"
TRACK = (BUNDLE / "track.json").read_bytes()
MONITOR = (BUNDLE / "monitor.sv").read_bytes()


class RestartTests(unittest.TestCase):
    def test_old_terms_unchanged_and_new_checks_explicit(self):
        old, names = source(TRACK)
        emitted, checked = source(TRACK, MONITOR)
        self.assertNotIn("continuous-monitor", old)
        self.assertEqual(
            set(checked) - set(names),
            {
                "case-agreement",
                "monitor-step",
                "monitor-restarts",
                "sampled-rearm",
                "sticky-latest",
                "continuous-monitor",
            },
        )
        self.assertIn("StepCheck machine exported false", emitted)
        self.assertNotIn("pulse-rearm", checked)

    def test_ambiguous_objects_and_noninteger_table_words(self):
        for start, bad in (
            (b'{"format"', b'{"menu":null,"format"'),
            (b'{"format"', b'{"plant":null,"format"'),
            (b'{"format"', b'{"async_clear":false,"async_clear":true,"format"'),
            (b'"state":2', b'"state":NaN'),
            (b'"state":2', b'"state":1e8888'),
            (b'"table":[[[0,', b'"table":[[[0.0,'),
            (b'"table":[[[0,', b'"table":[[[false,'),
        ):
            data = TRACK.replace(start, bad, 1)
            self.assertNotEqual(data, TRACK)
            for monitor in (None, MONITOR):
                with self.subTest(bad=bad, cases=monitor is not None), self.assertRaises(ValueError):
                    source(data, monitor)

    def test_unsupported_template_and_malformed_rules(self):
        first = b"4'd0: {decision, next_state} = 3'd0;"
        for a, b in [
            (b"posedge clk", b"posedge clk or posedge clear"),
            (b"if (decision) sticky <= 1;", b"sticky <= 0;"),
            (b"valid && decision", b"valid || decision"),
            (b"ww_memory, probe", b"probe, ww_memory"),
            (b"probe[0] = accept", b"probe[0] = request"),
            (first, first.replace(b"4'd0", b"04'd0")),
            (first, first.replace(b"4'd0", b"4'd00")),
            (first, first.replace(b"4'd0", b"4'd1")),
            (first, first.replace(b"4'd0", b"5'd0")),
            (first, first.replace(b"3'd0", b"3'd8")),
            (first, b""),
            (b"module ww_monitor", b"wire rogue;\nmodule ww_monitor"),
        ]:
            with self.subTest(left=a, right=b):
                self.assertEqual(MONITOR.count(a), 1)
                with self.assertRaises(ValueError):
                    source(TRACK, MONITOR.replace(a, b))

    def test_case_values_are_read_from_the_emitted_file(self):
        # A valid but wrong output reaches case-agreement, where AnTT must
        # reject the reflexivity proof against the original machine.
        broken = MONITOR.replace(
            b"4'd0: {decision, next_state} = 3'd0;", b"4'd0: {decision, next_state} = 3'd4;"
        )
        text, _ = source(TRACK, broken)
        self.assertIn("emitted-case m0 r0 = (true, m0)", text)
        self.assertIn("report m0 r0 = false", text)
        self.assertIn("case-agreement m0 r0 = refl", text)

    def test_reset_style_is_part_of_the_contract(self):
        record = json.loads(TRACK)
        with self.assertRaisesRegex(ValueError, "table implementation"):
            source(json.dumps({**record, "recurrence": {}}).encode(), MONITOR)
        for value in [False, 1, None, "true", True]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                source(json.dumps({**record, "async_clear": value}).encode(), MONITOR)
