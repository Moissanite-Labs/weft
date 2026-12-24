"""Fixed reference split, controls and corpus-wide byte replay."""

import hashlib
import io
import keyword
import tokenize
from pathlib import Path

import numpy as np

from tiered import (
    ARMS,
    BOS,
    FIRST,
    HOT,
    NEW,
    RAW,
    apply,
    decode,
    encode,
    pack,
    restore,
    shuffled,
)
from tiered import require as check

V = 256
SOURCE = Path("/usr/lib/python3.14")
CORPORA = ("grammar", "cpython")


def merge(raw, pairs):
    # A single simultaneous BPE round. Greedy leftmost match, deterministic inverse.
    buf = bytearray()
    i = 0
    while i < len(raw):
        code = pairs.get(raw[i : i + 2])
        if code is None:
            buf.append(raw[i])
            i += 1
        else:
            buf.append(code)
            i += 2
    return bytes(buf)


def surprise_matrix(freq):
    # Add-1 conditional surprise on the train L1 stream. Zero-count contexts
    # (BOS) back off to the add-1 unigram. Train-only, causal, deterministic.
    row, col, total = freq.sum(1), freq.sum(0), freq.sum()
    cond = (freq + 1) / (row[:, None] + V)
    cond[row == 0] = (col + 1) / (total + V)
    return -np.log2(cond)


SYNTAX = (
    b"def pair(",
    b", ",
    b"):\n    if ",
    b" < ",
    b":\n        return ",
    b"\n    return ",
    b" + ",
    b" - ",
    b" * ",
    b"\n\n",
)
NAMES = tuple(f"v{i:02d}".encode() for i in range(64))


def grammar(n, seed):
    import random

    rng = random.Random(seed)
    ids = []
    for _ in range(n):
        x, y = rng.sample(range(len(SYNTAX), len(SYNTAX) + len(NAMES)), 2)
        ids.extend([0, x, 1, y, 2, x, 3, y])
        uses = [x] * rng.randint(2, 5) + [y] * rng.randint(2, 5)
        rng.shuffle(uses)
        split = rng.randint(2, len(uses) - 2)
        for start, expr in [(4, uses[:split]), (5, uses[split:])]:
            ids.extend([start, expr[0]])
            for v in expr[1:]:
                ids.extend([rng.randrange(6, 9), v])
        ids.append(9)
    return np.array(ids, dtype=np.int32)


def expand(ids, book):
    return b"".join(book[int(k)] for k in ids)


def corpus(name):
    if name == "grammar":
        import re

        book = dict(enumerate(SYNTAX + NAMES))
        streams = (grammar(30000, 2026), grammar(2048, 2027))
        raw = [expand(a, book) for a in streams]
        inv = {v: k for k, v in book.items()}
        lexer = re.compile(b"|".join(map(re.escape, inv)))
        for a, b in zip(raw, streams):
            check(
                np.array_equal([inv[x] for x in lexer.findall(a)], b), "grammar lexer"
            )
        return streams, book, raw, raw, None

    folders = (SOURCE, SOURCE / "email")
    files = [sorted(p.glob("*.py")) for p in folders]
    check(set(files[0]).isdisjoint(files[1]), "split leakage")
    raw = [b"\n".join(p.read_bytes() for p in group) for group in files]
    check(
        [hashlib.sha256(r).hexdigest() for r in raw]
        == [
            "377f643c8c1eed09591a6991ce0017b7e73a6accd5c33c3b6827bbbeeaf9ec1b",
            "f119becbb5de0f350bc964691bfc2e65f43a5ed0e78f4aa95e39bbb3a3360ad1",
        ],
        "raw CPython split drift",
    )
    projected = [r.translate(bytes(min(127, i) for i in range(V))) for r in raw]
    check(
        [hashlib.sha256(r).hexdigest() for r in projected]
        == [
            "a44f429993746efbc806344a2a686a7f927c92b073eea299972cc294c9d64b23",
            "0f8f3c28f95662992f362a0bb72346650461eaee75a6ff3606dc2d55fdf4a8af",
        ],
        "CPython split drift",
    )
    ids = np.frombuffer(projected[0], np.uint8).astype(np.int32)
    counts = np.bincount(ids[:-1] * V + ids[1:], minlength=V * V)
    pairs = {
        int(k).to_bytes(2, "big"): 128 + i
        for i, k in enumerate(np.argsort(-counts, kind="stable")[:127])
    }
    book = {k: bytes([k]) for k in range(128)} | {v: k for k, v in pairs.items()}
    streams = [
        np.frombuffer(merge(r, pairs), np.uint8).astype(np.int32) for r in projected
    ]
    return streams, book, raw, projected, pairs


