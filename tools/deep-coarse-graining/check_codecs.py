"""Replay tokenisation on CPU and compare the learned maps with the report."""

import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from benchmark import ARMS, BOS, CORPORA, T, V, check, data


def replay(name, expected):
    meta, bundles, surprise = data(name)
    check(meta == expected, "codec drift")
    train, test = bundles[ARMS[0]][0]
    for arm in ARMS[3:]:
        labels = bundles[arm][1]
        # A decoder only has the macro class, so every rank must give the same mask.
        mask = labels[:, None] != labels[None, :]
        for c in set(labels):
            group = np.flatnonzero(labels == c)
            check(np.all(mask[group] == mask[group[0]]), "rank leakage")
        check(labels[BOS] == -1 and not np.any(labels[test] < 0), "invalid class")
    counts = np.bincount(train, minlength=V)
    null, full = (bundles[k][1] for k in (ARMS[3], ARMS[-1]))
    for k in range(int(counts.max()).bit_length()):
        band = (counts >= 2**k) & (counts < 2 ** (k + 1))
        check(sorted(null[band]) == sorted(full[band]), "random control")
    if name == "grammar":
        # Independent scan of actual shifted triples. Include the lost last input at reset.
        opens, cuts = 0, 0
        for start in range(0, len(test), T):
            window = test[start : start + T]
            x = [BOS, *window]
            for i, token in enumerate(window, 1):
                if token >= 2:
                    continue
                opens += 1
                if i == T or i % 3 == 2:
                    cuts += 1
                    continue
                a = i - i % 3
                first = 0 if a == 0 else surprise[x[a - 1], x[a]]
                second = surprise[x[a], x[a + 1]]
                cuts += int(i == a + int(second > first))
        info = meta["arms"][ARMS[2]]
        check((opens, cuts) == (info["openers"], info["cuts"]), "routing cuts")
    print(name, "verified round trips, maps, random control and local masks")


if __name__ == "__main__":
    recorded = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())["budgets"][0]
    for corpus in CORPORA:
        replay(corpus, recorded["corpora"][corpus])
