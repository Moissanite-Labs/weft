"""Recompute the three decisions and check the GPU receipts, using only Python."""

import hashlib
import json
import math
import re
import sys
from pathlib import Path
from statistics import mean, median

HERE = Path(__file__).resolve().parent
LIMIT = int(6.5 * 2**30)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(folder, secondary=False):
    source = "controls.py" if secondary else "benchmark.py"
    filename = "controls.json" if secondary else "measurements.json"
    data = json.loads((folder / filename).read_text())
    require(
        data["source_sha256"]
        == hashlib.sha256((HERE / source).read_bytes()).hexdigest(),
        source,
    )
    post = re.fullmatch(
        r"post-run nvidia-smi (\d+) MiB\s*", (folder / "post_run.txt").read_text()
    )
    require(post and int(post[1]) < 50, "post-run memory")
    rows = json.loads((folder / "nvml.json").read_text())["samples"]
    receipt = data["nvml"]
    require(len(rows) == receipt["samples"] >= 2, "NVML count")
    require(all(b[0] > a[0] for a, b in zip(rows, rows[1:])), "NVML clock")
    seconds = rows[-1][0] - rows[0][0]
    joules = sum((b[0] - a[0]) * (a[1] + b[1]) / 2000 for a, b in zip(rows, rows[1:]))
    for key, value in [
        ("seconds", seconds),
        ("energy_j", joules),
        ("energy_wh_run", joules / 3600),
        ("nvml_avg_power_w", joules / seconds),
    ]:
        require(value > 0 and math.isclose(receipt[key], value), key)
    require(
        0 < max(r[2] for r in rows) == receipt["peak_used_bytes"] < LIMIT, "NVML memory"
    )
    require(
        data["allocated_exit_bytes"] == 0 and data["peak_reserved_bytes"] < LIMIT,
        "torch memory",
    )
    require(data["seeds"] == [17, 29, 43], "seeds")
    for key in ["square", "attention", "decoder"] + (
        [] if secondary else ["linear", "mlp", "qwen", "curl"]
    ):
        require(len(data[key]) == len(data["seeds"]), key)
    receipt.update(
        post_mib=int(post[1]), allocated_exit_bytes=data["allocated_exit_bytes"]
    )
    return data


def averages(rows, cols):
    return {
        name: {k: mean(row[name][k] for row in rows) for k in cols} for name in rows[0]
    }


def continual(rows, language):
    for row in rows:
        for item in row.values():
            a, b = item["a_before"], item["a_after"]
            diff = math.exp(b) - math.exp(a) if language else b - a
            require(math.isclose(item["forget"], diff), "forgetting")
            require(
                math.isclose(item["b_before"] - item["b_after"], item["b_gain"]), "gain"
            )
        for key in ["a_before", "b_before"]:
            require(len({item[key] for item in row.values()}) == 1, "shared checkpoint")
    avg = averages(
        rows,
        ["a_initial", "a_before", "a_after", "forget", "b_before", "b_after", "b_gain"],
    )
    bare, adam, post = avg["muon_bare"], avg["adamw_grad_proj"], avg["muon_post_proj"]
    for name in ("soca_muon_hard", "soca_muon_soft_one"):
        d = avg[name]
        # Signed negative changes indicate improvement. Avoid negative ratios.
        checks = dict(
            vs_bare=bare["forget"] > 0 and 3 * d["forget"] <= bare["forget"],
            vs_adam=adam["forget"] > 0 and 2 * d["forget"] <= adam["forget"],
            beats_post=d["b_after"] < post["b_after"],
            retains_90pct=bare["b_gain"] > 0 and d["b_gain"] >= 0.9 * bare["b_gain"],
        )
        d.update(
            checks=checks,
            passes=all(checks.values()),
            retained=d["b_gain"] / bare["b_gain"],
        )
    return avg


