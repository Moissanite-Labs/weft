"""Check the full GPU receipt, recompute the decision for each seed and integrate the trace."""
import csv
import hashlib
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parent
ARMS = ("std_mha", "std_mha_prenorm", "kf_rev_attn", "hsa_ungated", "hsa_conservative", "hsa_gated")


def require(condition, label):
    if not condition:
        raise ValueError(label)


def digest(name):
    return hashlib.sha256((ROOT / name).read_bytes()).hexdigest()


def verify_regime(name, data):
    models = data["per_arm_runs"]
    require(set(models) == set(ARMS), "missing arms")
    expected_count = 17862 if name == "A" else 17990
    seeds = list(range(5))
    steps = tokens = 0
    for arm, runs in models.items():
        require([r["seed"] for r in runs] == seeds, "seed mismatch")
        for run in runs:
            require(run["arm"] == arm and run["n_params_attn"] == 16388
                    and run["n_params_total"] == expected_count, "parameter mismatch")
            require(run["steps"] == 1200, "update count")
            steps += run["steps"]
            tokens += run["tokens"]
            for key in (["mse", "dir_acc"] if name == "B" else ["mse"]):
                require(math.isfinite(run["ood_T48"][key]), "shift evaluation")
        for depth in ("T6", "T12", "T24", "T48"):
            for key, summary in data["summary"][arm]["by_depth"][depth].items():
                values = [r["eval_by_depth"][depth][key] for r in runs]
                require(all(map(math.isfinite, values)) and summary["n"] == 5, key)
                require(math.isclose(statistics.mean(values), summary["mean"]), key)
    require(steps == data["total_steps"] and tokens == data["total_tokens"], "totals")
    passed = 0
    for seed in seeds:
        results = {a: models[a][seed]["eval_by_depth"] for a in models}
        sharp = results["hsa_gated"]
        controls = [results[a]["T48"] for a in ARMS[:2]]
        ok = sharp["T48"]["mse"] < min(c["mse"] for c in controls)
        if name == "A":
            ok &= sharp["T48"]["mse"] < 2 * sharp["T6"]["mse"]
            ok &= results["kf_rev_attn"]["T48"]["kolm_3cycle_gap"] < 1e-6
        else:
            kf = results["kf_rev_attn"]["T24"]["dir_acc"]
            ok &= abs(kf - 0.5) < 0.12 and sharp["T24"]["dir_acc"] > kf + 0.2
            ok &= sharp["T48"]["dir_acc"] > max(c["dir_acc"] for c in controls)
        row = data["paired"][seed]
        require(row["seed"] == seed and ok == row["passed"] == all(row["checks"].values()), "seed verdict")
        passed += ok
    require(passed == data["verdict"]["paired_passes"], "pass count")
    require((passed == 5) == data["verdict"]["all_seeds_pass"], "all seeds")
    print(name, "PASS" if passed == 5 else "FAIL", f"{passed}/5 seeds")
    return steps, tokens


def main():
    run = json.loads((ROOT / "STAGE1_VERDICT.json").read_text())["hodge_attn_all_gpu"]
    require(run["script_sha256"] == digest("gpu_bench_hodge_attention.py"), "script hash")
    require(run["status"] == "complete" and run["pre_teardown_checkpoint"], "completion")
    require(run["exit_allocated_bytes"] == 0, "CUDA leak")
    counts = [verify_regime(k, run["regimes"][k]) for k in ("A", "B")]
    t = run["telemetry"]
    require(t["steps"] == sum(x for x, _ in counts) == 72000, "steps")
    require(t["tokens"] == sum(y for _, y in counts), "tokens")
    trace = "receipts/hodge_attn_all_gpu_nvml.csv"
    require(t["trace"] == trace and digest(trace) == t["sha256"], "trace hash")
    with (ROOT / trace).open() as f:
        rows = csv.reader(f)
        require(next(rows) == ["ns", "mW", "device_used_bytes"], "header")
        samples = [tuple(map(int, row)) for row in rows]
    require(len(samples) == t["samples"] >= 2, "sample count")
    require(all(w > 0 and mem > 0 for _, w, mem in samples), "empty reading")
    intervals = list(zip(samples, samples[1:]))
    require(all(a[0] < b[0] for a,b in intervals), "time order")
    sec = (samples[-1][0] - samples[0][0]) / 1e9
    joules = math.fsum((b[0]-a[0]) / 1e9 * (a[1]+b[1]) / 2000 for a,b in intervals)
    peak = max(m for _,_,m in samples) / 2**20
    for key, value in dict(energy_j=joules, wall_seconds=sec, nvml_avg_power_w=joules/sec,
                           energy_j_per_step=joules/t["steps"], energy_wh_run=joules/3600,
                           sampled_device_peak_mib=peak).items():
        require(math.isclose(value, t[key], rel_tol=1e-10), key)
    require(max(peak, run["peak_allocated_mib"], run["peak_reserved_mib"]) < 6656, "VRAM")
    print(f"Verified {len(samples)} samples, {joules:.4f} J, peak {peak:.2f} MiB")


if __name__ == "__main__":
    main()
