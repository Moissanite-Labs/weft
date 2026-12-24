"""Recompute scores, decisions and metering from the committed evidence."""

import copy
import hashlib
import json
import math
import sys
from itertools import pairwise
from pathlib import Path

from scipy.stats import ttest_rel

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import ARMS, bpb, require
from decisions import CONTRASTS, GROUPS, budget, shape, summarize
from prepare import CASES, REFERENCE


def sha(name):
    return hashlib.sha256((ROOT / name).read_bytes()).hexdigest()


def validate(row):
    require(
        row["status"] == "complete"
        and row["guard_active"] is True
        and row["weights"] == 0,
        "guard",
    )
    require(
        row["exit_allocated_bytes"] == 0
        and 0 <= int((ROOT / "post_mib.txt").read_text()) < 50,
        "cleanup",
    )
    require(row["isolation"] == 960, "prefix test")
    require(
        sha("PROTOCOL.md") == row["prereg_sha256"]
        and sha("benchmark.py") == row["script_sha256"]
        and sha("guarded_runtime.py") == row["runtime_sha256"],
        "source drift",
    )
    for name in ("prepare.py", "decisions.py", "codec.py", "check_codecs.py"):
        require(sha(name) == row["sources"][name], "source changed")
    require(row["corpora"].keys() == GROUPS.keys(), "groups")
    manifest = ROOT / ".streams" / "manifest.json"
    if manifest.exists():
        require(
            row["corpora"] == json.loads(manifest.read_text()), "local stream metadata"
        )
    expected = {}
    for case, meta in row["corpora"].items():
        name, length = case.split("_")
        w = CASES[case]
        require(
            w == meta["width"] and meta["splits"].keys() == REFERENCE[name].keys(),
            "width or splits",
        )
        for split, s in meta["splits"].items():
            require(
                (s["documents"], s["reference_sha256"]) == REFERENCE[name][split],
                "corpus",
            )
            sizes = s["doc_bytes"]
            require(
                len(sizes) == s["documents"]
                and sum(sizes) == s["bytes"]
                and min(sizes) > 0
                and sum((x + w - 1) // w for x in sizes) == s["blocks"],
                "blocks",
            )
            require(set(s["arms"]) == set(ARMS), "streams")
            for a in s["arms"].values():
                require(
                    a["roundtrips"] == len(sizes)
                    and 0 < a["max_tokens"] <= int(length),
                    "replay",
                )
        for i in range(3):
            dims = shape(case, i)
            expected[f"{length}_{dims[-1]}"] = {"prefix_error": 0, "shape": list(dims)}
    require(row["checks"] == expected, "causality")
    paired_ids = {}
    for r in row["runs"]:
        case = r["case"]
        s = row["corpora"][case]["splits"]["test"]
        key = case, r["seed"]
        require(
            paired_ids.setdefault(key, r["sample_sha256"]) == r["sample_sha256"],
            "block sampling",
        )
        plan = budget(case, ARMS.index(r["arm"]))
        require(
            all(r[k] == v for k, v in plan.items())
            and 0 < r["train_tokens"] <= r["train_positions"],
            "budget",
        )
        require(
            r["scored_tokens"] == s["arms"][r["arm"]]["tokens"]
            and r["scored_bytes"] == s["bytes"]
            and r["header_bits"] == 64 * (1 + s["documents"]),
            "accounting",
        )
        losses = r["doc_nats"]
        require(
            len(losses) == s["documents"]
            and min(losses) >= 0
            and r["bpb"] == bpb(math.fsum(losses), s["bytes"], len(losses)),
            "score",
        )
    for k, value in summarize(row).items():
        require(row[k] == value, "decision " + k)


def meter(row):
    m = row["telemetry"]
    require(sha("device_nvml.csv") == m["sha256"], "trace")
    lines = (ROOT / "device_nvml.csv").read_text().splitlines()
    points = [tuple(map(int, line.split(","))) for line in lines[1:]]
    require(
        len(points) == m["samples"] >= 3
        and all(a[0] < b[0] for a, b in pairwise(points))
        and min(p[1] for p in points) > 0,
        "samples",
    )
    joules = sum((b[0] - a[0]) * (a[1] + b[1]) for a, b in pairwise(points)) * 5e-13
    seconds = (points[-1][0] - points[0][0]) * 1e-9
    require(
        m["energy_j"] == joules
        and m["wall_seconds"] == seconds
        and m["nvml_avg_power_w"] == joules / seconds
        and m["energy_wh_run"] == joules / 3600
        and m["tokens"] == sum(r["train_tokens"] for r in row["runs"])
        and m["steps"] == sum(r["steps"] for r in row["runs"]),
        "meter",
    )
    require(
        max(p[2] for p in points) / 2**20 == m["sampled_device_peak_mib"] < 6144
        and row["peak_allocated_mib"] <= row["peak_reserved_mib"] < 6144,
        "memory",
    )


def main():
    row = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())
    validate(row)
    meter(row)
    for case, group in row["groups"].items():
        by_arm = {
            a: [r["bpb"] for r in row["runs"] if r["case"] == case and r["arm"] == a]
            for a in ARMS
        }
        for key, stat in group["tests"].items():
            left, right = CONTRASTS[key]
            result = ttest_rel(by_arm[ARMS[left]], by_arm[ARMS[right]])
            require(math.isclose(stat["p"], result.pvalue, rel_tol=1e-10), "paired p")
    faults = [
        ("guard_active", False),
        ("weights", 1),
        ("exit_allocated_bytes", 1),
        ("isolation", 0),
        ("runs", row["runs"][:-1]),
        ("checks", {}),
        ("groups", {}),
        ("gates", {}),
        ("runs", 0, "params", 1),
        ("runs", 0, "seed", 0),
        ("runs", 0, "header_bits", 0),
        ("runs", 1, "sample_sha256", "other"),
        ("runs", 0, "bpb", 0),
        ("runs", 0, "scored_tokens", 0),
        ("runs", 0, "scored_bytes", 0),
        ("runs", 0, "doc_nats", 0, -1),
        ("corpora", "wiki_256", "splits", "test", "arms", ARMS[3], "max_tokens", 257),
    ]
    for *path, key, value in faults:
        changed = copy.deepcopy(row)
        item = changed
        for part in path:
            item = item[part]
        item[key] = value
        try:
            validate(changed)
        except ValueError:
            continue
        raise RuntimeError(f"accepted {path} {key}")
    print(
        len(row["runs"]),
        "fits verified.",
        len(faults),
        "report faults rejected.",
        row["gates"],
    )


if __name__ == "__main__":
    main()
