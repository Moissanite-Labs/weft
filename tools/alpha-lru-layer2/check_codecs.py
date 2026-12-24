"""Replay the CPU codecs. Check causal inputs against a separate LRU implementation."""

import json
import sys
from collections import OrderedDict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from benchmark import ARMS, BOS, CORPORA, check, data


def replay(name, expected):
    meta, bundles, _ = data(name)
    check(meta == expected, "codec drift")
    labels = bundles[ARMS[3]][1]
    mask = labels[:, None] != labels[None, :]
    for c in set(labels):
        group = np.flatnonzero(labels == c)
        check(np.all(mask[group] == mask[group[0]]), "anonymous label leakage")
    check(labels[BOS] == -1, "reserved start")
    details = meta["arms"][ARMS[5]]
    k = details["k"]
    vocab = {x: i for i, x in enumerate(details["closed"])}
    f = len(vocab)
    pieces = [bytes.fromhex(x) for x in details["dictionary"]]
    for split, tokens in enumerate(bundles[ARMS[0]][0]):
        z = bundles[ARMS[5]][0][split]
        codes = b"".join(pieces[i] for i in z)
        check(codes == bundles[ARMS[4]][0][split].astype(np.uint8).tobytes(), "merge mismatch")
        rows = bundles[ARMS[5]][1][1][split]
        cache = OrderedDict()
        history = [BOS, BOS]
        hits = misses = 0
        check(len(codes) == len(tokens), "length")
        for pos, (x, code) in enumerate(zip(tokens.tolist(), codes)):
            if (name == "grammar" and x == 0) or (name == "cpython" and pos % 4096 == 0):
                cache.clear()
            if x in vocab:
                check(code == vocab[x], "syntax")
            elif x in cache:
                check(code == f + list(reversed(cache)).index(x), "recency rank")
                hits += 1
                cache.move_to_end(x)
            else:
                check(code == f + k, "miss")
                row = [x, history[-1], history[-2], *reversed(cache)] + [BOS] * (k - len(cache))
                check(rows[misses].tolist() == row, "miss context or label")
                misses += 1
                cache[x] = None
                if len(cache) > k:
                    cache.popitem(last=False)
            history.append(x)
        check(misses == len(rows), "fiber count")
        if split:
            check((hits, misses) == (details["hits"], details["misses"]), "test counts")
    print(name, "byte recovery, macro expansion, ranks and every miss context verified")


if __name__ == "__main__":
    recorded = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())["budgets"][0]
    for corpus in CORPORA:
        replay(corpus, recorded["corpora"][corpus])
