"""Assemble a run, or recheck a saved verdict without a GPU."""

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from replay import evaluate

PARTS = ("splice", "bf16", "fp16")
VERDICT = "STAGE1_VERDICT.json"
POWER = "telemetry.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n")


def exact():
    result = subprocess.check_output(
        [sys.executable, "-I", "-B", str(ROOT / "verify_spec_splice_exact.py")]
    )
    data = json.loads(result)
    require(data["checks_passed"] == 6236, "rational check count")
    return dict(
        count=data["checks_passed"], stdout_sha256=hashlib.sha256(result).hexdigest()
    )


def power(parts):
    for key, r in parts.items():
        require(r["samples"] > 1 and r["wall_seconds"] > 0 and r["energy_j"] > 0, key)
        require(r["exit_allocated_bytes"] == 0 and 0 <= r["post_smi_mib"] < 50, key)
        require(0 < r["peak_allocated_mib"] <= r["peak_reserved_mib"] < 6656, key)
        require(0 < r["sampled_peak_mib"] < 6656, key)
        for a, b in (
            ("wall_seconds", "nvml_avg_power_w"),
            ("evaluated_tokens", "energy_j_per_tok"),
        ):
            require(math.isclose(r[a] * r[b], r["energy_j"]), key)
        require(math.isclose(r["energy_wh_run"] * 3600, r["energy_j"]), key)

    def total(key):
        return math.fsum(r[key] for r in parts.values())

    joules = total("energy_j")
    return dict(
        jobs=parts,
        energy_j=joules,
        energy_wh_run=joules / 3600,
        nvml_avg_power_w=joules / total("wall_seconds"),
        evaluated_tokens=total("evaluated_tokens"),
        energy_j_per_tok=joules / total("evaluated_tokens"),
        wall_seconds=total("wall_seconds"),
    )


def ranks(v):
    return [sum(x < y for x in v) + sum(x == y for x in v) / 2 for y in v]


def verify_paths(s):
    from statistics import correlation

    layers = s["layers"]
    require([r["index"] for r in layers] == list(range(24)), "layer count")

    def values(name):
        return [r[name] for r in layers]

    joint = [
        x + y for x, y in zip(ranks(values("floor")), ranks(values("skew_fraction")))
    ]
    for key, value in s["rho"].items():
        x = joint if key == "joint" else values(key)
        require(
            math.isclose(
                correlation(ranks(x), ranks(values("skip_kl"))), value, abs_tol=1e-12
            ),
            key,
        )
    for key, p in s["paths"].items():
        require(len(set(p)) == len(p) == 6 and 0 <= min(p) <= max(p) < 24, key)

    def objective(path, coupled):
        score = 0.0
        for j, i in enumerate(path):
            if j >= 2 and path[j - 2] == i - 2:
                return math.inf
            if coupled and j and path[j - 1] == i - 1:
                score += layers[i - 1]["pair_cost"] - layers[i - 1]["single_cost"]
            else:
                score += layers[i]["single_cost"]
        return score

    for key in ("coupled", "additive"):
        candidates = itertools.combinations(range(24), 6)
        best = min(objective(p, key == "coupled") for p in candidates)
        require(math.isclose(objective(s["paths"][key], key == "coupled"), best), key)


def assemble(data, receipt):
    for key in ("revision", "prompt_sha256", "gpu", "transformers", "torch", "python"):
        require(len({data[p][key] for p in PARTS}) == 1, key)
    for part in PARTS:
        require(receipt["jobs"][part]["evaluated_tokens"] == data[part]["tokens"], part)
    s = data["splice"]
    verify_paths(s)
    for size in ("4", "6"):
        b = s["blocks"][size]
        scores = b["scores"]
        metric = scores["metric"]["kl"]
        require(math.isclose(b["ratio"], scores["naive"]["kl"] / metric), size)
        require(
            b["passed"]
            == (
                b["ratio"] >= 2
                and metric < min(scores[k]["kl"] for k in ("random", "unwhitened"))
            ),
            size,
        )
    k1 = all(b["passed"] for b in s["blocks"].values())
    sched = s["schedules"]
    win = all(
        sched["coupled"]["kl"] < sched[k]["kl"]
        and sched["coupled"]["agreement"] > sched[k]["agreement"]
        for k in ("uniform", "uniform_naive", "additive")
    )
    k2 = win and s["rho"]["joint"] > 0.45
    require(
        k1 == s["K1"] and k2 == s["K2"] and win == s["schedule_win"], "skip verdicts"
    )
    credit = evaluate(s["acceptance"], s["timing"])
    for part in PARTS[1:]:
        r = data[part]
        require(r["tokens"] == 16384 and len(r["groups"]) == 8, part)
        for name in ("raw", "guarded"):
            require(sum(x[name] for x in r["groups"]) == r[name + "_identity"], name)
        require(r["replay_count"] / r["tokens"] == r["replay_rate"], "replay rate")
        require(
            r["K4"]
            == (
                r["guarded_identity"] == 64
                and not r["misses"]
                and r["replay_rate"] < 0.03
            ),
            part,
        )
        require(
            r["K5"]
            == (
                r["tv_pass"] == r["spread_pass"] == r["tokens"]
                and r["max_tv_excess"] <= 1e-12
            ),
            part,
        )
    gates = dict(
        K1=k1,
        K2=k2,
        K3=credit["K3"],
        K4=all(data[k]["K4"] for k in PARTS[1:]),
        K5=all(data[k]["K5"] for k in PARTS[1:]),
    )
    return dict(
        exact=exact(),
        runs=data,
        credit=credit,
        verdict={k: "PASS" if v else "FAIL" for k, v in gates.items()},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assemble", type=Path, metavar="RUN_DIRECTORY")
    args = parser.parse_args()
    if args.assemble:
        root = args.assemble
        jobs = {
            p: dict(
                read(root / (p + ".nvml.json")),
                post_smi_mib=int((root / (p + ".post")).read_text()),
            )
            for p in PARTS
        }
        receipt = power(jobs)
        report = assemble({p: read(root / (p + ".json")) for p in PARTS}, receipt)
        write(root / POWER, receipt)
        write(root / VERDICT, report)
    else:
        receipt = read(ROOT / POWER)
        require(receipt == power(receipt["jobs"]), "energy totals")
        report = read(ROOT / VERDICT)
        # JSON arrays also represent the controller parameter tuples.
        checked = assemble(report["runs"], receipt)
        require(
            report == json.loads(json.dumps(checked, allow_nan=False)),
            "verdict mismatch",
        )
    print(report["verdict"])
