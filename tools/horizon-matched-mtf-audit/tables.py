"""Render the numerical tables and check the README against the per-seed results."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import ARMS, require
from decisions import summarize

LABELS = {
    "wiki_256": "English 256",
    "cpython_256": "CPython 256",
    "wiki_512": "English 512",
}


def table(headings, rows):
    def line(fields):
        return "| " + " | ".join(fields) + " |"

    return "\n".join(
        [
            line(headings),
            line([":---"] + ["---:"] * (len(headings) - 1)),
            *map(line, rows),
        ]
    )


def tables(row):
    groups = summarize(row)["groups"]

    def spans(g):
        return [
            f"{g['tests'][k]['mean']:+.6f}"
            for k in (
                "Delta_symbolic",
                "Delta_L2",
                "Delta_horizon",
                "total",
                "static_gain",
            )
        ]

    yield table(
        [
            "Input and limit",
            "List alone",
            "Merges",
            "Earlier blocks",
            "Total",
            "Static gain",
            "Static 8,192",
        ],
        [
            [label, *spans(groups[key]), f"{groups[key]['means'][ARMS[1]]:.6f}"]
            for key, label in LABELS.items()
        ],
    )
    yield table(
        [
            "Input and limit",
            "Within block",
            "Earlier blocks",
            "Paired p for earlier blocks",
        ],
        [
            [
                label,
                f"{1 - groups[key]['shares']['Delta_horizon']:.2%}",
                f"{groups[key]['shares']['Delta_horizon']:.2%}",
                f"{groups[key]['tests']['Delta_horizon']['p']:.5g}",
            ]
            for key, label in LABELS.items()
        ],
    )
    arms = [
        "Static 2,048",
        "Static 8,192",
        "Reset alone",
        "Reset with merges",
        "Reset with shuffled rules",
        "Document alone",
        "Document with merges",
        "Document with shuffled rules",
    ]
    yield table(
        ["Method", *LABELS.values()],
        [
            [
                name,
                *[
                    f"{groups[key]['means'][arm]:.6f}"
                    if arm in groups[key]["means"]
                    else "Unmeasured"
                    for key in LABELS
                ],
            ]
            for name, arm in zip(arms, ARMS, strict=True)
        ],
    )
    names = {
        "vs2048": "Reset vs static 2,048",
        "vs8192": "Reset vs static 8,192",
        "Delta_L2": "Reset vs no merges",
        "vs_shuffle": "Reset vs shuffled",
        "doc_L2": "Document vs no merges",
        "doc_vs_shuffle": "Document vs shuffled",
        "doc_vs8192": "Document vs static 8,192",
        "static_gain": "Static 8,192 vs 2,048",
    }

    def cell(case, k):
        test = groups[case]["tests"].get(k)
        return f"{test['mean']:+.6f} ({test['p']:.5g})" if test else "Unmeasured"

    yield table(
        ["Comparison", *LABELS.values()],
        [[name, *[cell(case, k) for case in LABELS]] for k, name in names.items()],
    )


if __name__ == "__main__":
    row = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())
    for block in tables(row):
        if sys.argv[1:] == ["--check"]:
            require(block in (ROOT / "README.md").read_text(), "README mismatch")
        else:
            print(block + "\n")
