"""Compare the guarded-state laws with transitions of the original converter."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from collections import deque
from itertools import product
from pathlib import Path

from wirewitness.logic import FALSE, TRUE, Graph
from wirewitness.trial_reset import Mask

HERE = Path(__file__).resolve().parents[1] / "integration/width_trial"


@unittest.skipUnless(shutil.which("iverilog") and shutil.which("vvp"), "requires Icarus")
class WidthProjection(unittest.TestCase):
    def test_original_transitions(self):
        # The simulation includes more status bits than the compiler needs.
        # Current register contents are deposited before every transition.
        for down in (False, True):
            with self.subTest(down=down), tempfile.TemporaryDirectory() as tmp:
                flags = ["-DDOWN"] if down else []
                subprocess.run(
                    [
                        "iverilog",
                        "-g2012",
                        "-s",
                        "rows",
                        "-o",
                        "rows.vvp",
                        *flags,
                        HERE / "axis_adapter.v",
                        HERE / "adapter.sv",
                        HERE / "rows.sv",
                    ],
                    cwd=tmp,
                    check=True,
                    timeout=60,
                )
                rows = subprocess.check_output(["vvp", "rows.vvp"], cwd=tmp, text=True, timeout=60)
                self.audit(rows, down)

    def audit(self, rows, down):
        # From bit 0 up, first, held, saved_last, m_valid, buffered valid,
        # buffered last, then the byte mask (down) or segment counter (up).
        width = 8 if down else 7
        states, commands = range(1 << width), range(8)
        table = {}
        for row in rows.splitlines():
            s, u, r, z, t = map(int, row.split())
            self.assertIn(t, states)
            self.assertNotIn((s, u, r), table)
            ok, word, event = z >> 5, (z >> 1) & 15, z & 1
            self.assertEqual(
                ok,
                (not (s & 1) or not (u & 4))
                and (not (s & 2) or (u & 4 and (s >> 2) & 1 == (u >> 1) & 1)),
            )
            self.assertEqual(word, (u & 4) << 1 | (not (s & 16)) << 2 | ((s >> 3) & 1) << 1 | u & 1)
            self.assertEqual(event, word == 14)
            table[s, u, r] = ok, word, event, t
        self.assertEqual(set(table), set(product(states, commands, (0, 1))))

        def audit_mask(image):
            roots = set()
            faults = set()
            for s, u in product(states, commands):
                self.assertEqual(image[image[s]], image[s])
                roots.add(image[table[s, u, 1][3]])
                a = table[s, u, 0]
                b = table[image[s], u, 0]
                if a[0] != b[0]:
                    faults.add("legal")
                if a[0] and a[1:3] != b[1:3]:
                    faults.add("response")
                if a[0] and image[a[3]] != image[b[3]]:
                    faults.add("future")
            return roots, faults

        def closure(roots, image):
            seen = {image[s] for s in roots}
            todo = deque(seen)
            while todo:
                s = todo.popleft()
                for u in commands:
                    ok, _, _, t = table[s, u, 0]
                    if ok and image[t] not in seen:
                        seen.add(image[t])
                        todo.append(image[t])
            return seen

        payload = [5, 6, 7] if down else [5]
        for active in (0, 1):
            mask = Mask(list(range(width)), {"enable": 4, "active": active, "payload": payload})
            image = []
            for s in states:
                raw = [TRUE if (s >> i) & 1 else FALSE for i in range(width)]
                encoded = mask.project(Graph(), raw)
                value = sum((bit == TRUE) << i for i, bit in enumerate(encoded))
                self.assertEqual(value, s if (s >> 4) & 1 == active else s & ~(224 if down else 32))
                image.append(value)
            roots, faults = audit_mask(image)
            if not active:
                self.assertGreater(len(roots), 1)
                continue
            self.assertEqual((roots, faults), ({1}, set()))
            reset = {table[s, u, 1][3] for s, u in product(states, commands)}
            full = closure(reset, states)
            compact = closure(roots, image)
            self.assertEqual({image[s] for s in full}, compact)
            self.assertEqual(
                (len(reset), len(full), len(compact)), (8, 34, 17) if down else (2, 18, 14)
            )
            # Always forgetting the flag that must be held through a stall,
            # or always ignoring a valid payload, invalidates the abstraction.
            self.assertIn("legal", audit_mask([x & ~4 for x in image])[1])
            self.assertIn("future", audit_mask([x & ~(192 if down else 32) for x in image])[1])


if __name__ == "__main__":
    unittest.main()
