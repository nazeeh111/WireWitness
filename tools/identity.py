#!/usr/bin/env python3
"""WireWitness's two-pulse mark and measured, static waveform for GitHub."""

import csv
import json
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


def scan_chart():
    """Draw the recorded bits only. Check the comparison behind each annotation."""
    folder = ROOT / "docs/evidence/axis_scan/refill"
    info = json.loads((folder / "report.json").read_bytes())
    with (folder / "timeline.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    focus = info["focus"]
    signals = ["s_axis_tvalid", "s_axis_tready", "m_axis_tready", "m_axis_tvalid"]
    values = []
    for name in signals:
        bit = 1 << info["signals"].index(name)
        values.append(
            [
                int(bool(int(row["observed_word"], 16) & bit))
                if int(row["known_mask"], 16) & bit
                else None
                for row in rows
            ]
        )
    history = json.loads((folder / "scan.json").read_bytes())
    witness, moves = history["detail"], history["plant"]["moves"]
    # Enumerate both demonstrated paths through sample 5. With the other
    # bits fixed, the possible output levels at 6 identify the path.
    if (
        [int(r["sample"]) for r in rows] != list(range(8))
        or (focus["sample"], focus["decided_at"], focus["verdict"]) != (2, 6, "failure")
        or rows[2]["online"] != "ambiguous"
        or values[0][2] is not None
        or values[3][6] != 1
        or info["proof"] != "rattle"
    ):
        raise ValueError("Unexpected capture, focus or decision in the AXI illustration")
    mask = int(rows[6]["known_mask"], 16)
    actual = int(rows[6]["observed_word"], 16)
    output = 1 << info["signals"].index("m_axis_tvalid")
    for event, key in enumerate(("clear", "failure")):
        path = [moves[i] for i in witness[key]]
        if len(path) != 6 or path[2][2] != event:
            raise ValueError("Unexpected event in the AXI histories")
        for i, (s, w, _, _, _) in enumerate(path):
            if w & int(rows[i]["known_mask"], 16) != int(rows[i]["observed_word"], 16):
                raise ValueError("AXI histories disagree with the recording")
            if i and path[i - 1][3] != s:
                raise ValueError("Broken AXI history")
        levels = {
            int(bool(w & output))
            for s, w, *_ in moves
            if s == path[-1][3] and (w ^ actual) & (mask ^ output) == 0
        }
        if levels != {event}:
            raise ValueError("Output does not separate the displayed histories")

    amber = "#ffd28a"
    left, dx = 282, 118

    def center(i):
        return left + dx * i + dx // 2

    image = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="640" viewBox="0 0 1280 640" role="img" aria-labelledby="trace-title trace-desc">',
        '<title id="trace-title">Did the skid buffer accept a second beat?</title>',
        '<desc id="trace-desc">Input valid at sample 2 was lost. Output valid is one at sample 6, which proves the buffer accepted the beat at 2.</desc>',
        '<defs><pattern id="gap" width="9" height="9" patternUnits="userSpaceOnUse"><path d="M0 9L9 0" stroke="#564433" stroke-width="1.3"/></pattern></defs>',
        '<rect width="1280" height="640" fill="#111113"/>',
        mark(52, 32),
        txt(120, 61, "WireWitness", 30, INK, 700),
        txt(1226, 58, "AXI STREAM   /   CAPTURE 01", 19, MINT, 500, "end", True),
        txt(52, 131, "Did the skid buffer accept a second beat?", 49, INK, 700),
        txt(52, 199, "Sample", 22, DIM),
    ]
    for i in range(8):
        x = left + i * dx
        accent = amber if i == 2 else MINT if i == 6 else DIM
        if i in (2, 6):
            fill = "#2c231c" if i == 2 else "#152825"
            image.append(f'<rect x="{x}" y="166" width="{dx}" height="337" rx="6" fill="{fill}"/>')
        image.append(txt(center(i), 200, i, 25, accent, 600, "middle", True))
    for i in range(9):
        x = left + i * dx
        image.append(f'<path d="M{x} 216V503" stroke="#36363a"/>')
    for j, (name, bits) in enumerate(zip(signals, values, strict=True)):
        y = 252 + j * 72
        image.append(txt(52, y + 8, name, 24, INK, 500, "start", True))
        image.append(f'<path d="M52 {y - 36}H1226" stroke="#313135"/>')
        prev = None
        for i, bit in enumerate(bits):
            x = left + i * dx
            if bit is None:
                image.extend(
                    [
                        f'<rect x="{x + 2}" y="{y - 24}" width="{dx - 4}" height="48" fill="url(#gap)"/>',
                        txt(center(i), y + 10, "?", 29, amber, 600, "middle", True),
                    ]
                )
                prev = None
                continue
            line = y + 19 - 38 * bit
            decisive = i == 6 and j == 3
            color = MINT if decisive else "#d5d9dd"
            path = f"M{x} {prev if prev is not None else line}V{line}H{x + dx}"
            image.append(f'<path d="{path}" stroke="{color}" stroke-width="3.5" fill="none"/>')
            if decisive:
                image.append(f'<circle cx="{center(i)}" cy="{line}" r="7" fill="{MINT}"/>')
            image.append(
                txt(
                    center(i),
                    y + 7,
                    bit,
                    19,
                    MINT if decisive else DIM,
                    600 if decisive else 400,
                    "middle",
                    True,
                )
            )
            prev = line
    image.extend(
        [
            '<path d="M52 504H1226" stroke="#313135"/>',
            f'<path d="M{center(2)} 509v27h176m120 0h176v-27" fill="none" stroke="#a89e88" stroke-width="2"/>',
            txt((center(2) + center(6)) // 2, 544, "4 clocks", 20, INK, 500, "middle", True),
            txt(52, 600, "02", 27, amber, 600, "start", True),
            txt(110, 600, "Both histories fit.", 29, INK, 600),
            txt(674, 600, "06", 27, MINT, 600, "start", True),
            txt(732, 600, "The second beat is confirmed.", 29, INK, 600),
            "</svg>",
        ]
    )
    return "\n".join(image) + "\n"


def memory_chart():
    """Two measured histories. All columns are pre-edge samples, including code."""
    example = json.loads((ROOT / "integration/axil_write/six.json").read_bytes())
    b, f = (example["traces"][i] for i in (1, 5))
    cut, lag = example["cut"], example["delay"]
    if (cut, lag, b["response"], f["response"], b["code"][cut], f["code"][cut]) != (
        6,
        4,
        "1000",
        "1001",
        1,
        5,
    ):
        raise ValueError("The queue comparison changed")
    gold = "#ffc06f"
    start = 282
    step = 92
    edge = start + cut * step
    last = start + 10 * step
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" width="1280" height="664" viewBox="0 0 1280 664">',
        '<title id="title">Why a four-clock alarm needs memory</title>',
        '<desc id="desc">Two simulated AXI-Lite traces. Only F queued a write at 5. The 78 offered bits match from 6 through 9. Both alarms rise at 6. Only F rises again at 9.</desc>',
        '<rect width="1280" height="664" rx="16" fill="#131518"/>',
        mark(58, 38),
        txt(128, 66, "WireWitness", 30, INK, 650),
        txt(1202, 64, "AXI-LITE   /   FOUR-CLOCK ALARM", 18, DIM, 500, "end", True),
        txt(57, 139, "Which write is still waiting?", 52, INK, 650),
        txt(59, 184, "Only run F queued a write at sample 5. Its alarm must fire at 9.", 25),
        f'<rect x="{edge}" y="228" width="{step * 4}" height="339" fill="#162d29"/>',
        f'<rect x="{edge - step}" y="271" width="{step}" height="92" fill="#372c20"/>',
        f'<rect x="{last - step}" y="471" width="{step}" height="96" fill="#3a2e21"/>',
        txt(60, 255, "Sample", 20),
    ]
    for i in range(11):
        x = start + i * step
        line = "#75ccba" if i == cut else "#35393e"
        out.append(f'<path d="M{x} 270 V567" stroke="{line}" stroke-width="1.4"/>')
        if i < 10:
            out.append(
                txt(x + step // 2, 255, i, 22, gold if i in (5, 9) else DIM, 400, "middle", True)
            )
    for row, (key, name) in enumerate(
        [("queued", "Queued write"), ("probe", "Tap bus"), ("ww_alarm", "Alarm")]
    ):
        y = 318 + 100 * row
        out.append(txt(59, y + 7, name, 22, INK, 550))
        for tr, (label, record, c) in enumerate((("B", b, MINT), ("F", f, gold))):
            base = y + tr * 40 - 20
            out.append(txt(246, base + 7, label, 21, c, 600, "middle", True))
            signals = record["signals"]
            if key == "probe":
                for i in range(10):
                    word = "".join(signals[k][i] for k in reversed(example["probe_lsb_first"]))
                    out.append(
                        txt(start + i * step + step // 2, base + 7, word, 22, c, 400, "middle", True)
                    )
            else:
                path = ""
                for i, v in enumerate(signals[key]):
                    x = start + i * step
                    high = base - 11
                    if v == "1":
                        out.append(
                            f'<rect x="{x}" y="{high}" width="{step}" height="22" fill="{c}" opacity=".15"/>'
                        )
                    level = high if v == "1" else base + 11
                    path += (f"M{x} " if not i else "V") + f"{level}H{x + step}"
                out.append(f'<path d="{path}" stroke="{c}" fill="none" stroke-width="3"/>')
    out += [
        f'<path d="M{start} 368 H{last} M{start} 468 H{last}" stroke="#35393e"/>',
        txt(59, 619, "Stored at 6", 22),
        txt(232, 619, "B   001", 23, MINT, 600, "start", True),
        txt(368, 619, "F   101", 23, gold, 600, "start", True),
        txt(555, 619, "Both codes end in 01.", 22, INK),
        f'<path d="M{edge} 578v8h{step * 4}v-8" fill="none" stroke="{MINT}" stroke-width="1.5"/>',
        txt(edge + 2 * step, 619, "All 78 offered bits match", 21, MINT, 500, "middle"),
        "</svg>",
    ]
    return "\n".join(out) + "\n"


def pulse_chart():
    """An erasure and its second observable copy in two actual VCD scans."""
    study = json.loads((ROOT / "integration/filters/marginal-results.json").read_bytes())
    public, extra = (study["checks"][name]["capture"] for name in ("s5", "s3"))
    raw = "".join(word[-2] for word in public["bus"][:5])
    age = "".join(word[0] for word in extra["bus"][:5])
    if (
        raw != "1x110"
        or age != "00111"
        or [word[1:] for word in extra["bus"]] != public["bus"]
        or public["focus"]["opposed_through"] != 15
        or extra["focus"]["decided_at"] != 4
        or extra["focus"]["verdict"] != "failure"
    ):
        raise ValueError("The filter scan changed")
    x0, step = 206, 128
    gold = "#ffc06f"
    pieces = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" '
            'width="1280" height="554" viewBox="0 0 1280 554">'
        ),
        '<title id="title">Did the pulse last four clocks?</title>',
        (
            '<desc id="desc">A simulated OpenTitan trace. The input reads 1, unknown, 1, 1, 0. '
            "The input delayed by two clocks reads 0, 0, 1, 1, 1. The high at sample 3 "
            "recovers the missing input at 1. The signal fell one clock short of passing.</desc>"
        ),
        '<rect width="1280" height="554" rx="16" fill="#131518"/>',
        mark(55, 33),
        txt(125, 62, "WireWitness", 30, INK, 650),
        txt(1220, 59, "OPENTITAN   /   PROBE PLANNER", 18, DIM, 500, "end", True),
        txt(53, 139, "Did the pulse last four clocks?", 53, INK, 650),
        txt(56, 207, "Sample", 22),
        '<rect x="334" y="228" width="128" height="87" fill="#392e21"/>',
        '<rect x="590" y="362" width="128" height="87" fill="#17332e"/>',
        txt(55, 280, "Input", 27, INK, 600),
        txt(55, 416, "Age 2", 27, INK, 600),
    ]
    for i in range(6):
        x = x0 + step * i
        pieces.append(f'<path d="M{x} 226v90 M{x} 361v89" stroke="#41444c"/>')
        if i < 5:
            color = {1: gold, 3: MINT}.get(i, DIM)
            pieces.append(txt(x + step // 2, 207, i, 22, color, 600, "middle", True))
    for word, y, color in ((raw, 255, INK), (age, 389, MINT)):
        for i, bit in enumerate(word):
            x = x0 + step * i
            if bit == "x":
                pieces.extend(
                    [
                        (
                            f'<path d="M{x} {y}h128 M{x} {y}v33h128v-33" fill="none" '
                            f'stroke="{gold}" stroke-width="2" stroke-dasharray="6 6"/>'
                        ),
                        txt(x + 64, y + 26, "?", 26, gold, 650, "middle", True),
                    ]
                )
                continue
            level = y if bit == "1" else y + 33
            rising = i and word[i - 1] == "0" and bit == "1"
            falling = i and word[i - 1] == "1" and bit == "0"
            edge = f"M{x} {y}v33" if rising or falling else ""
            pieces.append(f'<path d="{edge}M{x} {level}h{step}" stroke="{color}" stroke-width="4"/>')
    pieces.extend(
        [
            '<path d="M398 300v38h45 M610 338h44v43" fill="none" stroke="#98acaa" stroke-width="2"/>',
            f'<circle cx="654" cy="389" r="7" fill="{MINT}"/>',
            txt(526, 345, "2 clocks later", 21, INK, 500, "middle"),
            txt(897, 258, "Public pins only", 23),
            txt(897, 299, "1011 or 1111", 32, gold, 600, mono=True),
            txt(897, 392, "One extra probe", 23),
            txt(897, 433, "1111, then low", 32, MINT, 600, mono=True),
            '<path d="M55 472H1224" stroke="#41444c"/>',
            txt(
                55,
                522,
                "Sample 3 recovers the missing bit. The pulse stopped one clock short of five.",
                25,
                INK,
            ),
            "</svg>",
        ]
    )
    return "\n".join(pieces) + "\n"


def drive_chart():
    """Derive the README timing diagram from the exact downloaded experiment."""
    page = (ROOT / "docs/drive.html").read_bytes()
    lab = json.loads(page.split(b'id="experiment">')[1].split(b"</script>", 1)[0])
    (case,) = (x for x in lab["items"] if x["slug"] == "quiet-cube")
    r = case["r"]
    (witness,) = (x for x in r["readings"] if x["signal"] == "alarm")
    words = [s["word"] if s else "RST" for s in r["steps"]]
    hit = [s["alarm"] if s else 0 for s in r["steps"]]
    hold = [s["sticky"] if s else 0 for s in r["steps"]]
    bad = [y ^ (w in witness["flips"]) for y, w in zip(hit, words, strict=True)]
    if not (
        words == ["RST", "0000", "1100", "1111", "0110", "1110", "1010"]
        and hit == [0, 0, 0, 0, 0, 1, 0]
        and bad == hold == [0, 0, 0, 0, 0, 1, 1]
        and r["sticky_edges"] == [5, 6]
        and r["raw_edges"] == [7]
        and r["read_lower"] == 3
        and r["clock_lower"] == 7
    ):
        raise ValueError("The downloaded test no longer supports the caption")
    gold = "#ffcc86"
    blue = "#b5caff"
    grid = "#313d45"
    x0 = 232
    width = 91
    pieces = [
        '<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" viewBox="0 0 1280 532" width="1280" height="532">',
        '<title id="title">One reading exposes an extra hit</title>',
        '<desc id="desc">At clock six both triggers fire. At seven input ready drops, yet the faulty one still fires. Both sticky outputs remain high.</desc>',
        '<rect width="1280" height="532" rx="22" fill="#101519"/>',
        mark(48, 40),
        txt(125, 66, "WireWitness", 29, INK, 600),
        txt(1230, 64, "AXI STREAM   /   TRIGGER TEST", 20, DIM, 500, "end", True),
        '<path d="M48 98H1232" stroke="#37414a" stroke-width="1.4"/>',
        f'<rect x="{x0 + 6 * width}" y="126" width="{width}" height="307" fill="{gold}" opacity=".07"/>',
        f'<path d="M{x0 + 6 * width} 126h{width}" stroke="{gold}" stroke-width="3"/>',
        txt(48, 161, "Clock edge", 21),
        txt(48, 215, "Probe pins", 21, blue),
        txt(48, 280, "Alarm", 24, MINT, 550),
        txt(48, 350, "Faulty alarm", 24, HOT, 550),
        txt(48, 417, "Sticky · both", 24, INK, 550),
    ]
    for i, w in enumerate(words):
        x = x0 + i * width
        mid = x + width / 2
        pieces.extend(
            [
                f'<path d="M{x} 135V433" stroke="{grid}" stroke-width="1.5" stroke-dasharray="5 5"/>',
                txt(mid, 161, i + 1, 22, gold if i == 6 else DIM, 500, "middle", True),
                f'<path d="M{x + 1} 206 l8 -19h73l8 19 -8 19h-73Z" fill="#1b2938" stroke="#536888" stroke-width="1.2"/>',
                txt(mid, 214, w, 23, gold if i == 0 else blue, 500, "middle", True),
            ]
        )
    for levels, y, color in [(hit, 287, MINT), (bad, 357, HOT), (hold, 427, INK)]:
        path = f"M{x0} {y}"
        for i, level in enumerate(levels):
            top = y - 34 * level
            if i and levels[i - 1] != level:
                path += f" V{top}"
            path += f" h{width}"
        pieces.extend(
            [
                f'<path d="{path}V{y}Z" fill="{color}" opacity=".09"/>',
                f'<path d="{path}" fill="none" stroke="{color}" stroke-width="4" stroke-linejoin="round"/>',
            ]
        )
    for i, y in [(4, 427), (5, 393)]:
        pieces.append(
            f'<circle cx="{x0 + (i + 0.5) * width}" cy="{y}" r="9" stroke="{blue}" stroke-width="4" fill="#101519"/>'
        )
    for y in (287, 323):
        pieces.append(
            f'<path d="M{824} {y - 10}l10 10 -10 10 -10 -10Z" fill="{gold}" stroke="#101519" stroke-width="2"/>'
        )
    pieces.extend(
        [
            '<path d="M910 130V434" stroke="#37414a" stroke-width="1.4"/>',
            txt(953, 170, "Edge 7", 34, INK, 600),
            txt(953, 212, "Input ready fell.", 25),
            txt(953, 248, "Sticky stayed high.", 25),
            txt(953, 304, "Read the alarm", 25, gold, 550),
            txt(953, 337, "before the edge.", 25, gold, 550),
            txt(956, 412, "0", 47, MINT, 550, "start", True),
            txt(995, 411, "ref", 22, INK),
            txt(1081, 412, "1", 47, HOT, 550, "start", True),
            txt(1120, 411, "fault", 22, INK),
            '<path d="M48 461H1232" stroke="#37414a" stroke-width="1.4"/>',
            f'<circle cx="59" cy="495" r="8" fill="none" stroke="{blue}" stroke-width="3"/>',
            txt(81, 502, "Read sticky after the edge", 21, INK),
            f'<path d="M428 485l10 10 -10 10 -10 -10Z" fill="{gold}"/>',
            txt(451, 502, "Read alarm before the edge", 21, INK),
            txt(1231, 502, "3 readings  /  7 clocks", 20, DIM, 500, "end", True),
            "</svg>",
        ]
    )
    return "\n".join(pieces) + "\n"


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
    (MEDIA / "drive.svg").write_text(drive_chart())
    (MEDIA / "scan.svg").write_text(scan_chart())
    (MEDIA / "state.svg").write_text(memory_chart())
    (MEDIA / "allocation.svg").write_text(pulse_chart())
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
