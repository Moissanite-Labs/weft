"""Discounted Pitman-Yor memory with constant-time point queries.

Pure standard library. Each entry carries a count and its last update time.
Z is the sum of recency weights over distinct units, so updating one entry
refreshes its weight to 1 and multiplies every other weight by RHO.
"""

import math
from collections import Counter

from codec import require

D = 0.5
THETA = 10.0
RHO = 0.97


class Memory:
    def __init__(self):
        self.items = {}
        self.n = 0
        self.Z = 0.0

    def prior(self):
        k = len(self.items)
        return math.log((self.n - D * k) / (THETA + D * k)) if k else -math.inf

    def lookup(self, u):
        if u not in self.items:
            return 0.0, 0.0, 1
        c, t = self.items[u]
        age = self.n - t
        return (
            (c - D) / (self.n - D * len(self.items)),
            RHO**age / self.Z,
            2 + int(age > 0) + int(age >= 8) + int(age >= 64),
        )

    def update(self, u):
        c, t = self.items.get(u, (0, 0))
        old = RHO ** (self.n - t) if c else 0.0
        self.Z = 1.0 + RHO * (self.Z - old)
        self.n += 1
        self.items[u] = (c + 1, self.n)


def trace(words, direct, mem=None):
    """Yield (prior odds, count mass, recency mass, tag) per lexical unit."""
    mem = Memory() if mem is None else mem
    for u in words:
        odds = mem.prior()
        c, r, tag = mem.lookup(u)
        if u not in direct:
            mem.update(u)
        else:
            tag = 0
        yield odds, c, r, tag


def reference_trace(words, direct):
    """Independent O(K) oracle computing every normalizer from scratch."""
    seen = []
    counts = Counter()
    for u in words:
        last = {w: t for t, w in enumerate(seen)}
        weights = {w: RHO ** (len(seen) - 1 - t) for w, t in last.items()}
        c = counts[u]
        n = len(seen)
        k = len(last)
        odds = math.log((n - D * k) / (THETA + D * k)) if k else -math.inf
        pc = (c - D) / (n - D * k) if c else 0.0
        pr = weights[u] / sum(weights.values()) if c else 0.0
        age = n - 1 - last[u] if c else -1
        tag = (
            0
            if u in direct
            else (1 if not c else 2 + int(age > 0) + int(age >= 8) + int(age >= 64))
        )
        yield odds, pc, pr, tag
        if u not in direct:
            counts[u] += 1
            seen.append(u)
