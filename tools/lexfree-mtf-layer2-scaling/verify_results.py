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

from decisions import T, STEPS, blocks, cost, shape, summarize
from codec import ARMS, require


def close(a, b):
    require(math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-13), f"{a} differs from {b}")


def digest(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def check_meter(run, fits, path, post_mib):
    meter = run["telemetry"]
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
        and 0 <= post_mib < 50,
        "memory",
    )
    require(
        meter["steps"] == len(fits) * STEPS
        and meter["tokens"] == sum(r["train_tokens"] for r in fits),
        "work",
    )


def equal(x, y):
    if isinstance(x, dict):
        require(x.keys() == y.keys(), "summary keys")
        for key, value in x.items():
            equal(value, y[key])
    elif isinstance(x, list):
        for a, b in zip(x, y, strict=True):
            equal(a, b)
    elif isinstance(x, float):
        close(x, y)
    else:
        require(x == y, "summary mismatch")


def check_data(corpora):
    expected = {
        "wiki": {
            "train": (600, 10914845),
            "validation": (60, 1144248),
            "test": (60, 1287656),
        },
        "cpython": {"train": (154, 4749444), "test": (20, 376707)},
    }
    require(corpora.keys() == expected.keys(), "datasets")
    for name, parts in expected.items():
        meta = corpora[name]["splits"]
        require(meta.keys() == parts.keys(), "split names")
        for split, pair in parts.items():
            s = meta[split]
            require((s["documents"], s["bytes"]) == pair, "coverage")
            counts = s["counts"]
            close(
                s["hit_rate"],
                (counts["hot"] + counts["warm"])
                / (sum(counts.values()) - counts["closed"]),
            )
            require(s["arms"][ARMS[0]] == s["arms"][ARMS[2]], "entropy stream")
            for arm in ARMS:
                a = s["arms"][arm]
                require(a["roundtrips"] == pair[0] and a["tokens"] > 0, "replay")
                close(a["ratio_to_base"], a["tokens"] / s["arms"][ARMS[0]]["tokens"])
            if split == "test":
                require(len(s["by_document"]) == pair[0], "article count")
                for key, total in dict(counts, bytes=s["bytes"]).items():
                    require(
                        sum(doc.get(key, 0) for doc in s["by_document"]) == total,
                        "article totals",
                    )


def check_fit(r, row):
    s = row["corpora"][r["corpus"]]["splits"]["test"]
    require(
        r["scored_bytes"] == s["bytes"]
        and r["scored_tokens"] == s["arms"][r["arm"]]["tokens"],
        "test coverage",
    )
    require(
        len(r["doc_nats"]) == s["documents"]
        and all(math.isfinite(n) and n >= 0 for n in r["doc_nats"]),
        "loss",
    )
    header = 64 * (1 + s["documents"])
    require(r["header_bits"] == header, "framing")
    close(
        r["bpb"], (math.log2(math.e) * math.fsum(r["doc_nats"]) + header) / s["bytes"]
    )
    scale, i = r["scale"], ARMS.index(r["arm"])
    d, f, v = shape(scale, i)
    params = d * (v + 1 + T) + 4 * (4 * d * d + 2 * d * f + 4 * d) + 2 * d
    count = blocks(scale, i)
    require(
        r["params"] == params
        and r["steps"] == STEPS
        and r["train_tokens"] == count * T,
        "size",
    )
    require(
        r["flops"] == cost(scale, i) * count
        and abs(r["flops"] - cost(scale, 0) * blocks(scale, 0)) <= cost(scale, i) / 2,
        "compute",
    )
    checks = row["checks"][f"{scale}_{i}"]
    require(
        {c["batch"] for c in checks} == {count // STEPS, math.ceil(count / STEPS)},
        "batch shapes",
    )
    for c in checks:
        require(
            c["prefix_error"] == 0 and c["flops"] == c["batch"] * cost(scale, i),
            "model audit",
        )
    require(
        r["train_seconds"] > 0
        and len(r["objective_by_40_steps"]) == 8
        and all(math.isfinite(x) and x > 0 for x in r["objective_by_40_steps"]),
        "training",
    )


def verify(row):
    require(
        row["status"] == "complete" and row["weights"] == 0 and row["guard_active"],
        "runtime",
    )
    for path, key in (
        ("benchmark.py", "script_sha256"),
        ("guarded_runtime.py", "runtime_sha256"),
        ("PROTOCOL.md", "prereg_sha256"),
    ):
        require(digest(path) == row[key], "source changed " + path)
    for file in ("codec.py", "prepare.py", "decisions.py"):
        require(digest(file) == row["sources"][file], "input changed " + file)
    check_data(row["corpora"])
    for r in row["runs"]:
        check_fit(r, row)
    for key, expected in summarize(row).items():
        equal(expected, row[key])
    fits = row["runs"]
    if "initial" in row:
        first = row["initial"]
        require(
            first["checks"] == row["checks"]
            and first["retained"] == "cpython"
            and first["discarded"] == "wiki",
            "rerun scope",
        )
        require(
            all(
                first["sources"][f] == row["sources"][f]
                for f in ("codec.py", "decisions.py")
            ),
            "rerun design",
        )
        check_meter(first, fits, "initial_nvml.csv", first["post_smi_mib"])
        fits = [r for r in fits if r["corpus"] == "wiki"]
        require(len(fits) == 72, "replacement count")
    check_meter(row, fits, "device_nvml.csv", int((ROOT / "post_mib.txt").read_text()))


if __name__ == "__main__":
    result = json.loads(REPORT.read_text())
    verify(result)
    print(len(result["runs"]), "fits verified.", result["gates"], "WEIGHTS=0")
