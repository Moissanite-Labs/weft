"""Find test block boundaries from decoded bytes and the charged document headers."""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import (
    ARMS,
    BASE,
    CLOSED,
    END,
    FAR,
    FIRST,
    NEW,
    WARM,
    byte_models,
    decode,
    encode,
    learn,
    require,
    scramble,
    symbol_string,
    units,
)
from prepare import CACHE, CASES, REFERENCE, digest, load


def decode_document(tokens, width, arm, closed, book, pairs):
    """No block lengths or source byte count are passed to the reader."""
    state = ([], set())
    out = bytearray()
    boundaries = []
    start = 0
    expanded = {}
    for k, pair in enumerate(pairs, FIRST):
        expanded[chr(k)] = "".join(expanded.get(c, c) for c in pair)
    i = 0
    while i < len(tokens):
        token = ord(tokens[i])
        end = i + 1
        if arm < 2:
            value = book[token]
        else:
            if token == NEW:
                end = tokens.index(chr(END), end) + 1
            elif token == WARM:
                end += 1
            elif token == FAR:
                while ord(tokens[end]) >= 128:
                    end += 1
                end += 1
            event = tokens[i:end]
            value = decode(expanded.get(event, event), [], closed, book, state)
        out.extend(value)
        i = end
        start_byte = len(boundaries) * width
        require(len(out) <= start_byte + width, "event crossed a block")
        if len(out) == start_byte + width or i == len(tokens):
            boundaries.append(i - start)
            start = i
            if arm < 5:
                state = ([], set())
    return bytes(out), boundaries


def main():
    manifest = json.loads((CACHE / "manifest.json").read_text())
    for name in REFERENCE:
        train = load(name, "train")
        test = load(name, "test")
        counts = Counter(u for d in train for u in units(d))
        closed = sorted(counts, key=lambda u: (-counts[u], u))[:CLOSED]
        direct = {u: i + BASE for i, u in enumerate(closed)}
        _, _, book, spell = byte_models(train)
        rules = learn(encode(d, direct, spell)[0] for d in train)
        null = scramble(rules)
        for case, width in CASES.items():
            if case.split("_")[0] != name:
                continue
            meta = manifest[case]["splits"]["test"]
            for i, arm in enumerate(ARMS):
                pairs = ([], rules, null)[(i - 2) % 3] if i >= 2 else []
                with np.load(
                    CACHE / f"{case}_test_{i}.npz", allow_pickle=False
                ) as data:
                    seq, sizes = data["seq"], data["sizes"]
                require(digest(seq.tobytes()) == meta["arms"][arm]["sha256"], "stream")
                # The writer supplies only one 64 bit token count per document.
                block_counts = [(len(d) + width - 1) // width for d in test]
                headers = [
                    int(a.sum()) for a in np.split(sizes, np.cumsum(block_counts)[:-1])
                ]
                pos = 0
                recovered = []
                for count, doc in zip(headers, test, strict=True):
                    stream = symbol_string(seq[pos : pos + count].tolist())
                    pos += count
                    raw, offsets = decode_document(
                        stream, width, i, closed, book, pairs
                    )
                    require(raw == doc, "document mismatch")
                    recovered.extend(offsets)
                require(
                    pos == len(seq) and recovered == sizes.tolist(), "boundary mismatch"
                )
            print(
                case,
                len(test),
                "documents,",
                len(ARMS),
                "streams,",
                meta["blocks"],
                "boundaries each",
                flush=True,
            )


if __name__ == "__main__":
    main()
