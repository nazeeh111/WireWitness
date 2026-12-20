"""Care-table replay and deliberately broken one-way debug channels."""

import re
import shutil
import unittest

from wirewitness.channel_rtl import emit, validate
from wirewitness.common import Error

EDA = all(shutil.which(exe) for exe in ("iverilog", "vvp", "yosys"))
TIME = 120


def model(n, m, p, width, raw, rows, encode):
    return {
        "sender": [f"x{i}" for i in range(n)],
        "side": [f"y{i}" for i in range(m)],
        "events": [f"event{i}" for i in range(p)],
        "rows": sorted(rows),
        "width": width,
        "encoder": [[x, encode(x)] for x in sorted({x for x, y, e in rows})],
        "decoder": [list(row) for row in sorted({(encode(x), y, e) for x, y, e in rows})],
        "raw": raw,
    }


def axis():
    # AXIS skid register after reset. X = SVT, Y = RD, events = spill/refill.
    rows = []
    for x, sides in ((0, range(4)), (2, [2, 3]), (3, [0, 1]), (4, range(4)), (6, [2, 3]), (7, [0, 1])):
        for y in sides:
            rows.append([x, y, 2 if (x, y) == (6, 2) else int(x in (3, 7) and y == 1)])
    return model(3, 2, 2, 1, [0, 1], rows, lambda x: int(x in (3, 6, 7)))


class ChannelExportTests(unittest.TestCase):
    def test_only_bit_positions_enter_the_rtl(self):
        m = axis()
        files = emit(m)
        for field in ("sender", "side", "events"):
            m[field][0] = 'arbitrary label\n`include "wrong.sv"'
        self.assertEqual(emit(m), files)
        self.assertIn(".raw({x[2], x[1]})", files["channel_miter.sv"])
        for name in ("channel.sv", "raw.sv"):
            self.assertNotRegex(files[name], r"always|initial|'[bB][xXzZ]")

    def test_raw_projection_cannot_hide_a_collision(self):
        with self.assertRaisesRegex(Error, "Conflicting ww_raw"):
            emit({**axis(), "raw": [0]})

    def test_check_scripts_are_regenerated(self):
        m = axis()
        files = emit(m)
        for name in ("channel.ys", "channel_tb.sv", "channel_miter.sv"):
            with self.subTest(name=name), self.assertRaisesRegex(Error, "Changed channel check"):
                validate(m, {**files, name: ""}, TIME)


@unittest.skipUnless(EDA, "requires Yosys and Icarus")
class ChannelHardwareTests(unittest.TestCase):
    def test_axis_and_picorv32(self):
        def encode(x):
            return 0 if x < 16 else 1 if x == 16 else 2 if x < 31 else 3

        # PicoRV32 high load/store stall and accepted high partial write.
        rows = []
        for x in range(32):
            for y in range(8):
                stalled = (4 if x == 16 else 2) if y == 4 and x >= 16 else 0
                rows.append([x, y, stalled | int(y == 5 and 16 < x < 31)])
        pico = model(5, 3, 3, 2, list(range(5)), rows, encode)
        for m, counts in ((axis(), (16, 6, 8)), (pico, (256, 32, 32))):
            with self.subTest(rows=counts[0]):
                result = validate(m, emit(m), TIME)
                self.assertEqual(result["simulated_rows"], counts[0])
                self.assertEqual(result["encoder_words"], counts[1])
                self.assertEqual(result["decoder_rows"], counts[2])
                self.assertEqual(result["yosys_sat_checks"], 4)
                self.assertTrue(result["raw_checked"])

    def test_zero_width_and_formal_dummy_pin_independence(self):
        m = model(0, 0, 1, 0, [], [[0, 0, 0]], lambda x: 0)
        files = emit(m)
        self.assertIn("assign code[0] = 1'b0;", files["channel.sv"])
        validate(m, files, TIME)
        # Simulation drives the dummy pin low. A free SAT input exposes this dependency.
        mutant = files["channel.sv"].replace("assign events[0] = 1'b0;", "assign events[0] = code[0];")
        self.assertNotEqual(files["channel.sv"], mutant)
        with self.assertRaisesRegex(Error, "proof did fail"):
            validate(m, {**files, "channel.sv": mutant}, TIME)

    def test_ordered_raw_subset_and_empty_side(self):
        rows = [[x, 0, 2 * (x & 1) + (x >> 3)] for x in range(16)]
        m = model(4, 0, 2, 2, [3, 0], rows, lambda x: ((x & 1) << 1) | (x >> 3))
        files = emit(m)
        self.assertIn(".raw({x[0], x[3]})", files["channel_tb.sv"])
        self.assertIn("assign events[1] = raw[1];", files["raw.sv"])
        validate(m, files, TIME)

    def test_individual_checks_catch_faults_even_with_correct_composed_events(self):
        m = model(1, 1, 1, 1, [0], [[0, 0, 0], [1, 1, 1]], lambda x: x)
        # Code 1, side 0 is cared for at the receiver alone.
        m["decoder"].insert(1, [1, 0, 0])
        files = emit(m)
        for name, pattern, replacement, failure in (
            ("channel.sv", r"assign code\[0\] = [^;]+;", "assign code[0] = ~x[0];", "sender"),
            ("channel.sv", r"assign events\[0\] = [^;]+;", "assign events[0] = code[0];", "receiver"),
            ("channel.sv", r"ww_sender tx\(.*;", "assign code = ~x;", "channel"),
            ("raw.sv", r"assign events\[0\] = [^;]+;", "assign events[0] = 1'bx;", "raw"),
        ):
            with self.subTest(failure=failure):
                mutant, count = re.subn(pattern, replacement, files[name])
                self.assertEqual(count, 1)
                with self.assertRaisesRegex(Error, f"{failure} row"):
                    validate(m, {**files, name: mutant}, TIME)
