"""Reproduce the three exact outputs and exercise template pair merges."""

import ast
import hashlib
import subprocess
import sys
from collections import Counter
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from verify_alpha_lru_exact_q import encode, require

SCRIPT = ROOT / "verify_alpha_lru_exact_q.py"
EXPECTED = "697fbee0bbc0d721db5bee91a9469471f01aa75f73edc8736bbe7d17b640be56"


def one_symbol(template):
    """Learn pairs within repeated fixed scopes, never across boundaries."""
    original = bytes(template)
    seq = original
    pieces = {i: bytes([i]) for i in seq}
    while len(seq) > 1:
        counts = Counter(zip(seq, seq[1:]))
        pair = min(counts, key=lambda p: (-counts[p], p))
        code = max(pieces) + 1
        pieces[code] = pieces[pair[0]] + pieces[pair[1]]
        seq = seq.replace(bytes(pair), bytes([code]))
    require(pieces[seq[0]] == original, "template expansion")


def check_templates():
    for r in (2, 6, 8, 10, 12):
        for k in (2, 4, 8, 16, 32, 64):
            events = [k, k] + [1] * r
            one_symbol(events)
            one_symbol([0] * (r + 2))
            for x, y in permutations(range(k), 2):
                seq = [x, y] * (1 + r // 2)
                require(encode(seq, (), 2) == ([2, 2] + events[2:], [x, y]), "two slots suffice")
    # A working set of three can have many hits even at capacity two.
    _, tail = encode([0, 1] * 100 + [2], (), 2)
    require(len(tail) == 3, "noncyclic counterexample")


def main():
    for node in ast.walk(ast.parse(SCRIPT.read_text())):
        require(not isinstance(node, (ast.Assert, ast.Div)), "assert or true division")
        if isinstance(node, ast.Constant):
            require(type(node.value) in (str, int, type(None), bool), "noninteger constant")
    for flags in (["-I", "-B"], ["-I", "-O", "-B"], ["-I", "-B", "-W", "error"]):
        result = subprocess.run(
            [sys.executable, *flags, str(SCRIPT)], capture_output=True, check=True
        )
        require(
            not result.stderr and hashlib.sha256(result.stdout).hexdigest() == EXPECTED, "output"
        )
    check_templates()
    print("Three modes and template merges verified.", EXPECTED)


if __name__ == "__main__":
    main()
