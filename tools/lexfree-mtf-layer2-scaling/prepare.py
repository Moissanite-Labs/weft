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


def prepare(name):
    docs = {s: load(name, s) for s in REFERENCE[name]}
    train = docs["train"]
    print(name, "training dictionaries", flush=True)
    counts = Counter(u for d in train for u in units(d))
    closed = sorted(counts, key=lambda u: (-counts[u], u))[:CLOSED]
    direct = {u: i + BASE for i, u in enumerate(closed)}
    base, large, book, spell = byte_models(train)
    result = {"splits": {}, "tokenizers": tokenizers.__version__}
    for split, raw in docs.items():
        print(name, split, "encoding", flush=True)
        events, stats = zip(*(encode(d, direct, spell) for d in raw))
        if split == "train":
            rules = learn(events)
            null = scramble(rules)
            result["dictionary_sha256"] = digest(
                json.dumps(
                    [[x.hex() for x in words] for words in (closed, book)]
                    + [rules, null]
                ).encode()
            )
        total = sum(stats, Counter())
        opened = total.total() - total["closed"]
        meta = result["splits"][split] = {
            "reference_sha256": REFERENCE[name][split][1],
            "raw_sha256": digest(b"".join(raw)),
            "documents": len(raw),
            "bytes": sum(map(len, raw)),
            "counts": dict(total),
            "hit_rate": (total["hot"] + total["warm"]) / opened,
            "arms": {},
        }
        if split == "test":
            meta["by_document"] = [dict(bytes=len(d), **c) for d, c in zip(raw, stats)]
        for i, arm in enumerate(ARMS):
            if i == 2:
                meta["arms"][arm] = dict(meta["arms"][ARMS[0]])
                continue
            arrays = []
            for d, e in zip(raw, events):
                if i < 2:
                    x = np.array(
                        (base, large)[i].encode(d.decode("latin1")).ids, dtype="<u2"
                    )
                    restored = b"".join(book[k] for k in x.tolist())
                else:
                    table = ([], rules, null)[i - 3]
                    packed = merge(e, table)
                    restored = decode(packed, table, closed, book)
                    x = array(packed)
                require(restored == d, "byte mismatch " + arm)
                arrays.append(x)
            sizes = list(map(len, arrays))
            seq = np.concatenate(arrays)
            meta["arms"][arm] = {
                "tokens": len(seq),
                "roundtrips": len(raw),
                "ratio_to_base": len(seq)
                / meta["arms"].get(ARMS[0], {"tokens": len(seq)})["tokens"],
                "sha256": digest(seq.tobytes()),
                "lengths_sha256": digest(json.dumps(sizes).encode()),
            }
            if split != "validation":
                np.savez(CACHE / f"{name}_{split}_{i}.npz", seq=seq, sizes=sizes)
        print(
            split,
            meta["hit_rate"],
            [v["tokens"] for v in meta["arms"].values()],
            flush=True,
        )
    return result


if __name__ == "__main__":
    require(os.environ.get("HF_HUB_OFFLINE") == "1", "offline only")
    CACHE.mkdir(exist_ok=True)
    report = {name: prepare(name) for name in REFERENCE}
    (CACHE / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
