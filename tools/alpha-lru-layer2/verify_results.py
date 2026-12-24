"""Rebuild or audit the benchmark report without importing torch or using a GPU."""

import csv
import hashlib
import json
import math
from pathlib import Path
from statistics import mean, stdev
import sys

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "STAGE1_VERDICT.json"
ARMS = (
    "l1_baseline",
    "l2_supersymbol",
    "l2_entropy_spike",
    "lhsq_anon_spatial",
    "alpha_lru_only",
    "alpha_lru_l2",
)
SEEDS = [17, 29, 43, 71, 101]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def close(a, b):
    require(math.isclose(a, b, rel_tol=1e-11, abs_tol=1e-13), f"{a} differs from {b}")


def digest(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def check_meter(run):
    meter = run["telemetry"]
    path = f"width_{run['width']}_nvml.csv"
    require(path == meter["trace"] and digest(path) == meter["sha256"], "trace integrity")
    with (ROOT / path).open() as stream:
        reader = csv.reader(stream)
        require(next(reader) == ["ns", "mW", "device_used_bytes"], "trace columns")
        trace = [tuple(map(int, row)) for row in reader]
    require(
        len(trace) == meter["samples"] >= 3 and min(p for _, p, _ in trace) > 0, "power sampling"
    )
    require(all(t > 0 and used > 0 for t, _, used in trace), "sample values")
    require(all(a[0] < b[0] for a, b in zip(trace, trace[1:])), "sample clock")
    seconds = (trace[-1][0] - trace[0][0]) * 1e-9
    joules = sum((b[0] - a[0]) * (a[1] + b[1]) for a, b in zip(trace, trace[1:])) * 5e-13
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
        meter["steps"] == 60 * 320
        and meter["tokens"] == sum(r["train_tokens"] for r in run["runs"]),
        "work",
    )


def probability(diffs):
    # Closed form for two tails with four degrees of freedom.
    if stdev(diffs) == 0:
        return float(mean(diffs) == 0)
    t = abs(mean(diffs)) * math.sqrt(5) / stdev(diffs)
    u = t / math.sqrt(4 + t * t)
    return (1 - u) ** 2 * (1 + u / 2)


def check_corpus(run, name, margin, params):
    primary = run["primary"][name]
    meta = run["corpora"][name]
    require(primary["margin"] == margin and meta["framing_bits"] == 64, "constants")
    require(
        meta["literal_bits"] == 8 * meta["test_escapes"] == (0 if name == "grammar" else 32),
        "escapes",
    )
    size = meta["bytes"][1]
    by_arm = {}
    alpha = meta["arms"][ARMS[-1]]
    trials = alpha["calibration"]
    best = min(trials, key=lambda t: (t["bits"], t["f"], t["k"]))
    require((alpha["f"], alpha["k"]) == (best["f"], best["k"]), "selection")
    for t in trials:
        close(t["bits"], t["macro_bits"] + t["miss_bits"])
    for field in ("closed", "k", "f", "misses", "hits", "reset", "calibration"):
        require(alpha[field] == meta["arms"][ARMS[4]][field], "pointer control")
    opened = alpha["hits"] + alpha["misses"]
    require(0 < opened <= meta["l1"][1], "open tokens")
    close(alpha["hit_rate"], alpha["hits"] / opened)
    close(alpha["miss_rate"], alpha["misses"] / opened)
    if name == "grammar":
        require(alpha["misses"] == 4096 and 6 * 2048 <= alpha["hits"] <= 12 * 2048, "bindings")
    else:
        require(
            meta["l1"] == [2987207, 233462]
            and meta["raw_sha256"][1]
            == "f119becbb5de0f350bc964691bfc2e65f43a5ed0e78f4aa95e39bbb3a3360ad1",
            "source split",
        )
    for arm in ARMS:
        rows = [r for r in run["runs"] if r["corpus"] == name and r["arm"] == arm]
        require([r["seed"] for r in rows] == SEEDS, "missing or duplicate fits")
        spatial = arm in ARMS[3:]
        probes = run["checks"][name][arm]
        require(all(p["prefix_error"] == 0 for p in probes), "causality")
        profile = {p["batch"]: p["flops"] for p in probes}
        routed = arm == ARMS[2]
        if run["width"] == 64:
            expected = 320 * profile[72 if routed else 59]
        else:
            expected = 320 * profile[36] if routed else 64 * (4 * profile[30] + profile[29])
        details = meta["arms"][arm]
        close(details["ratio"], details["test_targets"] / meta["l1"][1])
        for r in rows:
            require(
                r["steps"] == 320 and r["params"] == params and r["flops"] == expected, "compute"
            )
            require(
                r["scored_bytes"] == size
                and r["macro_scored"] == details["test_targets"]
                and r["local_scored"]
                == (alpha["misses"] if arm in ARMS[4:] else int(spatial) * meta["l1"][1])
                and r["header_bits"] == 64 + meta["literal_bits"],
                "missing targets",
            )
            require(
                r["normalization_error"] < 1e-9
                and (r["local_bits"] > 0 if spatial else r["local_bits"] == 0),
                "head",
            )
            close(r["macro_bpb"], r["macro_bits"] / size)
            close(r["fiber_bpb"], (r["local_bits"] + 64 + meta["literal_bits"]) / size)
            close(r["bpb"], r["macro_bpb"] + r["fiber_bpb"])
        for col in ("macro_bpb", "fiber_bpb", "bpb"):
            vals = [r[col] for r in rows]
            score = primary["scores"][arm][col]
            close(score["mean"], mean(vals))
            close(score["sd"], stdev(vals))
        by_arm[arm] = [r["bpb"] for r in rows]
    for seed in SEEDS:
        costs = [
            r["local_bits"]
            for r in run["runs"]
            if r["corpus"] == name and r["seed"] == seed and r["arm"] in ARMS[4:]
        ]
        close(*costs)
    passed = True
    for arm in ARMS[:-1]:
        diffs = [x - y for x, y in zip(by_arm[arm], by_arm[ARMS[-1]])]
        pair = primary["control_minus_full"][arm]
        require(pair["gains"] == diffs, "pairing")
        close(pair["mean"], mean(diffs))
        close(pair["sd"], stdev(diffs))
        p = probability(diffs)
        close(pair["p"], p)
        needed = arm in (ARMS[:4] if name == "grammar" else (ARMS[0], ARMS[1], ARMS[3]))
        require(needed == pair["required"], "gate scope")
        ok = mean(diffs) > 0 and mean(diffs) >= margin and p < 0.01
        require(pair["passed"] == ok, "comparison")
        if needed:
            passed &= ok
    require(primary["gate_b"] == passed, "corpus verdict")
    return passed


