"""Positive boundary cases and deliberate faults. No GPU or dataset needed."""

import ast
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import (
    BASE,
    CLOSED,
    END,
    FAR,
    FIRST,
    HOT,
    NEW,
    VOCAB,
    WARM,
    bpb,
    decode,
    encode,
    events,
    merge,
    require,
    symbol_string,
    units,
)
from decisions import paired

BOOK = [bytes([i]) for i in range(256)] + [b"ab"] * 256
WORDS = [b" "] + [f"_closed{i}".encode() for i in range(1, CLOSED)]
DIRECT = {u: BASE + i for i, u in enumerate(WORDS)}
HOT0 = BASE + CLOSED


def spell(unit):
    return unit.decode("latin1")


def roundtrip(raw):
    require(b"".join(units(raw)) == raw, "segmentation")
    stream, c = encode(raw, DIRECT, spell)
    require(decode(stream, [], WORDS, BOOK) == raw, "replay")
    return stream, c


def isolation(leak=False):
    # Change every prefix position separately, keeping chunk offsets fixed.
    count = 0
    for w in (160, 320):
        prefix = (b"a " * (w // 2)) + (b"b " * (w // 2))
        target = b"a b a b " * (w // 8)
        rules = [symbol_string([BASE, HOT0])]

        def last(doc):
            e = list(events(doc, w, DIRECT, spell, leak))[-1][0]
            return e, merge(e, rules)

        expected = last(target)
        require(last(prefix + target) == expected, "cross-chunk leak")
        for i in range(len(prefix)):
            changed = prefix[:i] + bytes([prefix[i] ^ 255]) + prefix[i + 1 :]
            require(last(changed + target) == expected, "cross-chunk leak")
            count += 1
    return count


def main():
    for path in ROOT.glob("*.py"):
        require(
            not any(
                isinstance(n, ast.Assert) for n in ast.walk(ast.parse(path.read_text()))
            ),
            "removable check",
        )
    for raw in [
        b"",
        b"\x00\r\n\t   ",
        b"a.a",
        "Åβ3_词! e\u0301\n🙂🙂".encode(),
        bytes(range(256)),
    ]:
        roundtrip(raw)
    for k in (0, 7, 8, 255, 256, 1024):
        words = [str(i).encode() for i in range(k + 1)]
        raw = b" ".join(words + [words[0], words[0]])
        stream, c = roundtrip(raw)
        key = "hot" if k < HOT else "warm" if k < 256 else "far"
        require(c["new"] == k + 1 and c[key] == 1 + int(key == "hot"), "rank boundary")
        require(ord(stream[-1]) == HOT0, "move to front")
        require(roundtrip(raw)[0] == stream, "document reset")
    stream, _ = roundtrip(b"z z z")
    rules = [symbol_string([BASE, HOT0]), chr(FIRST) * 2]
    packed = merge(stream, rules)
    require(
        packed.endswith(chr(FIRST + 1))
        and decode(packed, rules, WORDS, BOOK) == b"z z z",
        "recursive pair",
    )
    require(bpb(10 * math.log(2), 2, 2) == 101, "header cost")
    require(math.isclose(paired([1, 2, 3])["p"], 0.07417990022744853), "three pairs")
    require(
        math.isclose(paired([1, 2, 3, 4, 5])["p"], 0.013235599563682695), "five pairs"
    )
    require(isolation() > 0, "isolation")
    try:
        isolation(True)
    except ValueError as exc:
        require(str(exc) == "cross-chunk leak", "fault cause")
    else:
        raise RuntimeError("undetected cross-chunk leak")
    once = [NEW, ord("z"), END]
    faults = {
        "new truncated": [NEW],
        "missing end": [NEW, 3],
        "empty spelling": [NEW, END],
        "nested spelling": [NEW, NEW, END],
        "unknown hot": [HOT0],
        "warm truncated": [WARM],
        "overlong warm": [WARM, 7],
        "warm overflow": [WARM, 256],
        "unknown warm": [WARM, 8],
        "far truncated": [FAR],
        "oversize digit": [FAR, 256],
        "far out of range": [FAR, 128, 2],
        "bare end": [END],
        "unexpanded merge": [FIRST],
        "unknown token": [VOCAB],
        "bare byte": [0],
        "closed spelling": [NEW, 32, END],
        "repeated new": once + once,
    }
    for label, ids in faults.items():
        try:
            decode(symbol_string(ids), [], WORDS, BOOK)
        except ValueError:
            continue
        raise RuntimeError("undetected " + label)
    print(
        "Codec boundaries, accounting and paired statistics passed.",
        len(faults) + 1,
        "faults rejected.",
    )


if __name__ == "__main__":
    main()
