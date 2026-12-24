"""Replay every byte and audit the hit counts from last-use positions."""

import io
import json
import keyword
import re
import sys
import tokenize
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data import CORPORA, NAMES, SOURCE, SYNTAX, data, expand, grammar
from tiered import require


def names(corpus, split):
    if corpus == "cpython":
        folder = SOURCE / "email" if split else SOURCE
        for file in sorted(folder.glob("*.py")):
            tokens = tokenize.tokenize(io.BytesIO(file.read_bytes()).readline)
            yield [
                t.string
                for t in tokens
                if t.type == tokenize.NAME and not keyword.iskeyword(t.string)
            ]
    else:
        ids = grammar(2048, 2027) if split else grammar(30000, 2026)
        raw = expand(ids, dict(enumerate(SYNTAX + NAMES)))
        for func in raw.split(b"\n\n")[:-1]:
            yield re.findall(rb"v\d\d", func)


def audit_counts(corpus, i, split):
    counts = Counter()
    documents = 0
    for doc in names(corpus, i):
        documents += 1
        last = {}
        for pos, name in enumerate(doc):
            if name in last:
                rank = sum(t > last[name] for t in last.values())
                counts["hot" if rank < 8 else "warm" if rank < 256 else "far"] += 1
            else:
                counts["new"] += 1
            last[name] = pos
    require(documents == split["documents"] and counts == split["counts"], "rank audit")
    return documents


if __name__ == "__main__":
    path = Path(__file__).with_name("STAGE1_VERDICT.json")
    for corpus in CORPORA:
        meta = data(corpus)[0]
        if path.exists():
            require(
                json.loads(path.read_text())["corpora"][corpus] == meta,
                "replay mismatch",
            )
        sizes = [audit_counts(corpus, i, s) for i, s in enumerate(meta["splits"])]
        print(corpus, "documents and rank counts verified", sizes, flush=True)