def audit(run, width, params):
    require(run["guard_active"] and run["status"] == "complete" and run["width"] == width, "guard")
    require(len(run["runs"]) == 60 and len({r["flops"] for r in run["runs"]}) == 1, "fit ledger")
    for field, path in [
        ("script", "benchmark.py"),
        ("codec", "verify_alpha_lru_exact_q.py"),
        ("runtime", "guarded_runtime.py"),
        ("prereg", "PROTOCOL.md"),
    ]:
        require(run[field + "_sha256"] == digest(path), path)
    check_meter(run)
    require("3080" in run["device"] and run["seeds"] == SEEDS, "device and seeds")
    flop_target = {64: 2138088407040, 208: 8774316195840}[width]
    require(all(r["flops"] == flop_target for r in run["runs"]), "compute target")
    c = run["corpora"]["cpython"]["arms"][ARMS[-1]]
    close(c["ratio"], run["gate_a"]["cpython_ratio"])
    close(c["hit_rate"], run["gate_a"]["cpython_hit_rate"])
    a = c["ratio"] <= 0.72 and c["hit_rate"] >= 0.5
    require(run["gate_a"]["passed"] == a, "gate A")
    b = check_corpus(run, "grammar", 0.05, params)
    b &= check_corpus(run, "cpython", 0, params)
    require(
        run["gate_b"] == b and run["verdict"] == ("PASS" if a and b else "FALSIFIED"), "verdict"
    )
    return a, b


def main(build):
    if build:
        runs = []
        for width in (64, 208):
            data = json.loads((ROOT / f"width_{width}.json").read_text())
            data["post_smi_mib"] = int((ROOT / f"post_{width}_mib.txt").read_text())
            runs.append(data)
    else:
        report = json.loads(REPORT.read_text())
        runs = report["budgets"]
    require(len(runs) == 2 and runs[0]["corpora"] == runs[1]["corpora"], "split or codec drift")
    a, b = audit(runs[0], 64, 171136)
    aa, bb = audit(runs[1], 208, 1514656)
    verdict = "PASS" if a and aa and b and bb else "FALSIFIED"
    expected = dict(verdict=verdict, gate_a=a and aa, gate_b=b and bb, budgets=runs)
    if build:
        REPORT.write_text(json.dumps(expected, indent=2, allow_nan=False) + "\n")
    else:
        require(report == expected, "overall verdict")
    print("Verified 120 fits, 20 paired tests and both NVML traces.", verdict)


if __name__ == "__main__":
    require(sys.argv[1:] in ([], ["--build"]), "usage: verify_results.py [--build]")
    main(bool(sys.argv[1:]))
