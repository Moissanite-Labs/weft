"""Deterministic CPU-only unit and oracle tests for chunked causal ridge."""

import json
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ridge import (
    CHUNK,
    GAMMA,
    LAMBDA,
    explicit_oracle,
    half_life,
    multi_scale_decay,
    streaming_ridge,
)

HERE = Path(__file__).resolve().parent


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sample(n, d, dv, seed=17):
    rng = random.Random(seed)
    q = [[rng.gauss(0, 1) / 3 for _ in range(d)] for _ in range(n)]
    k = [[rng.gauss(0, 1) / 3 for _ in range(d)] for _ in range(n)]
    v = [[rng.gauss(0, 1) / 3 for _ in range(dv)] for _ in range(n)]
    return q, k, v


def max_abs(a, b):
    return max(
        abs(x - y)
        for row_a, row_b in zip(a, b, strict=True)
        for x, y in zip(row_a, row_b, strict=True)
    )


def check_oracle():
    q, k, v = sample(512, 4, 3)
    for gamma in GAMMA:
        ref = explicit_oracle(q, k, v, gamma, CHUNK, LAMBDA)
        got = streaming_ridge(q, k, v, gamma, CHUNK, LAMBDA)
        err = max_abs(got, ref)
        check(err < 1e-10, ("oracle mismatch", gamma, err))
        check(all(x == 0.0 for row in got[:CHUNK] for x in row), "first chunk")
        check(all(x == 0.0 for row in got[-CHUNK:] for x in row), "last chunk")
    check(multi_scale_decay(3) == list(GAMMA), "multi-scale decay")
    for gamma, expect in zip(GAMMA, (64.0, 248.7, 2173.3), strict=True):
        check(abs(half_life(gamma, CHUNK) - expect) < 1.0, ("half-life", gamma))
    return 3


def check_prefix_causality():
    q, k, v = sample(512, 4, 3)
    base = streaming_ridge(q, k, v, GAMMA[2], CHUNK, LAMBDA)
    count = 0
    for p in (0, 1, 127, 128, 129, 257, 400, 511):
        k2 = [row.copy() for row in k]
        v2 = [row.copy() for row in v]
        for i in range(p, len(q)):
            k2[i] = [x + 1.0 for x in k2[i]]
            v2[i] = [x + 2.0 for x in v2[i]]
        got = streaming_ridge(q, k2, v2, GAMMA[2], CHUNK, LAMBDA)
        check(base[:p] == got[:p], ("prefix changed", p))
        count += 1
    return count


def check_planted_faults():
    q, k, v = sample(512, 4, 3)
    ref = streaming_ridge(q, k, v, GAMMA[2], CHUNK, LAMBDA)
    fused = streaming_ridge(q, k, v, 0.98, CHUNK, LAMBDA)
    wrong_reg = streaming_ridge(q, k, v, GAMMA[2], CHUNK, 1.0)
    # Inclusive current-chunk read: perturb the last write chunk, which a
    # strictly preceding-chunk boundary mixer must ignore.
    k2 = [row.copy() for row in k]
    v2 = [row.copy() for row in v]
    for i in range(len(q) - CHUNK, len(q)):
        k2[i] = [x + 1.0 for x in k2[i]]
        v2[i] = [x + 2.0 for x in v2[i]]
    inclusive = streaming_ridge(q, k2, v2, GAMMA[2], CHUNK, LAMBDA)
    check(max_abs(ref, inclusive) == 0.0, "current chunk leaked")
    for label, err in (("flattened", max_abs(ref, fused)), ("regularizer", max_abs(ref, wrong_reg))):
        check(err > 1e-5, ("undetected fault", label, err))
    outputs = [streaming_ridge(q, k, v, g, CHUNK, LAMBDA) for g in GAMMA]
    for i in range(len(outputs)):
        for j in range(i + 1, len(outputs)):
            check(max_abs(outputs[i], outputs[j]) > 1e-5, "decay scales identical")
    return 2


def check_receipts():
    r = json.loads((HERE / "receipts.json").read_text())
    b = r["benchmarks"]
    check(r["weights"] == 0 and r["chunk_size"] == CHUNK, "receipt constants")
    check(r["decay_gammas"] == list(GAMMA), "receipt gammas")
    p = b["pure_ridge_with_decay"]
    check(math.isclose(p["mean_bpb"], sum(p["per_seed_bpb"]) / 3, abs_tol=1e-12), "mean bpb")
    check(math.isclose(p["delta_vs_baseline_bpb"], p["mean_bpb"] - p["baseline_bpb"], abs_tol=1e-12), "delta")
    check(p["seeds_clearing_target"] == sum(x <= p["target_bpb"] for x in p["per_seed_bpb"]), "seed count")
    check(p["result"] == "PASS" and p["delta_vs_baseline_bpb"] < 0, "pure ridge verdict")
    h = b["hybrid_language_model"]
    check(h["result"] == "FAIL" and h["seeds_meeting_both_targets"] == 1, "hybrid verdict")
    check(math.isclose(h["mean_gain_bpb"], h["window_mean_bpb"] - h["hybrid_mean_bpb"], abs_tol=1e-12), "gain")
    rec = b["correlated_identifier_recall"]
    check(rec["result"] == "PASS" and rec["hybrid"] > 0.99, "recall verdict")
    check(rec["window"] < 0.01 and rec["state_space_baseline"] < 0.01 and rec["hybrid_shuffled_definitions"] < 0.01, "recall controls")
    lat = b["mixer_latency"]
    ms = lat["median_ms"]
    check(lat["result"] == "FAIL" and lat["ratio_vs_optimized_attention"] > lat["target_ratio_vs_optimized_attention"], "latency verdict")
    check(math.isclose(lat["ratio_vs_optimized_attention"], ms["mixed_precision_boundary"] / ms["optimized_attention"], abs_tol=1e-12), "latency ratio")
    check(math.isclose(lat["speedup_vs_full_ridge"], ms["full_ridge"] / ms["chunk_boundary_ridge"], abs_tol=1e-12), "chunk speedup")
    check(math.isclose(lat["speedup_vs_state_space_baseline"], ms["state_space_baseline"] / ms["chunk_boundary_ridge"], abs_tol=1e-12), "baseline speedup")
    check(sum(v["result"] == "PASS" for v in b.values()) == 2, "documented outcome count")
    check(r["overall"].startswith("FAIL (2 of 4"), "formal verdict honesty")
    return len(b)


if __name__ == "__main__":
    n_oracle = check_oracle()
    n_prefix = check_prefix_causality()
    n_faults = check_planted_faults()
    n_receipts = check_receipts()
    print(
        f"fast_weights: oracle={n_oracle} prefix={n_prefix} faults={n_faults} "
        f"receipts={n_receipts} PASS"
    )
