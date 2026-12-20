"""A packed port is connected by bit significance even when its subscript origin changes."""

import unittest

from wirewitness.capture import tap_bus
from wirewitness.common import Error


def vcd(*items):
    return ("\n".join([*items, "$enddefinitions $end"]) + "\n").encode()


class TapBusTests(unittest.TestCase):
    pins = ({"index": 0, "net": "x[3]"}, {"index": 1, "net": "hold"})

    def test_whole_bus_and_scalar(self):
        for layout, lo, hi in (("[1:0]", 0, 1), ("[3:4]", 4, 3), ("[-1:-2]", -2, -1), ("", 0, 1)):
            data = vcd(f"$var wire 2 # tap {layout} $end")
            self.assertEqual(
                tap_bus(data, "tap", self.pins), {"x[3]": f"tap[{lo}]", "hold": f"tap[{hi}]"}
            )
        scalar = vcd("$var reg 1 # data $end")
        self.assertEqual(tap_bus(scalar, "data", self.pins[:1]), {"x[3]": "data"})

    def test_no_placeholder_width_change_index_shadow_or_event(self):
        bus = "$var wire 2 # tap [1:0] $end"
        for data, pins in (
            (vcd(bus), []),
            (vcd(bus), self.pins[:1]),
            (vcd(bus), self.pins[::-1]),
            (vcd(bus, "$var wire 1 ! tap [1] $end"), self.pins),
            (vcd("$var event 2 # tap [1:0] $end"), self.pins),
            (vcd(bus.replace("tap", "other")), self.pins),
        ):
            with self.subTest(data=data, pins=pins), self.assertRaises(Error):
                tap_bus(data, "tap", pins)
