"""Byte-preserving lexical units and barrier-safe merge counting.

Pure standard library. Symbol constants match the compact receipts in
receipts.json. Barriers separate symbols that may not be joined by a merge.
"""

import math
import random
from collections import Counter

BASE, LARGE, CLOSED, HOT = 512, 8192, 256, 8
NEW, END, WARM, FAR, FIRST = range(BASE + CLOSED + HOT, BASE + CLOSED + HOT + 5)
VOCAB = 1024
PUNCTUATION = frozenset(b"()[]{}:,.=\r\n")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def units(raw):
    """Group adjacent letters/digits, or identical whitespace. Keep punctuation singly."""
    text = raw.decode("utf8", "surrogateescape")
    i = 0
    while i < len(text):
        j = i + 1
        if text[i].isalnum():
            while j < len(text) and text[j].isalnum():
                j += 1
        elif text[i].isspace():
            while j < len(text) and text[j] == text[i]:
                j += 1
        yield text[i:j].encode("utf8", "surrogateescape")
        i = j


def barriers(closed):
    """Symbols that block a merge: hot ranks and closed units with punctuation."""
    return set(range(BASE + CLOSED, NEW)) | {
        i + BASE for i, u in enumerate(closed) if set(u) & PUNCTUATION
    }


def barrier_safe_stream(events, blocked):
    """Translate every barrier to END before adjacent pair counting."""
    return chr(END).join(events).translate({i: END for i in blocked})


def eligible(code):
    """True for direct and hot symbols, or for already formed merge symbols."""
    return BASE <= code < NEW or FIRST <= code < VOCAB


def pair_histogram(stream):
    """Count adjacent eligible code-point pairs, skipping barrier-separated pairs."""
    codes = [ord(c) for c in stream]
    counts = Counter()
    for a, b in zip(codes, codes[1:]):
        if eligible(a) and eligible(b):
            counts[(a, b)] += 1
    return counts


def best_pair(events, closed):
    """Inductive barrier-safe pair selection used before a merge is accepted."""
    blocked = barriers(closed)
    stream = barrier_safe_stream(events, blocked)
    counts = pair_histogram(stream)
    require(counts, "insufficient pairs")
    pair, freq = max(counts.items(), key=lambda item: (item[1], item[0]))
    require(freq >= 2, "insufficient pairs")
    return pair, freq, blocked


def safe_check(rules, closed):
    """Inductively reject any merge that touches a barrier or forbidden symbol."""
    allowed = set(range(BASE, BASE + CLOSED)) - barriers(closed)
    for i, pair in enumerate(rules):
        require(
            len(pair) == 2 and all(ord(c) in allowed for c in pair), "forbidden merge"
        )
        allowed.add(i + FIRST)


def scramble(rules, seed=2026):
    """Deterministic permutation of source symbols for an unrelated-cache control."""
    src = sorted({ord(c) for p in rules for c in p if ord(c) < NEW})
    dst = src.copy()
    random.Random(seed).shuffle(dst)
    table = dict(zip(src, dst))
    return [p.translate(table) for p in rules]


def bpb(nats, nbytes, documents):
    """Bits per original byte, including 64 header bits per document and globally."""
    require(
        math.isfinite(nats) and nats >= 0 and nbytes > 0 and documents > 0,
        "bad accounting",
    )
    return (nats / math.log(2) + 64 * (1 + documents)) / nbytes
