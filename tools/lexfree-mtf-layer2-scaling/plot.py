"""Draw the measured scaling curves with one standard deviation across seeds."""

import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def chart(curves):
    series = [curve for corpus in curves.values() for curve in corpus.values()]
    lo = math.floor(min(p["bpb"] - p["sd"] for line in series for p in line) * 5)
    hi = math.ceil(max(p["bpb"] + p["sd"] for line in series for p in line) * 5)

    def y(rate):
        return round(116 + 240 * (hi - 5 * rate) / (hi - lo), 2)

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="445" viewBox="0 0 1000 445">',
        "<title>Ideal bits per raw byte against parameter count</title>",
        '<rect width="1000" height="445" rx="12" fill="#f7f9fa"/>',
        '<g font-family="DejaVu Sans, sans-serif" fill="#172d3b" font-size="14">',
    ]

    def text(x, h, s, style="", anchor="middle"):
        out.append(f'<text x="{x}" y="{h}" text-anchor="{anchor}" {style}>{s}</text>')

    def line(a, b, c, d, color="#d5dee4", w=1):
        out.append(f'<path d="M{a} {b} L{c} {d}" stroke="{color}" stroke-width="{w}"/>')

    def mark(x, h, color, static):
        tag = (
            f'circle cx="{x}" cy="{h}" r="5"'
            if static
            else f'rect x="{x - 5}" y="{h - 5}" width="10" height="10"'
        )
        out.append(f'<{tag} fill="{color}" stroke="#fff" stroke-width="1.5"/>')

    colors = ["#95450b", "#006e77"]
    text(28, 39, "Bits per raw byte", 'font-weight="bold" font-size="21"', "start")
    text(250, 39, "Lower is better", 'fill="#536878"', "start")
    for i, (x, label) in enumerate(
        [(490, "Static BPE, 2,048 entries"), (755, "Recency with merges")]
    ):
        line(x - 18, 34, x + 18, 34, colors[i], 3)
        mark(x, 34, colors[i], i == 0)
        text(x + 28, 39, label, "", "start")
    for index, (name, title) in enumerate(
        [("wiki", "WikiText-2"), ("cpython", "CPython")]
    ):
        x0 = 80 + index * 485
        text(x0 + 180, 86, title, 'font-weight="bold" font-size="19"')
        for tick in range(lo, hi + 1):
            h = y(tick / 5)
            line(x0 - 10, h, x0 + 370, h)
            text(x0 - 22, h + 5, f"{tick / 5:.1f}", 'fill="#536878"', "end")
        for i, arm in enumerate(["L1_Flat_LargeVocab", "LexFree_MTF_L2"]):
            curve = curves[name][arm]
            color = colors[i]
            last = None
            for j, p in enumerate(curve):
                x = round(
                    x0
                    + 360
                    * math.log(p["params"] / curve[0]["params"])
                    / math.log(curve[-1]["params"] / curve[0]["params"]),
                    2,
                )
                if i == 0:
                    text(x, 385, ["171k", "515k", "1.51M", "4.49M"][j])
                h = y(p["bpb"])
                if last:
                    line(*last, x, h, color, 2.5)
                last = x, h
                a, b = y(p["bpb"] - p["sd"]), y(p["bpb"] + p["sd"])
                line(x, a, x, b, color, 1.5)
                for end in (a, b):
                    line(x - 5, end, x + 5, end, color, 1.5)
            for p in curve:
                x = round(
                    x0
                    + 360
                    * math.log(p["params"] / curve[0]["params"])
                    / math.log(curve[-1]["params"] / curve[0]["params"]),
                    2,
                )
                mark(x, y(p["bpb"]), color, i == 0)
    text(
        500,
        424,
        "Parameters on a log scale  ·  Mean and one standard deviation across three paired seeds",
        'fill="#435969"',
    )
    return "\n".join(out + ["</g></svg>", ""])


if __name__ == "__main__":
    data = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())
    (ROOT / "scaling.svg").write_text(chart(data["scaling"]))
