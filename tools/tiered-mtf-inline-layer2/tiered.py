"""Document-local move-to-front coding and protected pair merges."""

import math
import random
from collections import Counter

HOT = 176
NEW, WARM, FAR, RAW, RESET, FIRST = range(184, 190)
END_ID = 0  # NUL never occurs in a name. Grammar names start at 10.
BOS = 255
ARMS = (
    "L1_flat",
    "L2_entropy_spike",
    "MTF_Tier_Decoupled",
    "MTF_Tier_Inline_NoL2",
    "MTF_Tier_Inline_L2",
    "MTF_Tier_Inline_ShuffledNull",
)
SEEDS = (17, 29, 43, 71, 101)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def bits_per_byte(main_nats, fiber_nats, size, escapes):
    require(size > 0 and 0 <= escapes <= size, "invalid lengths")
    require(all(math.isfinite(x) and x >= 0 for x in (main_nats, fiber_nats)), "loss")
    return ((main_nats + fiber_nats) / math.log(2) + 64 + 8 * escapes) / size


def rank_code(rank):
    if rank < 8:
        return HOT + rank, b""
    if rank < 256:
        return WARM, bytes(divmod(rank, 16))
    digits = bytearray()
    while rank >= 16:
        digits.append(rank % 16)
        rank //= 16
    digits.append(16 + rank)
    return FAR, bytes(digits)


def encode(documents, alphabet):
    """Each span is (raw name or None, sequence of Layer 1 codes)."""
    direct = {v: i for i, v in enumerate(alphabet)}
    events, payloads = bytearray(), []
    counts = Counter()
    for index, spans in enumerate(documents):
        if index:
            events.append(RESET)
        recent = []
        for name, ids in spans:
            if name is None:
                for token in ids:
                    code = direct.get(token, RAW)
                    events.append(code)
                    if code == RAW:
                        payloads.append(bytes([token]))
                continue
            if name in recent:
                rank = recent.index(name)
                recent.pop(rank)
                code, tail = rank_code(rank)
                counts["hot" if rank < 8 else "warm" if rank < 256 else "far"] += 1
            else:
                require(ids and END_ID not in ids, "ambiguous literal")
                code, tail = NEW, bytes(ids) + bytes([END_ID])
                counts["new"] += 1
            recent.insert(0, name)
            events.append(code)
            if tail:
                payloads.append(tail)
    return bytes(events), payloads, counts


def apply(events, rules):
    for i, pair in enumerate(rules, FIRST):
        events = events.replace(pair, bytes([i]))
    return events


def shuffled(rules):
    active = sorted({x for pair in rules for x in pair if x < NEW})
    base = active.copy()
    random.Random(2026).shuffle(base)
    mapping = dict(zip(active, base))
    return [bytes(mapping.get(x, x) for x in pair) for pair in rules]


def pack(events, payloads, separate=False):
    main, fiber = bytearray(), bytearray()
    it = iter(payloads)
    for code in events:
        main.append(code)
        if NEW <= code <= RAW:
            tail = next(it, None)
            require(tail, "missing payload")
            (fiber if separate and code != RAW else main).extend(tail)
    require(next(it, None) is None, "unused payload")
    return bytes(main), bytes(fiber)


def restore(projected, escapes):
    raw = bytearray(projected)
    i = 0
    for j, value in enumerate(raw):
        if value == 127:
            require(i < len(escapes) and escapes[i] >= 127, "missing byte")
            raw[j] = escapes[i]
            i += 1
    require(i == len(escapes), "extra bytes")
    return bytes(raw)


def decode(main, fiber, rules, alphabet, book, escapes, separate=False):
    """Expand rules only at event boundaries. Literal and rank bytes are opaque."""
    pieces = {i: bytes([i]) for i in range(NEW)}
    for i, pair in enumerate(rules, FIRST):
        require(
            i < BOS and len(pair) == 2 and all(x in pieces for x in pair),
            "invalid rule",
        )
        pieces[i] = pieces[pair[0]] + pieces[pair[1]]
    src, other = iter(main), iter(fiber)
    tail = other if separate else src
    output, recent, docs = bytearray(), [], []
    side = iter(escapes)

    def emit(value):
        for b in value:
            if b == 127:
                b = next(side)
                require(b >= 127, "invalid escape")
            output.append(b)

    def repeat(rank):
        recent.insert(0, recent.pop(rank))
        output.extend(recent[0])
        for x in recent[0]:
            if x >= 127:
                require(next(side) == x, "repeat escape")

    try:
        for event in src:
            if event == RESET:
                docs.append(bytes(output))
                output.clear()
                recent.clear()
            elif event == RAW:
                tok = next(src)
                require(tok not in alphabet, "unnecessary escape")
                emit(book[tok])
            elif event == NEW:
                start = len(output)
                tok = next(tail)
                while tok != END_ID:
                    emit(book[tok])
                    tok = next(tail)
                name = bytes(output[start:])
                require(name and name not in recent, "empty or repeated new name")
                recent.insert(0, name)
            elif event in (WARM, FAR):
                if event == WARM:
                    a, b = next(tail), next(tail)
                    rank = 16 * a + b
                    require(max(a, b) < 16 and rank >= 8, "warm rank")
                else:
                    rank, scale = 0, 1
                    while True:
                        d = next(tail)
                        require(d < 32 and d != 16, "bad digit")
                        rank += (d % 16) * scale
                        if d >= 16:
                            break
                        scale *= 16
                        require(scale < len(recent), "far overflow")
                    require(rank >= 256, "nonminimal rank")
                repeat(rank)
            else:
                for code in pieces[event]:
                    if code < HOT:
                        emit(book[alphabet[code]])
                    else:
                        repeat(code - HOT)
    except (IndexError, KeyError, StopIteration) as exc:
        raise ValueError("invalid or truncated stream") from exc
    require(next(other, None) is None and next(side, None) is None, "trailing data")
    return docs + [bytes(output)]
