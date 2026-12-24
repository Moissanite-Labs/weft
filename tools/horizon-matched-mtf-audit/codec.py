"""A single byte-preserving transform for independent raw byte blocks."""

import math
import random
from collections import Counter
from functools import lru_cache

BASE, LARGE, CLOSED, HOT = 512, 8192, 256, 8
NEW, END, WARM, FAR, FIRST = range(BASE + CLOSED + HOT, BASE + CLOSED + HOT + 5)
VOCAB = 1024
ARMS = (
    "Static_2048",
    "Static_8192",
    "ChunkReset_MTF_NoL2",
    "ChunkReset_MTF_L2",
    "ChunkReset_MTF_Shuffled",
    "DocScope_MTF_NoL2",
    "DocScope_MTF_L2",
    "DocScope_MTF_Shuffled",
)
SEEDS = (17, 29, 43, 71, 101, 127, 149, 173, 197, 223)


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


def symbol_string(ids):
    return "".join(map(chr, ids))


def encode(raw, direct, spell, state=None):
    """One character per symbol internally. No truncation of the recency list."""
    cache, seen = ([], set()) if state is None else state
    out, counts = [], Counter()
    for word in units(raw):
        if word in direct:
            out.append(chr(direct[word]))
            counts["closed"] += 1
            continue
        if word not in seen:
            seen.add(word)
            out.extend((chr(NEW), spell(word), chr(END)))
            counts["new"] += 1
        else:
            rank = cache.index(word)
            cache.pop(rank)
            if rank < HOT:
                out.append(chr(BASE + CLOSED + rank))
                counts["hot"] += 1
            elif rank < 256:
                out.extend((chr(WARM), chr(rank)))
                counts["warm"] += 1
            else:
                out.append(chr(FAR))
                while rank >= 128:
                    out.append(chr(128 + rank % 128))
                    rank //= 128
                out.append(chr(rank))
                counts["far"] += 1
        cache.insert(0, word)
    return "".join(out), counts


def learn(events):
    # Only direct and hot symbols are in this contiguous interval. All other
    # symbols (including every spelling and index byte) act as barriers.
    import numpy as np

    offset = BASE
    width = VOCAB - offset
    stream = chr(END).join(events)
    rules = []
    for code in range(FIRST, VOCAB):
        x = (
            np.frombuffer(stream.encode("utf-16le"), dtype="<u2").astype(np.int32)
            - offset
        )
        eligible = (x >= 0) & ((x < NEW - offset) | (x >= FIRST - offset))
        pairs = (x[:-1] * width + x[1:])[eligible[:-1] & eligible[1:]]
        freq = np.bincount(pairs, minlength=width * width)
        k = int(freq.argmax())
        require(freq[k] >= 2, "insufficient pairs")
        pair = symbol_string(offset + i for i in divmod(k, width))
        rules.append(pair)
        stream = stream.replace(pair, chr(code))
    return rules


def scramble(rules):
    src = sorted({ord(c) for p in rules for c in p if ord(c) < NEW})
    dst = src.copy()
    random.Random(2026).shuffle(dst)
    table = dict(zip(src, dst))
    return [p.translate(table) for p in rules]


def merge(stream, rules):
    for code, pair in enumerate(rules, FIRST):
        stream = stream.replace(pair, chr(code))
    return stream


def decode(stream, rules, closed, book, state=None):
    for i in reversed(range(len(rules))):
        stream = stream.replace(chr(FIRST + i), rules[i])
    seq = iter(map(ord, stream))
    cache, seen = ([], set()) if state is None else state
    out = bytearray()
    for token in seq:
        if BASE <= token < BASE + CLOSED:
            out.extend(closed[token - BASE])
            continue
        if token == NEW:
            value = bytearray()
            for part in seq:
                if part == END:
                    break
                require(part < BASE, "invalid spelling")
                value.extend(book[part])
            else:
                raise ValueError("unterminated spelling")
            word = bytes(value)
            require(
                word and word not in seen and word not in closed, "invalid new unit"
            )
            seen.add(word)
        else:
            if token == WARM:
                rank = next(seq, -1)
                require(HOT <= rank < 256, "invalid warm rank")
            elif token == FAR:
                rank = shift = 0
                while True:
                    part = next(seq, -1)
                    require(0 <= part < 256, "invalid far byte")
                    rank += (part % 128) << shift
                    require(rank < len(cache), "oversize rank")
                    if part < 128:
                        break
                    shift += 7
                    require(shift <= len(cache).bit_length(), "excess digits")
                require(rank >= 256 and part > 0, "invalid far rank")
            else:
                rank = token - BASE - CLOSED
                require(0 <= rank < HOT, "invalid control")
            require(rank < len(cache), "unknown rank")
            word = cache.pop(rank)
        cache.insert(0, word)
        out.extend(word)
    return bytes(out)


def bpb(nats, nbytes, documents):
    require(
        math.isfinite(nats) and nats >= 0 and nbytes > 0 and documents > 0,
        "bad accounting",
    )
    return (nats / math.log(2) + 64 * (1 + documents)) / nbytes


def byte_models(train):
    """Learn the large dictionary once. Keep its prefix for the base model."""
    import json
    from tokenizers import Tokenizer, models, trainers

    tok = Tokenizer(models.BPE())
    # Latin-1 is a bijection from bytes to scalar values. No text normalizer.
    trainer = trainers.BpeTrainer(
        vocab_size=LARGE,
        initial_alphabet=list(map(chr, range(256))),
        show_progress=False,
        min_frequency=2,
    )
    tok.train_from_iterator(
        (d[i : i + 512].decode("latin1") for d in train for i in range(0, len(d), 512)),
        trainer,
    )
    model = json.loads(tok.to_str())["model"]
    require(len(model["vocab"]) == LARGE, "small vocabulary")

    def prefix(size):
        return Tokenizer(
            models.BPE(
                {k: v for k, v in model["vocab"].items() if v < size},
                [tuple(p) for p in model["merges"][: size - 256]],
            )
        )

    base = prefix(BASE)
    book = [tok.id_to_token(i).encode("latin1") for i in range(LARGE)]
    require(book[:256] == [bytes([i]) for i in range(256)], "byte order")

    @lru_cache(maxsize=150000)
    def spell(word):
        return symbol_string(base.encode(word.decode("latin1")).ids)

    return prefix(2048), tok, book, spell


def chunks(doc, width):
    for start in range(0, len(doc), width):
        yield doc[start : start + width]


def events(doc, width, direct, spell, carry):
    state = ([], set()) if carry else None
    for raw in chunks(doc, width):
        yield encode(raw, direct, spell, state)
