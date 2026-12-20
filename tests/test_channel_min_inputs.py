"""Local sender selection must survive CLI export, native replay and synthesis checks."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from itertools import product
from pathlib import Path
from unittest.mock import patch

from wirewitness import channel_graph as cg
from wirewitness import channel_rtl, cli, proof
from wirewitness import channel_support as cs
from wirewitness.channel import Channel
from wirewitness.common import Budget, Error, Limit, canonical
from wirewitness.engine import Project, read_files, write_files
from wirewitness.optimum import Optimum

TIME = 600
SOURCE = "module unit(input wire clk, y, other, input wire [2:0] x); endmodule\n"
BASE = {"top": "unit", "clock": "clk", "sources": ["unit.sv"], "observed": ["y"]}
RECOLOR = {
    **BASE,
    "event": "(y && x[2]) || (!y && x[0])",
    "assume": ["(!y && !x[2] && !x[1]) || (y && (x == 3'd3 || x == 3'd4))"],
}


def project(config):
    return Project(config, {"unit.sv": SOURCE}, seconds=TIME)


@unittest.skipUnless(shutil.which("yosys"), "needs Yosys")
class MinimumInputTests(unittest.TestCase):
    @unittest.skipUnless(proof.executable(), "needs Rattle")
    def test_cli_recolors_and_binds_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "unit.sv").write_text(SOURCE)
            path = root / "unit.json"
            path.write_bytes(canonical(RECOLOR))
            args = ["encode", str(path), "--send", "x", "--no-eda", "--json", "--timeout", str(TIME)]
            out = root / "optimized"
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(cli.main([*args, "--min-inputs", "-o", str(out)]), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["proof"], "rattle")
            self.assertEqual((report["sender_minimum"], report["sender_inputs"]), (1, ["x[0]"]))
            self.assertTrue((out / "report.html").is_file())
            with (
                patch.object(cg, "solve", side_effect=AssertionError("width search")),
                patch.object(cs, "solve", side_effect=AssertionError("support search")),
                patch.object(cs, "weighted_cover", side_effect=AssertionError("cover search")),
                redirect_stdout(StringIO()) as output,
            ):
                self.assertEqual(cli.main([*args, "--min-inputs", "--replay", str(out)]), 0)
                self.assertEqual(json.loads(output.getvalue()), report)
            p = project(RECOLOR)
            plain = Channel(p, ["x"])
            self.assertNotIn("support", plain.record)
            self.assertNotIn("sender_inputs", plain.report())
            self.assertNotIn("sender_minimum", plain.report())
            data = read_files(out, report["binding"])
            record = json.loads(data["channel.json"])
            self.assertNotEqual(plain.record["encoder"], record["encoder"])
            self.assertNotEqual(plain.binding, report["binding"])
            with self.assertRaisesRegex(Error, "changed"):
                Channel.replay(p, ["x"], [], out, eda=False)
            with self.assertRaisesRegex(Error, "certificate"):
                Channel(p, ["x"], record=plain.record, min_inputs=True)
            # Recompute the manifest after tampering. File hashes alone must not suffice.
            record["support"]["pins"] = [1]
            forged = root / "forged"
            write_files(forged, report["binding"], {**data, "channel.json": canonical(record)})
            with self.assertRaisesRegex(Error, "unselected"):
                Channel.replay(p, ["x"], [], forged, min_inputs=True, eda=False)

    def test_hidden_free_and_timeout(self):
        hidden = Channel(project({**BASE, "event": "other"}), ["x"], min_inputs=True)
        self.assertTrue(hidden.hidden)
        self.assertIsNone(hidden.record["support"])
        self.assertIsNone(hidden.report()["sender_inputs"])
        self.assertIsNone(hidden.report()["sender_minimum"])
        self.assertEqual(hidden.hardware(), {})
        malformed = {**hidden.record, "support": {"pins": [], "cuts": []}}
        with self.assertRaisesRegex(Error, "hidden"):
            Channel(project({**BASE, "event": "other"}), ["x"], min_inputs=True, record=malformed)
        free = Channel(project({**BASE, "event": "y"}), ["x"], min_inputs=True)
        self.assertEqual(free.record["support"], {"pins": [], "cuts": []})
        self.assertEqual(free.report()["sender_inputs"], [])
        self.assertEqual(free.report()["sender_minimum"], 0)
        self.assertEqual(free.report()["width"], 0)
        with self.assertRaises(Limit):
            cs.solve(free.record, Budget(0))
        if proof.executable():
            proof.check(hidden.problems + free.problems, timeout=TIME)

    @unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "needs Icarus")
    def test_projected_boolean_claim_and_rtl_reject_correlated_substitution(self):
        # x[0] and x[1] coincide on all legal rows, so a care-set check alone is insufficient.
        cfg = {**BASE, "observed": [], "event": "x[0]", "assume": ["!x[2] && (x[0] == x[1])"]}
        result = Channel(project(cfg), ["x"], min_inputs=True)
        self.assertEqual(result.rows, [[0, 0, 0], [3, 0, 1]])
        self.assertEqual(result.report()["sender_inputs"], ["x[0]"])
        model = next(q.model for q in result.problems if isinstance(q, Optimum))
        for inputs in product((0, 1), repeat=len(model.inputs) - 2):
            values = [0, 1, *inputs]
            for a, b in model.gates:
                values.append(1 - (values[a] & values[b]))
            self.assertEqual(values[model.observed[0]], values[model.inputs.index("in:0:x[0]")])
        result.validate(TIME)
        files = result.hardware()
        original = files["channel.sv"]
        files["channel.sv"] = original.replace("code[0] = x[0];", "code[0] = x[1];")
        self.assertNotEqual(files["channel.sv"], original)
        with self.assertRaisesRegex(Error, "proof did fail"):
            channel_rtl.validate(result.record, files, TIME)
