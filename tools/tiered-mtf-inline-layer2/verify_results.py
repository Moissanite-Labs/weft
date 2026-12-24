"""Recompute totals, paired decisions and GPU telemetry with the standard library."""

import csv
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "STAGE1_VERDICT.json"
sys.path.insert(0, str(ROOT))
import itertools

from decisions import summarize
from tiered import ARMS, FIRST, NEW, SEEDS, require, shuffled


def close(a, b):
    require(math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-13), f"{a} differs from {b}")


def digest(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def check_meter(run):
    meter = run["telemetry"]
    path = "device_nvml.csv"
    require(
        path == meter["trace"] and digest(path) == meter["sha256"], "trace integrity"
    )
    with (ROOT / path).open() as stream:
        reader = csv.reader(stream)
        require(next(reader) == ["ns", "mW", "device_used_bytes"], "trace columns")
        trace = [tuple(map(int, row)) for row in reader]
    require(
        len(trace) == meter["samples"] >= 3 and min(p for _, p, _ in trace) > 0,
        "power sampling",
    )
    require(all(t > 0 and used > 0 for t, _, used in trace), "sample values")
    require(all(a[0] < b[0] for a, b in itertools.pairwise(trace)), "sample clock")
    seconds = (trace[-1][0] - trace[0][0]) * 1e-9
    joules = (
        sum((b[0] - a[0]) * (a[1] + b[1]) for a, b in itertools.pairwise(trace)) * 5e-13
    )
    close(seconds, meter["wall_seconds"])
    close(joules, meter["energy_j"])
    close(seconds * 1000 / meter["steps"], meter["wall_ms_per_step"])
    close(joules / meter["tokens"], meter["energy_j_per_tok"])
    close(meter["tokens"] / joules, meter["energy_tok_per_j"])
    close(joules / 3600, meter["energy_wh_run"])
    close(joules / seconds, meter["nvml_avg_power_w"])
    close(max(r[2] for r in trace) / 2**20, meter["sampled_device_peak_mib"])
    require(
        0 < run["peak_allocated_mib"] <= run["peak_reserved_mib"] < 6656
        and 0 < meter["sampled_device_peak_mib"] < 6656
        and run["exit_allocated_bytes"] == 0
        and 0 <= run["post_smi_mib"] < 50,
        "memory",
    )
    require(
        meter["steps"] == 120 * 320
        and meter["tokens"] == sum(r["train_tokens"] for r in run["runs"]),
        "work",
    )


def check_fit(r, meta):
    arm = r["arm"]
    details = meta["arms"][arm]
    size = meta["bytes"][1]
    require(
        r["scored_bytes"] == size
        and r["main_scored"] == details["targets"][1]
        and r["fiber_scored"] == details["fiber_targets"][1],
        "target coverage",
    )
    require(
        0 <= r["normalization_error"] < 1e-9
        and r["main_nats"] > 0
        and (r["fiber_nats"] > 0 if arm == ARMS[2] else r["fiber_nats"] == 0),
        "score",
    )
    side = 64 + 8 * meta["splits"][1]["escapes"]
    require(r["header_bits"] == side, "header")
    close(
        r["bpb"], (math.log2(math.e) * (r["main_nats"] + r["fiber_nats"]) + side) / size
    )


def check_data(name, meta):
    if name == "cpython":
        sizes, docs, escapes, l1 = (
            [4749597, 376726],
            [154, 20],
            [324, 4],
            [2987207, 233462],
        )
        hashes = [
            "377f643c8c1eed09591a6991ce0017b7e73a6accd5c33c3b6827bbbeeaf9ec1b",
            "f119becbb5de0f350bc964691bfc2e65f43a5ed0e78f4aa95e39bbb3a3360ad1",
        ]
    else:
        sizes, docs, escapes, l1 = (
            [3088590, 211538],
            [30000, 2048],
            [0, 0],
            [689530, 47302],
        )
        hashes = [
            "4fcfb0a609de545bc0e08dd0cd505c567fd200afbe84444067efba164c560255",
            "9a5ab80c3355efb67fd5af78aea0627fad5b2abcec703fda31fed0a6f7d96a8f",
        ]
    require(
        meta["raw_sha256"] == hashes
        and meta["bytes"] == sizes
        and meta["l1"] == l1
        and meta["framing_bits"] == 64
        and len(meta["splits"]) == 2,
        "corpus",
    )
    rules = [bytes(p) for p in meta["rules"]]
    require(
        0 < len(rules) <= 66
        and [list(p) for p in shuffled(rules)] == meta["null_rules"],
        "null",
    )
    for i, pair in enumerate(rules, FIRST):
        require(
            len(pair) == 2 and all(t < NEW or FIRST <= t < i for t in pair),
            "protected payload",
        )
    arms = meta["arms"]
    for a in ARMS:
        close(arms[a]["ratio"], arms[a]["targets"][1] / l1[1])
        if a != ARMS[2]:
            require(arms[a]["fiber_targets"] == [0, 0], "unexpected fiber")
        if a in ARMS[:2]:
            require(arms[a]["targets"] == l1, "control")
    for i, s in enumerate(meta["splits"]):
        require(
            s["documents"] == docs[i]
            and s["escapes"] == escapes[i]
            and s["roundtrips"] == dict.fromkeys(ARMS, docs[i]),
            "recovery",
        )
        c = s["counts"]
        close(s["hit_rate"], (c["hot"] + c.get("warm", 0)) / sum(c.values()))
        macro = arms[ARMS[2]]["targets"][i]
        close(s["macro_ratio"], macro / l1[i])
        require(
            s["macro_symbols"] == macro
            and macro + arms[ARMS[2]]["fiber_targets"][i]
            == arms[ARMS[4]]["targets"][i],
            "separation",
        )


def audit(row):
    require(
        row["guard_active"]
        and row["status"] == "complete"
        and "3080" in row["device"]
        and row["weights"] == 0
        and row["seeds"] == list(SEEDS),
        "run settings",
    )
    for field, path in [
        ("script", "benchmark.py"),
        ("runtime", "guarded_runtime.py"),
        ("prereg", "PROTOCOL.md"),
    ]:
        require(row[field + "_sha256"] == digest(path), path)
    require(
        row["sources"]
        == {p: digest(p) for p in ("tiered.py", "data.py", "decisions.py")},
        "sources",
    )
    check_meter(row)
    for name in ("grammar", "cpython"):
        check_data(name, row["corpora"][name])
    for r in row["runs"]:
        check_fit(r, row["corpora"][r["corpus"]])
        d = r["width"]
        arm = r["arm"]
        routed = arm == ARMS[1]
        probes = row["checks"][f"{d}_{r['corpus']}"][arm]
        require(all(x["prefix_error"] == 0 for x in probes), "causality")
        profile = {x["batch"]: x["flops"] for x in probes}
        if d == 64:
            schedule = {72 if routed else 59: 320}
            params, target = 171136, 2138088407040
        else:
            schedule = {36: 320} if routed else {30: 256, 29: 64}
            params, target = 1514656, 8774316195840
        require(
            profile.keys() == schedule.keys()
            and sum(profile[b] * n for b, n in schedule.items()) == target == r["flops"]
            and r["params"] == params
            and r["steps"] == 320,
            "budget",
        )
        require(
            r["train_tokens"]
            == 96 * sum(b * n for b, n in schedule.items()) * (1 + int(arm == ARMS[2])),
            "training samples",
        )
    for key, value in summarize(row).items():
        require(row[key] == value, key)


if __name__ == "__main__":
    result = json.loads(REPORT.read_text())
    record = sys.argv[1:] == ["--record-exit"]
    if record:
        result["post_smi_mib"] = int((ROOT / "post_mib.txt").read_text())
    audit(result)
    if record:
        tmp = REPORT.with_suffix(".tmp")
        tmp.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
        tmp.replace(REPORT)
    print("Verified 120 fits, 20 paired contrasts and device trace", result["gates"])
