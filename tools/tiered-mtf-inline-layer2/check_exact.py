"""Exhaust small documents, exercise tier boundaries and inject faults."""

import ast
import hashlib
import itertools
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from tiered import (
    ARMS,
    END_ID,
    FAR,
    FIRST,
    HOT,
    NEW,
    RESET,
    WARM,
    apply,
    bits_per_byte,
    decode,
    encode,
    pack,
    require,
    restore,
    shuffled,
)
from verify_results import check_fit

BOOK = {i: bytes([i]) for i in range(128)}
ALPHABET = [46]
RULES = [bytes([HOT, 0]), bytes([FIRST, HOT + 1]), bytes([HOT, HOT])]


def span(name):
    return (name if name != b"." else None, name)


def replay(names, expected):
    events, payloads, counts = encode([[span(x) for x in names]], ALPHABET)
    require(sum(counts.values()) == len(names) - names.count(b"."), "name count")
    # Independent oracle. Count distinct intervening names backwards.
    history = []
    for value, code in zip(names, events, strict=True):
        if value == b".":
            require(code == 0, "structural")
            continue
        if value in history:
            rank = len(set(history[len(history) - history[::-1].index(value) :]))
            want = HOT + rank if rank < 8 else WARM if rank < 256 else FAR
        else:
            want = NEW
        require(code == want, "rank")
        history.append(value)
    for rules, separate in [
        (RULES, True),
        (RULES, False),
        ([], False),
        (shuffled(RULES), False),
    ]:
        main, local = pack(apply(events, rules), payloads, separate)
        require(
            decode(main, local, rules, ALPHABET, BOOK, b"", separate) == [expected],
            "round trip",
        )
    return events, payloads


def reject(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return 1
    raise RuntimeError("planted fault accepted")


def faults():
    x = bytes([NEW, 120, END_ID])

    def unpack(main, tail=b"", rules=()):
        return decode(main, tail, rules, ALPHABET, BOOK, b"")

    bad = [
        (bytes([HOT]),),
        (x + x,),
        (x[:-1],),
        (x + bytes([RESET, HOT]),),
        (x + bytes([WARM, 0, 0]),),
        (x + bytes([WARM, 0, 8]),),
        (x + bytes([FAR, 16]),),
        (x, b"x"),
        (x, b"", [bytes([NEW, HOT])]),
        (x, b"", [bytes([FIRST, HOT])]),
    ]
    caught = sum(reject(unpack, *args) for args in bad)
    caught += reject(restore, b"\x7f", b"")
    caught += reject(restore, b"a", b"\xff")
    # 8 and 4 model bits, 64 length bits and two escaped bytes in 16 raw bytes.
    a = ARMS[2]
    meta = {
        "bytes": [0, 16],
        "splits": [{}, {"escapes": 2}],
        "arms": {a: {"targets": [0, 8], "fiber_targets": [0, 4]}},
    }
    row = {
        "arm": a,
        "main_scored": 8,
        "fiber_scored": 4,
        "scored_bytes": 16,
        "main_nats": 8 * math.log(2),
        "fiber_nats": 4 * math.log(2),
        "normalization_error": 0,
        "header_bits": 80,
        "bpb": 92 / 16,
    }
    require(
        bits_per_byte(row["main_nats"], row["fiber_nats"], 16, 2) == 92 / 16,
        "known total",
    )
    check_fit(row, meta)
    for fault in [
        {"fiber_nats": 0},
        {"main_scored": 7},
        {"fiber_scored": 3},
        {"scored_bytes": 12},
        {"header_bits": 64},
        {"bpb": (80 + 12 * math.log(2)) / 16},
        {"bpb": 12 / 16},
    ]:
        caught += reject(check_fit, row | fault, meta)
    return caught


def run():
    for path in ROOT.glob("*.py"):
        require(
            not any(
                isinstance(n, ast.Assert)
                for n in ast.walk(ast.parse(path.read_bytes()))
            ),
            path.name,
        )
    n = 0
    for size in range(9):
        for names in itertools.product((b"x", b"y", b"."), repeat=size):
            replay(names, b"".join(names))
            n += 1
    for rank, expected in [
        (7, b""),
        (8, b"\x00\x08"),
        (255, b"\x0f\x0f"),
        (256, b"\x00\x00\x11"),
        (4096, b"\x00\x00\x00\x11"),
    ]:
        seq = [f"v{i}".encode() for i in range(rank + 1)] + [b"v0", b"v0"]
        events, tails = replay(seq, b"".join(seq))
        require(
            events[-1] == HOT and (not expected or tails[-1] == expected),
            "tier boundary",
        )
    # Payload IDs can be numerically equal to controls and pair symbols.
    book = BOOK | {NEW: b"x", FIRST: b"y"}
    names = [(b"xy", bytes([NEW, FIRST])), (b"xy", bytes([NEW, FIRST]))]
    raw, tails, _ = encode([names, names], ALPHABET)
    require(raw == bytes([NEW, HOT, RESET, NEW, HOT]), "reset")
    require(
        decode(*pack(raw, tails), RULES, ALPHABET, book, b"") == [b"xyxy"] * 2,
        "opaque literals",
    )
    accented = ("é".encode(), b"\x7f\x7f")
    raw, tails, _ = encode([[accented, accented]], ALPHABET)
    require(
        decode(*pack(raw, tails), RULES, ALPHABET, BOOK, "éé".encode())
        == ["éé".encode()],
        "utf8",
    )
    print(
        f"{n} small documents x 4 modes, 5 rank boundaries, {faults()} planted faults caught"
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--parity"]:
        outputs = [
            subprocess.check_output([sys.executable, *flags, __file__])
            for flags in (["-I", "-B"], ["-I", "-O", "-B"], ["-I", "-B", "-W", "error"])
        ]
        require(len(set(outputs)) == 1, "interpreter drift")
        print(outputs[0].decode().strip(), hashlib.sha256(outputs[0]).hexdigest())
    else:
        run()