def loops(data, extra):
    result = {}
    curl = data["curl"]
    result["curl_means"] = {key: mean(x[key] for x in curl) for key in curl[0]}
    ok = all(x["split"] == 0 for x in curl)
    for kind in ["square", "attention"]:
        rows = data[kind]
        avg = averages(rows, ["mse4", "mse48"])
        controls = averages(extra[kind], ["mse4", "mse48"])
        for a, b in zip(rows, extra[kind], strict=True):
            for key in ("mse4", "mse48"):
                require(
                    math.isclose(
                        a["muon_bare"][key], b["muon_bare"][key], rel_tol=1e-5
                    ),
                    "bare replay",
                )
        for arm in ("hodge_muon_split", "hodge_muon_cayley"):
            d = avg[arm]
            d["min_improvement"] = min(
                r["muon_bare"]["mse48"] / r[arm]["mse48"] for r in rows
            )
            d["raw_leak_max"] = max(r[arm]["max_raw_channel_leak"] for r in rows)
            d["applied_leak_max"] = max(r[arm]["applied_leak"] for r in rows)
            ok &= d["min_improvement"] >= 10 and d["applied_leak_max"] == 0
        arm = "hodge_muon_cayley"
        d = avg[arm]
        for key in ("max_master_defect", "max_bf16_defect", "final_bf16_defect"):
            d[key] = max(r[arm][key] for r in rows)
        ok &= d["max_bf16_defect"] < 0.001 and all(
            r[arm]["determinant"] > 0 for r in rows
        )
        result[kind] = dict(arms=avg, controls=controls)
    result["passes"] = ok
    return result


def decoder(rows, controls):
    for row, c in zip(rows, controls, strict=True):
        require(len({r["initial_bpb"] for r in row.values()}) == 1, "initial BPB")
        require(
            math.isclose(c["val_bpb"], row["5M"]["val_bpb"], rel_tol=1e-5), "BPB replay"
        )
        cap = min(r["train_s"] for r in row.values())
        for r in row.values():
            trace = r["trace"]
            require([v["step"] for v in trace] == list(range(15, 181, 15)), "steps")
            require(
                r["val_bpb"] == trace[-1]["val_bpb"]
                and r["train_s"] == trace[-1]["train_s"],
                "endpoint",
            )
            require(
                r["at_budget"] == [v for v in trace if v["train_s"] <= cap][-1],
                "budget",
            )
            require(
                len(r["kernel_ms"]) == 8 and r["median_ms"] == median(r["kernel_ms"]),
                "timings",
            )
            require(
                len(r["sv_ranges"]) == 4 and all(len(v) == 12 for v in r["sv_ranges"]),
                "spectra",
            )
            require(r["spread"] == mean(sum(r["sv_ranges"], [])), "spread")
    avg = averages(rows, ["val_bpb", "spread", "median_ms", "train_s"])
    replay = averages([r["paired"] for r in controls], ["spread", "avg_min", "avg_max"])
    for name, d in avg.items():
        d.update(
            tighter=avg["5M"]["spread"] / d["spread"],
            time_ratio=d["median_ms"] / avg["5M"]["median_ms"],
            bpb_delta=d["val_bpb"] - avg["5M"]["val_bpb"],
            bpb_wins=sum(r[name]["val_bpb"] < r["5M"]["val_bpb"] for r in rows),
            budget_bpb=mean(r[name]["at_budget"]["val_bpb"] for r in rows),
            budget_steps=[r[name]["at_budget"]["step"] for r in rows],
            paired=replay[name],
        )
    checks = {}
    for arm, spread, limit in [("4M+1g5", 2.5, 1.03), ("4M+1H", 5, 1.15)]:
        checks[arm] = dict(
            spread=avg[arm]["tighter"] >= spread, time=avg[arm]["time_ratio"] <= limit
        )
    return dict(
        arms=avg, checks=checks, passes=all(all(m.values()) for m in checks.values())
    )


def score(main, secondary):
    data, extra = read(main), read(secondary, True)
    require(data["source_sha256"] == extra["benchmark_sha256"], "source mismatch")
    k1 = {
        kind: continual(data[kind], kind == "qwen")
        for kind in ("qwen", "linear", "mlp")
    }
    k1["passes"] = any(
        all(k1[k][arm]["passes"] for k in ("qwen", "linear", "mlp"))
        for arm in ("soca_muon_hard", "soca_muon_soft_one")
    )
    gates = dict(
        K1=k1, K2=loops(data, extra), K3=decoder(data["decoder"], extra["decoder"])
    )
    return dict(
        verdicts={k: "PASS" if v["passes"] else "FAIL" for k, v in gates.items()},
        seeds=data["seeds"],
        device=data["device"],
        primary=data["nvml"],
        controls=extra["nvml"],
        **gates,
    )


if __name__ == "__main__":
    print(json.dumps(score(*map(Path, sys.argv[1:])), indent=2, allow_nan=False))
