#!/usr/bin/env python3
"""WireWitness's two-pulse mark and measured, static waveform for GitHub."""

from html import escape
from pathlib import Path

from tour import scope_rows

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "docs" / "media"

INK = "#f5f5f6"
DIM = "#b4b5bb"
MINT = "#78e4ca"
HOT = "#ff957e"
BG = "#111113"


def mark(x, y):
    return f'''<g fill="none" stroke-linejoin="round" stroke-width="4" transform="translate({x} {y})">
<path d="M0 4 H8 V32 H20 V4 H32 V32 H44 V4 H52" stroke="{INK}"/>
<path d="M0 14 H8 V32 H20 V14 H32 V21 H44 V14 H52" stroke="{MINT}"/>
</g>'''


def txt(x, y, label, size=20, color=DIM, weight=400, anchor="start", mono=False):
    face = "IBM Plex Mono, Menlo, monospace" if mono else "Public Sans, Helvetica, Arial, sans-serif"
    return (
        f'<text x="{x}" y="{y}" font-family="{face}" font-size="{size}" font-weight="{weight}" '
        f'fill="{color}" text-anchor="{anchor}">{escape(str(label))}</text>'
    )


def chart(rows, share=False):
    slug = "social" if share else "trigger"
    h = 640 if share else 720
    title = "A write goes missing at tag 41"
    desc = "The write request stays high for two clocks, but only the first write receives an acknowledgement, so the delayed observer asserts at tag 42."
    a = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="{slug}-title {slug}-desc" viewBox="0 0 1280 {h}" width="1280" height="{h}">',
        f'<title id="{slug}-title">{title}</title>',
        f'<desc id="{slug}-desc">{desc}</desc>',
        f'<rect width="1280" height="{h}" fill="{BG}"/>',
        mark(56, 44),
        txt(124, 73, "WireWitness", 32, INK, 700),
        txt(1224, 70, "FPGA OBSERVABILITY", 18, MINT, 500, "end", True),
        txt(56, 154, "Two requests. One acknowledgement.", 56, INK, 700),
    ]
    offset = 0 if share else 40
    if not share:
        a.append(txt(58, 202, "The request at tag 41 looks normal until the next clock.", 25))
    a.append(f'<g transform="translate(0 {offset})">')
    start = 240
    dx = 164

    def left(i):
        return start + i * dx

    def center(i):
        return left(i) + dx // 2

    a.extend(
        [
            f'<rect x="{left(3)}" y="248" width="{dx}" height="272" fill="#2a1e1d"/>',
            f'<rect x="{left(4)}" y="248" width="{dx}" height="272" fill="#152321"/>',
        ]
    )
    for i in range(7):
        a.append(f'<path d="M{left(i)} 248V520" stroke="#353538"/>')
    for i, row in enumerate(rows):
        c = HOT if i == 3 else MINT if i == 4 else DIM
        a.append(txt(center(i), 234, row["t"], 23, c, 500, "middle", True))
    a.append(txt(56, 234, "Sample tag", 21))
    for i, text, c in [(3, "TARGET", HOT), (4, "DECISION", MINT)]:
        a.append(txt(center(i), 200, text, 16, c, 500, "middle", True))
    for k, (key, label) in enumerate([("p", "put"), ("a", "ack"), ("g", "alarm")]):
        y = 296 + 88 * k
        a.append(txt(56, y + 9, label, 26, MINT if key == "g" else INK, 500, "start", True))
        high, low = y - 20, y + 20
        previous = None
        for i, row in enumerate(rows):
            v = high if row[key] else low
            color = MINT if key == "g" else HOT if key == "p" and i == 3 else INK
            path = f"M{left(i)} {previous if previous is not None else v}V{v}H{left(i + 1)}"
            a.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="4"/>')
            previous = v
    for i, y, bit, color in [(3, 276, 1, HOT), (4, 404, 0, MINT)]:
        a.append(
            f'<circle cx="{center(i)}" cy="{y}" r="7" fill="{color}" stroke="{BG}" stroke-width="2"/>'
        )
        a.append(txt(center(i), y - 14, bit, 21, color, 600, "middle", True))
    a.append("</g>")
    a.append(f'<path d="M56 {h - 88}H1224" stroke="#38383c"/>')
    a.append(txt(56, h - 36, "put[t−1] & !ack[t]", 25, MINT, 500, "start", True))
    a.append(txt(1224, h - 36, "0 extra probes    /    1 clock of delay", 22, INK, 500, "end"))
    a.append("</svg>")
    return "\n".join(a) + "\n"


def main():
    samples = scope_rows((ROOT / "integration/wbscope/readback.vcd").read_bytes())
    rows = [x for x in samples if 38 <= x["t"] <= 43]
    if (
        [r["t"] for r in rows] != list(range(38, 44))
        or [r["t"] for r in rows if r["p"]] != [40, 41]
        or [r["t"] for r in rows if r["a"]] != [41]
        or [r["t"] for r in rows if r["g"]] != [42]
    ):
        raise ValueError("The headline no longer describes the captured transaction.")
    MEDIA.mkdir(parents=True, exist_ok=True)
    figure = chart(rows)
    (MEDIA / "trigger.svg").write_text(figure)
    (MEDIA / "social.svg").write_text(chart(rows, True))
    (MEDIA / "mark.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-labelledby="mark-title mark-desc">'
        '<title id="mark-title">WireWitness</title><desc id="mark-desc">Two clock traces diverge in the second pulse.</desc>'
        '<rect width="64" height="64" rx="12" fill="#171719"/>' + mark(6, 14) + "</svg>\n"
    )
    (ROOT / "docs" / "first-capture.html").write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>WireWitness · A missed write</title>
<style>
body{{margin:0;background:#171719;color:{INK};font:18px/1.6 system-ui,sans-serif}}
main{{max-width:1040px;margin:auto;padding:32px 4vw 64px}}
figure{{margin:0}}svg{{display:block;width:100%;height:auto}}figcaption{{margin-top:12px;font-size:15px;color:{DIM}}}
h1{{font-size:clamp(24px,4vw,36px);line-height:1.15}}p{{max-width:68ch}}a{{color:{MINT}}}code{{color:{INK}}}
</style></head><body><main>
<figure>{figure}<figcaption>Six consecutive samples from the simulated WBScope. The scope returned 32 words over Wishbone. Only put and ack constrain the diagnosis.</figcaption></figure>
<h1>Why the first trace is ambiguous</h1>
<p>At tag 41, <code>ack</code> describes the previous request. The mailbox could accept another item if a reader took the first one on this edge. The available probes hide that choice.</p>
<p>At tag 42, <code>ack</code> is low. With <code>put</code> high at tag 41, every compatible execution lost the second write. The monitor can now trigger. The capture buffer keeps the clocks leading up to the failure.</p>
<p>Open <a href="demo.html">the interactive demo</a>, choose Capture and switch between same-cycle and one-cycle detection. Each view uses the same <a href="https://github.com/nazeeh111/WireWitness/blob/main/integration/wbscope/readback.vcd">input VCD</a>.</p>
</main></body></html>
""")


if __name__ == "__main__":
    main()
