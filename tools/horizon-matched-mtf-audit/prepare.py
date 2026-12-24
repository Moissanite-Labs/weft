"""Offline corpus checks, dictionary training, and exhaustive independent decoding."""

import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import tokenizers

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import (
    ARMS,
    BASE,
    CLOSED,
    byte_models,
    decode,
    encode,
    chunks,
    events,
    learn,
    merge,
    require,
    scramble,
    units,
)

SOURCE = Path("/usr/lib/python3.14")
SNAPSHOT = "b08601e04326c79dfdd32d625aee71d232d685c3"
WIKI = (
    Path.home()
    / ".cache/huggingface/hub/datasets--Salesforce--wikitext/snapshots"
    / SNAPSHOT
    / "wikitext-2-raw-v1"
)
REFERENCE = {
    "wiki": {
        "train": (
            600,
            "fc1dd2874bf42e945db9bd38e856ae18010f5c088e7446c706c5ba2f39310ee3",
        ),
        "validation": (
            60,
            "8ef749789ca0693435d20b3f81d5638c19edcebc5a68586dcf09bdf47ef9542f",
        ),
        "test": (
            60,
            "bbf94c53a05abe9ee670d3b6343608095822c85e26de37c70b24fc571964574a",
        ),
    },
    "cpython": {
        "train": (
            154,
            "377f643c8c1eed09591a6991ce0017b7e73a6accd5c33c3b6827bbbeeaf9ec1b",
        ),
        "test": (
            20,
            "f119becbb5de0f350bc964691bfc2e65f43a5ed0e78f4aa95e39bbb3a3360ad1",
        ),
    },
}
CACHE = ROOT / ".streams"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(name, split):
    if name == "wiki":
        rows = pq.read_table(WIKI / (split + "-00000-of-00001.parquet"))[
            "text"
        ].to_pylist()
        docs = []
        for i, line in enumerate(rows):
            if (
                line.startswith(" = ")
                and not line.startswith(" = = ")
                and line.endswith(" = \n")
                and 0 < i < len(rows) - 1
                and rows[i - 1] == rows[i + 1] == ""
            ):
                docs.append(bytearray())
            if line:
                docs[-1].extend(line.encode())
        docs = list(map(bytes, docs))
        require(b"".join(docs) == "".join(rows).encode(), "article segmentation")
        sep = b""
    else:
        folder = SOURCE if split == "train" else SOURCE / "email"
        docs = [f.read_bytes() for f in sorted(folder.glob("*.py"))]
        sep = b"\n"
    require(
        (len(docs), digest(sep.join(docs))) == REFERENCE[name][split], "split drift"
    )
    return docs


def array(stream):
    return np.frombuffer(stream.encode("utf-16le"), dtype="<u2")


CASES = {"wiki_256": 160, "cpython_256": 160, "wiki_512": 320}


def prepare(name):
    docs = {s: load(name, s) for s in REFERENCE[name]}
    train = docs["train"]
    print(name, "training dictionaries", flush=True)
    counts = Counter(u for d in train for u in units(d))
    closed = sorted(counts, key=lambda u: (-counts[u], u))[:CLOSED]
    direct = {u: i + BASE for i, u in enumerate(closed)}
    small, large, book, spell = byte_models(train)
    # One set of rules for both scopes, learned on original training documents.
    rules = learn(encode(d, direct, spell)[0] for d in train)
    null = scramble(rules)
    dictionary = digest(
        json.dumps(
            [[x.hex() for x in words] for words in (closed, book)] + [rules, null]
        ).encode()
    )
    result = {}
    for case, width in CASES.items():
        if case.split("_")[0] != name:
            continue
        limit = int(case.split("_")[1])
        result[case] = {
            "dictionary_sha256": dictionary,
            "width": width,
            "splits": {},
            "tokenizers": tokenizers.__version__,
        }
        for split, raw in docs.items():
            blocks = [b for doc in raw for b in chunks(doc, width)]
            numbers = [(len(d) + width - 1) // width for d in raw]
            meta = result[case]["splits"][split] = dict(
                reference_sha256=REFERENCE[name][split][1],
                raw_sha256=digest(b"".join(raw)),
                documents=len(raw),
                bytes=sum(map(len, raw)),
                doc_bytes=list(map(len, raw)),
                blocks=len(blocks),
                arms={},
            )

            def record(i, streams):
                sizes = np.array(list(map(len, streams)), dtype="<i4")
                seq = array("".join(streams))
                require(
                    len(sizes) == sum(numbers)
                    and 0 < sizes.min()
                    and sizes.max() <= limit,
                    f"{case} {split} block length {sizes.max()}",
                )
                meta["arms"][ARMS[i]] = dict(
                    tokens=len(seq),
                    roundtrips=len(raw),
                    max_tokens=int(sizes.max()),
                    sha256=digest(seq.tobytes()),
                    lengths_sha256=digest(sizes.tobytes()),
                )
                if split != "validation":
                    np.savez(CACHE / f"{case}_{split}_{i}.npz", seq=seq, sizes=sizes)

            for i, tok in enumerate((small, large)):
                streams = []
                for block in blocks:
                    ids = tok.encode(block.decode("latin1")).ids
                    require(b"".join(book[k] for k in ids) == block, "static bytes")
                    streams.append("".join(map(chr, ids)))
                record(i, streams)
            for carry, start in [(False, 2), (True, 5)]:
                streams = [[], [], []]
                stats = Counter()
                for doc in raw:
                    states = [([], set()) if carry else None for _ in streams]
                    for b, (e, c) in zip(
                        chunks(doc, width),
                        events(doc, width, direct, spell, carry),
                        strict=True,
                    ):
                        stats.update(c)
                        if not carry:
                            require(
                                e == encode(b, direct, spell)[0],
                                "cross-chunk dependency",
                            )
                        for j, table in enumerate(([], rules, null)):
                            packed = merge(e, table)
                            require(
                                decode(packed, table, closed, book, states[j]) == b,
                                "block replay",
                            )
                            streams[j].append(packed)
                meta["doc" if carry else "reset"] = dict(stats)
                for j, s in enumerate(streams):
                    record(start + j, s)
            print(
                case,
                split,
                len(blocks),
                [v["max_tokens"] for v in meta["arms"].values()],
                flush=True,
            )
    return result


if __name__ == "__main__":
    require(os.environ.get("HF_HUB_OFFLINE") == "1", "offline only")
    CACHE.mkdir(exist_ok=True)
    report = {}
    for name in REFERENCE:
        report.update(prepare(name))
    (CACHE / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
