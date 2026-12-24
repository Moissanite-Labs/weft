"""A causal codec and finite witnesses for the proofs in README.md."""

from fractions import Fraction as Q
from itertools import permutations, product
import json


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encode(seq, closed, capacity, chunk=0, marker=None):
    """Closed indices, then ranks, then MISS. Reset before each marked token."""
    lookup = {x: i for i, x in enumerate(closed)}
    f = len(closed)
    require(len(lookup) == f and capacity > 0 and chunk >= 0, "configuration")
    require(marker is None or marker in lookup, "reset marker")
    cache, events, literals = [], [], []
    for i, x in enumerate(seq):
        if (chunk and i % chunk == 0) or (marker is not None and x == marker):
            cache.clear()
        if x in lookup:
            events.append(lookup[x])
            continue
        if x in cache:
            rank = cache.index(x)
            events.append(f + rank)
            cache.pop(rank)
        else:
            events.append(f + capacity)
            literals.append(x)
        cache.insert(0, x)
        del cache[capacity:]
    return events, literals


def decode(events, literals, closed, capacity, chunk=0, marker=None, on_miss=None):
    f = len(closed)
    require(len(set(closed)) == f and capacity > 0 and chunk >= 0, "configuration")
    require(marker is None or marker in closed, "reset marker")
    cache, seq = [], []
    j = 0
    for i, code in enumerate(events):
        if chunk and i % chunk == 0:
            cache.clear()
        require(0 <= code <= f + capacity, "bad code")
        if code < f:
            x = closed[code]
            if marker is not None and x == marker:
                cache.clear()
        else:
            if code == f + capacity:
                require(j < len(literals), "missing identity")
                if on_miss is not None:
                    on_miss(i, tuple(cache))
                x = literals[j]
                j += 1
                require(x not in closed and x not in cache, "noncanonical miss")
            else:
                require(code - f < len(cache), "unbound rank")
                x = cache.pop(code - f)
            cache = ([x] + cache)[:capacity]
        seq.append(x)
    require(j == len(literals), "extra identity")
    return seq


def wire(seq, capacity, chunk):
    # Alphabet 0..3. Closed token 0. Explicit end symbol, two bits per miss.
    events, literals = encode(seq, (0,), capacity, chunk)
    end = capacity + 2
    width = end.bit_length()
    prefix = "".join(format(x, f"0{width}b") for x in events + [end])
    bits = prefix + "".join(format(x, "02b") for x in literals)
    received = []
    offset = 0
    while True:
        x = int(bits[offset : offset + width], 2)
        offset += width
        if x == end:
            break
        received.append(x)
    count = received.count(capacity + 1)
    tail = [int(bits[i : i + 2], 2) for i in range(offset, len(bits), 2)]
    require(len(bits) == offset + 2 * count and len(tail) == count, "bit ledger")
    require(decode(received, tail, (0,), capacity, chunk) == list(seq), "identity")


def scope(k, reuse):
    # Implicit fixed syntax. In the variable slots x,y alternate, starting with x.
    q = k.bit_length() - 1
    require(1 << q == k and k >= 2 and reuse >= 2 and reuse % 2 == 0, "scope")
    n = reuse + 2
    pairs = k * (k - 1)
    raw_counts = 0
    templates = set()
    for x, y in permutations(range(k), 2):
        seq = [x, y] * (n // 2)
        events, tail = encode(seq, (), k)
        require(events == [k, k] + [1] * reuse and tail == [x, y], "alpha renaming")
        require(decode(events, tail, (), k) == seq, "scope inversion")
        templates.add(tuple(events))
        # One raw BPE rule (0,1). The reverse pair leaves both ends unmatched.
        raw_counts += n - sum(a == 0 and b == 1 for a, b in zip(seq, seq[1:]))
    require(len(templates) == 1 and raw_counts == n * pairs - (n - 1), "count")
    raw_ratio = Q(raw_counts, n * pairs)
    # Fixed widths, except a one-symbol macro alphabet takes no bits.
    table = {
        "l1": (Q(1), Q(q)),
        "naive_one_pair": (raw_ratio, (q + 1) * raw_ratio),
        "anonymous": (Q(1, n), Q(q)),
        "alpha": (Q(1, n), Q(2 * q, n)),
    }
    require((table["anonymous"][1] - table["alpha"][1]) * n == reuse * q, "penalty")
    return {arm: list(map(str, row)) for arm, row in table.items()}


def working_set(w, k, cycles):
    seq = list(range(w)) * cycles
    events, literals = encode(seq, (), k)
    hits = sum(x < k for x in events)
    expected = (cycles - 1) * w if w <= k else 0
    require(hits == expected and len(literals) + hits == len(seq), "cycle threshold")
    require(decode(events, literals, (), k) == seq, "cycle inversion")
    return Q(hits, len(seq))


def main():
    total = 0
    for n in range(8):
        for seq in product(range(4), repeat=n):
            for k in (1, 2, 3):
                for chunk in (0, 4):
                    wire(seq, k, chunk)
                    total += 1
    faults = {
        "unbound": ([1], []),
        "missing": ([3], []),
        "extra": ([], [1]),
        "closed": ([3], [0]),
        "resident": ([3, 3], [1, 1]),
        "overflow": ([4], []),
        "negative": ([-1], []),
        "stale_after_reset": ([3, 0, 1], [1]),
    }
    for label, (events, literals) in faults.items():
        try:
            decode(events, literals, (0,), 2, marker=0)
        except ValueError:
            continue
        raise RuntimeError(label)
    for k in range(1, 65):
        for w in range(1, 67):
            working_set(w, k, 5)
    for k in (2, 4, 8, 16, 32, 64):
        for r in (2, 6, 8, 10, 12):
            scope(k, r)
    print(
        json.dumps(
            dict(
                round_trips=total,
                rejected=sorted(faults),
                cycles=64 * 66,
                scopes=30,
                k64_r8_ratio_and_bits=scope(64, 8),
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