def source_spans(doc, pairs):
    text = doc.decode("utf8")
    offsets = [0]
    for line in io.StringIO(text):
        offsets.append(offsets[-1] + len(line))
    projection = bytes(min(i, 127) for i in range(256))

    def tokens(s):
        return merge(s.encode("utf8").translate(projection), pairs)

    pos = 0
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.NAME or keyword.iskeyword(tok.string):
            continue
        start = offsets[tok.start[0] - 1] + tok.start[1]
        end = offsets[tok.end[0] - 1] + tok.end[1]
        check(start >= pos and text[start:end] == tok.string, "name offset")
        yield None, tokens(text[pos:start])
        yield tok.string.encode("utf8"), tokens(tok.string)
        pos = end
    yield None, tokens(text[pos:])


def documents(name, split, stream, book, pairs):
    if name == "cpython":
        folder = SOURCE if split == 0 else SOURCE / "email"
        docs = [f.read_bytes() for f in sorted(folder.glob("*.py"))]
        return docs, (source_spans(doc, pairs) for doc in docs)
    functions = bytes(stream.astype(np.uint8)).split(b"\x09")
    check(functions.pop() == b"", "grammar end")
    functions = [x + b"\x09" for x in functions]

    def spans(func):
        for t in func:
            yield (book[t] if t >= 10 else None), bytes([t])

    return [expand(x, book) for x in functions], (spans(x) for x in functions)


def learn(train):
    rules = []
    for i in range(FIRST, BOS):
        x = np.frombuffer(train, np.uint8).astype(np.int32)
        counts = np.bincount(x[:-1] * V + x[1:], minlength=V * V).reshape(V, V)
        counts[NEW:FIRST, :] = 0
        counts[:, NEW:FIRST] = 0
        best = int(counts.argmax())
        if counts.flat[best] < 2:
            break
        pair = best.to_bytes(2, "big")
        rules.append(pair)
        train = train.replace(pair, bytes([i]))
    return rules


def data(name):
    streams, book, raw, projected, pairs = corpus(name)
    train, test = streams
    freq = np.bincount(train[:-1] * V + train[1:], minlength=V * V).reshape(V, V)
    alphabet = [
        int(x)
        for x in np.argsort(-np.bincount(train), kind="stable")[:HOT]
        if x in book
    ]
    meta = {
        "raw_sha256": [hashlib.sha256(r).hexdigest() for r in raw],
        "bytes": list(map(len, raw)),
        "l1": list(map(len, streams)),
        "alphabet": alphabet,
        "framing_bits": 64,
        "splits": [],
        "arms": {},
    }
    bundles = {a: ([], [] if a == ARMS[2] else None) for a in ARMS}
    for i, s in enumerate(streams):
        docs, spans = documents(name, i, s, book, pairs)
        sep = b"\n" if name == "cpython" else b""
        check(sep.join(docs) == raw[i], "document framing")
        escapes = bytes(b for b in raw[i] if b >= 127)
        check(expand(s, book) == projected[i], "layer one")
        flat = restore(projected[i], escapes)
        check(flat == raw[i], "flat bytes")
        offset = 0
        for doc in docs:
            check(flat[offset : offset + len(doc)] == doc, "flat document")
            offset += len(doc) + len(sep)
        events, payloads, counts = encode(spans, alphabet)
        if i == 0:
            rules = learn(events)
            meta["rules"] = [list(p) for p in rules]
            meta["null_rules"] = [list(p) for p in shuffled(rules)]
        main = apply(events, rules)
        split = {
            "documents": len(docs),
            "escapes": len(escapes),
            "counts": dict(counts),
            "hit_rate": (counts["hot"] + counts["warm"]) / sum(counts.values()),
            "macro_symbols": len(main) + main.count(RAW),
            "macro_ratio": (len(main) + main.count(RAW)) / len(s),
            "roundtrips": {},
        }
        meta["splits"].append(split)
        for j, a in enumerate(ARMS):
            seq, fiber = bundles[a]
            if j < 2:
                seq.append(s)
            else:
                table = [] if j == 3 else shuffled(rules) if j == 5 else rules
                skeleton = main if j in (2, 4) else apply(events, table)
                x, y = pack(skeleton, payloads, j == 2)
                check(
                    decode(x, y, table, alphabet, book, escapes, j == 2) == docs,
                    "roundtrip " + a,
                )
                seq.append(np.frombuffer(x, np.uint8))
                if j == 2:
                    fiber.append(np.frombuffer(y, np.uint8))
            split["roundtrips"][a] = len(docs)
    for a, (seq, fiber) in bundles.items():
        meta["arms"][a] = {
            "targets": list(map(len, seq)),
            "fiber_targets": list(map(len, fiber)) if fiber else [0, 0],
            "ratio": len(seq[1]) / len(test),
        }
        check(all(int(x.max()) < BOS for x in seq + (fiber or [])), "reserved code")
    return meta, bundles, surprise_matrix(freq)
