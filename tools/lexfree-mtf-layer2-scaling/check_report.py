"""Each single edit must invalidate a previously valid measurement."""

import json
import sys
from copy import deepcopy
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_results import REPORT, verify


def main():
    original = json.loads(REPORT.read_text())
    verify(original)
    faults = [
        (("runs", 0, "scored_bytes"), 1),
        (("runs", 1, "header_bits"), 0),
        (("runs", 2, "doc_nats", 0), 0),
        (("runs", 3, "scored_tokens"), 1),
        (("runs", 4, "bpb"), 0),
        (("runs", 5, "params"), 1),
        (("runs", 6, "seed"), -1),
        (("runs", 7, "flops"), 0),
        (("groups", "wiki_1510", "savings", "L1_Flat_LargeVocab", "p"), 1),
        (("scaling", "cpython", "LexFree_MTF_L2", 0, "bpb"), 0),
        (
            (
                "corpora",
                "wiki",
                "splits",
                "validation",
                "arms",
                "LexFree_MTF_L2",
                "roundtrips",
            ),
            0,
        ),
        (("checks", "171_2", 0, "prefix_error"), 1),
        (("telemetry", "energy_j"), 0),
        (("exit_allocated_bytes",), 1),
        (("weights",), 1),
        (("gates", "persistence"), "unmeasured"),
    ]
    for path, bad in faults:
        row = deepcopy(original)
        node = row
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = bad
        try:
            verify(row)
        except ValueError:
            continue
        raise RuntimeError(f"undetected edit {path}")
    print(len(faults), "report mutations rejected.")


if __name__ == "__main__":
    main()
