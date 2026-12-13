#!/usr/bin/env python3
"""Exact rational/integer oracle for the MoE router-pinning leverage bound.

Pure stdlib (copy, fractions.Fraction, hashlib, json, os, sys). Zero bare asserts.
By default runs read-only and verifies that existing certificate.json matches
the generated canonical JSON byte-for-byte (pass --write to regenerate it),
independently checks both SHA-256 integrity and all algebraic/routing claims
from raw task inputs, and rejects 80 forged certificates across 10 tamper
classes (72 re-signed deep semantic mutants + 8 hash-integrity mutants) with
zero false accepts.
Stdout is byte-identical under `python3 -I -B`, `-I -O -B`, and `-I -B -W error`.
"""
import copy
import hashlib
import json
import os
import sys
from fractions import Fraction

EXPERTS = 256
TOPK = 8
TASKS = 64
P_R = 256 * 2048                       # 524288 router parameters
P_E = 256 * 3 * 2048 * 768             # 1207959552 expert parameters
B_R = 16                               # BF16 router pin
B_E = 3                                # coarse expert quantization
Q_PIN = 64                             # pinned router grid (eps_r = 32)
Q_UNI = 65536                          # uniform coarse router grid (eps_u = 32768)
EPS_E = Fraction(1, 256)               # 3-bit expert relative error bound
W_NUM = [512, 256, 128, 64, 32, 16, 8, 4]
W_DEN = 1020
M_MASK = (1 << 64) - 1
LCG_A = 6364136223846793005
LCG_C = 1442695040888963407


class LCG:
    def __init__(self, seed):
        self.s = seed & M_MASK

    def next(self):
        self.s = (LCG_A * self.s + LCG_C) & M_MASK
        return self.s >> 33


def is_exact_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def build_task(t):
    rng = LCG(0x9E3779B97F4A7C15 ^ (t * 0x100000001B3))
    base = Q_UNI * (t + 1)
    heavy = [128 + ((t * 8 + r) % 128) for r in range(8)]
    decoy = list(range(8))
    jitter = [rng.next() % 64 for _ in range(16)]
    scores = [base - Q_UNI - 4096 - 16 * i for i in range(EXPERTS)]
    for r in range(8):
        scores[heavy[r]] = base + 15360 - 1024 * r + jitter[r]
    for r in range(8):
        scores[decoy[r]] = base + 15360 - 1024 * (8 + r) + jitter[8 + r]
    dnum = [(rng.next() % 3) - 1 for _ in range(EXPERTS)]
    return {"scores": scores, "dnum": dnum, "heavy": heavy}


def quantize(scores, q):
    half = q // 2
    return [((s + half) // q) * q for s in scores]


def topk(qscores, k):
    order = sorted(range(len(qscores)), key=lambda i: (-qscores[i], i))
    return order[:k]


def l1_error(true_active, quant_active, dnum, w_num, w_den, eps_den, n_experts):
    true_coef = [Fraction(0)] * n_experts
    quant_coef = [Fraction(0)] * n_experts
    for r, i in enumerate(true_active):
        true_coef[i] = Fraction(w_num[r], w_den)
    for r, i in enumerate(quant_active):
        quant_coef[i] = Fraction(w_num[r], w_den) * (1 + Fraction(dnum[i], eps_den))
    err = Fraction(0)
    for i in range(n_experts):
        err += abs(quant_coef[i] - true_coef[i])
    return err


def boundary_gap(scores, k):
    order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
    return scores[order[k - 1]] - scores[order[k]]


def analyze_task(task):
    scores = task["scores"]
    dnum = task["dnum"]
    true_active = topk(scores, TOPK)
    gap = boundary_gap(scores, TOPK)
    pin_q = quantize(scores, Q_PIN)
    uni_q = quantize(scores, Q_UNI)
    pin_active = topk(pin_q, TOPK)
    uni_active = topk(uni_q, TOPK)
    pin_swaps = len(set(true_active) - set(pin_active))
    uni_swaps = len(set(true_active) - set(uni_active))
    pin_l1 = l1_error(true_active, pin_active, dnum, W_NUM, W_DEN, EPS_E.denominator, EXPERTS)
    uni_l1 = l1_error(true_active, uni_active, dnum, W_NUM, W_DEN, EPS_E.denominator, EXPERTS)
    return {
        "gap": gap,
        "pin_swaps": pin_swaps,
        "uni_swaps": uni_swaps,
        "pin_l1": pin_l1,
        "uni_l1": uni_l1,
    }


def overhead_fraction():
    return Fraction((B_R - B_E) * P_R, P_R + P_E)


def beff_fraction():
    return Fraction(P_R * B_R + P_E * B_E, P_R + P_E)


def canonical_payload(cert):
    body = {k: cert[k] for k in ("version", "params", "tasks", "claims")}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def payload_hash(cert):
    return hashlib.sha256(canonical_payload(cert)).hexdigest()


def build_certificate():
    tasks = [build_task(t) for t in range(TASKS)]
    analyses = [analyze_task(tk) for tk in tasks]
    uni_swaps = sum(a["uni_swaps"] for a in analyses)
    pin_swaps = sum(a["pin_swaps"] for a in analyses)
    worst_uni = max(a["uni_l1"] for a in analyses)
    worst_pin = max(a["pin_l1"] for a in analyses)
    cliff = worst_uni / worst_pin
    ov = overhead_fraction()
    beff = beff_fraction()
    s0 = (1 << 54) + 1
    s1 = (1 << 54) + 2
    winner_exact = 1 if s1 > s0 else 0
    f0, f1 = float(s0), float(s1)
    winner_f64 = 1 if f1 > f0 else 0
    cert = {
        "version": 1,
        "params": {
            "experts": EXPERTS, "topk": TOPK, "tasks": TASKS,
            "P_r": P_R, "P_e": P_E, "b_r": B_R, "b_e": B_E,
            "Q_pin": Q_PIN, "Q_uni": Q_UNI,
            "eps_e": [EPS_E.numerator, EPS_E.denominator],
            "w_num": list(W_NUM), "w_den": W_DEN,
        },
        "tasks": [
            {"scores": tk["scores"], "dnum": tk["dnum"], "heavy": tk["heavy"]}
            for tk in tasks
        ],
        "claims": {
            "overhead": [ov.numerator, ov.denominator],
            "b_eff": [beff.numerator, beff.denominator],
            "overhead_lt_1_100": ov < Fraction(1, 100),
            "uniform_swaps": uni_swaps,
            "pinned_swaps": pin_swaps,
            "worst_uniform_l1": [worst_uni.numerator, worst_uni.denominator],
            "worst_pinned_l1": [worst_pin.numerator, worst_pin.denominator],
            "cliff_ratio": [cliff.numerator, cliff.denominator],
            "cliff_ge_50": cliff >= 50,
            "f64_s0": s0, "f64_s1": s1,
            "winner_exact": winner_exact, "winner_f64": winner_f64,
            "per_task": [
                {"gap": a["gap"], "uni_swaps": a["uni_swaps"],
                 "pin_swaps": a["pin_swaps"],
                 "uni_l1": [a["uni_l1"].numerator, a["uni_l1"].denominator],
                 "pin_l1": [a["pin_l1"].numerator, a["pin_l1"].denominator]}
                for a in analyses
            ],
        },
    }
    cert["sha256"] = payload_hash(cert)
    return cert


def parse_frac(pair):
    if (not isinstance(pair, list) or len(pair) != 2
            or not is_exact_int(pair[0]) or not is_exact_int(pair[1])
            or pair[1] <= 0):
        return None
    return Fraction(pair[0], pair[1])


def verify_hash(cert):
    if not isinstance(cert, dict):
        return ["not a dict"]
    digest = cert.get("sha256")
    if not isinstance(digest, str) or len(digest) != 64:
        return ["hash format"]
    try:
        expected = payload_hash(cert)
    except (KeyError, TypeError):
        return ["hash payload missing"]
    if digest != expected:
        return ["hash mismatch"]
    return []


def verify_semantics(cert):
    """Independently recompute all algebraic, routing, and f64 claims from inputs."""
    fails = []

    def chk(cond, msg):
        if not cond:
            fails.append(msg)

    if not isinstance(cert, dict):
        return ["missing structure"]
    if cert.get("version") != 1:
        return ["bad version"]
    p = cert.get("params")
    c = cert.get("claims")
    tasks = cert.get("tasks")
    if not isinstance(p, dict) or not isinstance(c, dict) or not isinstance(tasks, list):
        return ["missing structure"]

    int_fields = ("experts", "topk", "tasks", "P_r", "P_e", "b_r", "b_e", "Q_pin", "Q_uni", "w_den")
    for k in int_fields:
        if not is_exact_int(p.get(k)):
            return ["bad param type %s" % k]

    n_experts = p["experts"]
    topk_k = p["topk"]
    n_tasks = p["tasks"]
    p_r = p["P_r"]
    p_e = p["P_e"]
    b_r = p["b_r"]
    b_e = p["b_e"]
    q_pin = p["Q_pin"]
    q_uni = p["Q_uni"]
    w_den = p["w_den"]
    w_num = p.get("w_num")
    eps_pair = p.get("eps_e")
    eps_e = parse_frac(eps_pair)

    chk(n_experts == EXPERTS and topk_k == TOPK and n_tasks > 0, "bad shape params")
    chk(len(tasks) == n_tasks, "task count")
    chk(p_r > 0 and p_e > 0 and b_e > 0 and b_r >= b_e, "bit-budget domain")
    chk(q_pin > 0 and q_pin % 2 == 0 and q_uni > 0 and q_uni % 2 == 0, "grid parity")
    chk(eps_e is not None and eps_e > 0, "eps_e positive")
    chk(isinstance(w_num, list) and len(w_num) == topk_k
        and all(is_exact_int(w) and w > 0 for w in w_num)
        and w_den > 0 and sum(w_num) == w_den, "simplex weights")
    if fails:
        return fails

    ov = Fraction((b_r - b_e) * p_r, p_r + p_e)
    beff = Fraction(p_r * b_r + p_e * b_e, p_r + p_e)
    c_ov = parse_frac(c.get("overhead"))
    c_beff = parse_frac(c.get("b_eff"))
    chk(c_ov == ov, "overhead value")
    chk(c_beff == beff, "b_eff value")
    chk(isinstance(c.get("overhead_lt_1_100"), bool)
        and c["overhead_lt_1_100"] == (ov < Fraction(1, 100)), "overhead bound flag")
    chk(ov < Fraction(1, 100), "overhead < 1/100")
    chk(b_e <= beff <= b_r, "b_eff convexity")

    per_task = c.get("per_task")
    chk(isinstance(per_task, list) and len(per_task) == n_tasks, "per_task length")
    if not isinstance(per_task, list) or len(per_task) != n_tasks:
        return fails

    eps_num = eps_pair[0]
    eps_den = eps_pair[1]
    uni_total = 0
    pin_total = 0
    worst_uni = Fraction(0)
    worst_pin = Fraction(0)
    for t, tk in enumerate(tasks):
        if not isinstance(tk, dict):
            fails.append("task dict %d" % t)
            continue
        scores = tk.get("scores")
        dnum = tk.get("dnum")
        if (not isinstance(scores, list) or not isinstance(dnum, list)
                or len(scores) != n_experts or len(dnum) != n_experts):
            fails.append("task shape %d" % t)
            continue
        if not all(is_exact_int(s) for s in scores) or not all(is_exact_int(d) for d in dnum):
            fails.append("task int types %d" % t)
            continue
        chk(all(-eps_num <= d <= eps_num for d in dnum), "dnum range %d" % t)
        true_active = topk(scores, topk_k)
        gap = boundary_gap(scores, topk_k)
        pin_q = quantize(scores, q_pin)
        uni_q = quantize(scores, q_uni)
        chk(all(abs(pin_q[i] - scores[i]) <= q_pin // 2 for i in range(n_experts)),
            "pin residual %d" % t)
        chk(all(abs(uni_q[i] - scores[i]) <= q_uni // 2 for i in range(n_experts)),
            "uni residual %d" % t)
        pin_active = topk(pin_q, topk_k)
        uni_active = topk(uni_q, topk_k)
        pin_swaps = len(set(true_active) - set(pin_active))
        uni_swaps = len(set(true_active) - set(uni_active))
        pin_l1 = l1_error(true_active, pin_active, dnum, w_num, w_den, eps_den, n_experts)
        uni_l1 = l1_error(true_active, uni_active, dnum, w_num, w_den, eps_den, n_experts)
        chk(2 * (q_pin // 2) < gap, "pin margin %d" % t)
        chk(2 * (q_uni // 2) >= gap, "uni margin breach %d" % t)
        chk(pin_swaps == 0, "pin swaps %d" % t)
        chk(pin_l1 <= eps_e, "pin l1 bound %d" % t)
        pt = per_task[t]
        if not isinstance(pt, dict):
            fails.append("per_task dict %d" % t)
            continue
        chk(pt.get("gap") == gap, "gap claim %d" % t)
        chk(pt.get("uni_swaps") == uni_swaps, "uni swaps claim %d" % t)
        chk(pt.get("pin_swaps") == pin_swaps, "pin swaps claim %d" % t)
        chk(parse_frac(pt.get("uni_l1")) == uni_l1, "uni l1 claim %d" % t)
        chk(parse_frac(pt.get("pin_l1")) == pin_l1, "pin l1 claim %d" % t)
        uni_total += uni_swaps
        pin_total += pin_swaps
        if uni_l1 > worst_uni:
            worst_uni = uni_l1
        if pin_l1 > worst_pin:
            worst_pin = pin_l1

    chk(c.get("uniform_swaps") == uni_total, "uniform swaps total")
    chk(c.get("pinned_swaps") == pin_total, "pinned swaps total")
    chk(uni_total >= (n_tasks * topk_k) // 2, "uniform swaps lower bound")
    chk(pin_total == 0, "pinned 0 swaps")
    chk(parse_frac(c.get("worst_uniform_l1")) == worst_uni, "worst uniform l1")
    chk(parse_frac(c.get("worst_pinned_l1")) == worst_pin, "worst pinned l1")
    chk(worst_pin > 0, "worst pinned positive")
    cliff = worst_uni / worst_pin if worst_pin > 0 else Fraction(0)
    chk(parse_frac(c.get("cliff_ratio")) == cliff, "cliff ratio")
    chk(isinstance(c.get("cliff_ge_50"), bool) and c["cliff_ge_50"] == (cliff >= 50),
        "cliff flag")
    chk(cliff >= 50, "cliff >= 50")

    s0 = c.get("f64_s0")
    s1 = c.get("f64_s1")
    chk(is_exact_int(s0) and is_exact_int(s1) and s0 > 0 and s1 > s0, "f64 inputs")
    if is_exact_int(s0) and is_exact_int(s1):
        we = 1 if s1 > s0 else 0
        wf = 1 if float(s1) > float(s0) else 0
        chk(c.get("winner_exact") == we, "winner_exact")
        chk(c.get("winner_f64") == wf, "winner_f64")
        chk(we == 1 and wf == 0, "f64 flip")
    return fails


def verify(cert):
    return verify_hash(cert) + verify_semantics(cert)


def mutate(cert, cls, idx):
    """Apply tamper class `cls` (0..8 re-signed semantic, 9 hash-integrity)."""
    m = copy.deepcopy(cert)
    t = idx % TASKS
    if cls == 0:      # per-task swap-count tamper
        m["claims"]["per_task"][t]["uni_swaps"] += 1
    elif cls == 1:    # overhead fraction tamper
        m["claims"]["overhead"][0] += 1
    elif cls == 2:    # router score tamper (breaks recomputed top-k & gap)
        m["tasks"][t]["scores"][m["tasks"][t]["heavy"][0]] -= 200000
    elif cls == 3:    # simplex weight tamper
        m["params"]["w_num"][0] += 1
    elif cls == 4:    # expert quantization error tamper (exceeds eps_e)
        m["tasks"][t]["dnum"][m["tasks"][t]["heavy"][0]] = 5
    elif cls == 5:    # error-cliff ratio tamper
        m["claims"]["worst_pinned_l1"][0] *= 2
        m["claims"]["worst_pinned_l1"][1] *= 2
        m["claims"]["cliff_ratio"][0] += 1
    elif cls == 6:    # bit-budget parameter tamper
        m["params"]["P_e"] -= 1000000 * (idx + 1)
    elif cls == 7:    # f64 negative-control tamper
        if idx % 2 == 0:
            m["claims"]["winner_f64"] = 1
        else:
            m["claims"]["f64_s0"] = 1000
            m["claims"]["f64_s1"] = 1001
    elif cls == 8:    # aggregate swap / b_eff claim tamper
        if idx % 2 == 0:
            m["claims"]["uniform_swaps"] += 7
        else:
            m["claims"]["b_eff"][0] += 1
    elif cls == 9:    # hash-integrity tamper (payload untouched)
        h = list(m["sha256"])
        pos = (idx * 7) % 64
        h[pos] = "0" if h[pos] != "0" else "1"
        m["sha256"] = "".join(h)
        return m
    # Re-sign all semantic mutants so rejection proves deep recomputation, not hash check.
    m["sha256"] = payload_hash(m)
    return m


def run_mutants(cert):
    total = 0
    semantic_total = 0
    hash_total = 0
    rejected = 0
    false_accepts = 0
    for cls in range(10):
        for idx in range(8):
            m = mutate(cert, cls, idx)
            total += 1
            h_fails = verify_hash(m)
            s_fails = verify_semantics(m)
            if cls < 9:
                semantic_total += 1
                if not h_fails and s_fails:
                    rejected += 1
                else:
                    false_accepts += 1
            else:
                hash_total += 1
                if h_fails and not s_fails:
                    rejected += 1
                else:
                    false_accepts += 1
    return total, semantic_total, hash_total, rejected, false_accepts


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    if args == ["--write"]:
        write_mode = True
    elif not args:
        write_mode = False
    else:
        sys.stderr.write("usage: verify_moe_pinning.py [--write]\n")
        return 2
    cert = build_certificate()
    genuine_fails = verify(cert)
    if genuine_fails:
        sys.stderr.write("GENUINE CERTIFICATE FAILED: %s\n" % "; ".join(genuine_fails))
        return 1
    total, semantic_total, hash_total, rejected, false_accepts = run_mutants(cert)
    cert_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certificate.json")
    expected_bytes = (
        json.dumps(cert, sort_keys=True, separators=(",", ":")) + "\n"
    ).encode("utf-8")
    if write_mode:
        with open(cert_path, "wb") as f:
            f.write(expected_bytes)
    else:
        try:
            with open(cert_path, "rb") as f:
                existing_bytes = f.read()
        except OSError as exc:
            sys.stderr.write("CERTIFICATE READ FAILED (%s): %s\n" % (cert_path, exc))
            return 1
        if existing_bytes != expected_bytes:
            sys.stderr.write(
                "CERTIFICATE MISMATCH: %s differs from generated bytes "
                "(re-run with --write to regenerate)\n" % cert_path
            )
            return 1
    c = cert["claims"]
    ov = parse_frac(c["overhead"])
    beff = parse_frac(c["b_eff"])
    wu = parse_frac(c["worst_uniform_l1"])
    wp = parse_frac(c["worst_pinned_l1"])
    cr = parse_frac(c["cliff_ratio"])
    pass_all = (rejected == total and false_accepts == 0)
    lines = [
        "MOE-ROUTER-PINNING CERTIFICATE v1",
        "tasks=%d experts=%d topk=%d" % (TASKS, EXPERTS, TOPK),
        "bit_budget P_r=%d P_e=%d b_r=%d b_e=%d" % (P_R, P_E, B_R, B_E),
        "overhead=%s bpw lt_1_100=%s b_eff=%s" % (
            ov, "PASS" if c["overhead_lt_1_100"] else "FAIL", beff),
        "uniform swaps=%d/%d worst_l1=%s" % (
            c["uniform_swaps"], TASKS * TOPK, wu),
        "pinned swaps=%d/%d worst_l1=%s eps_e=%s" % (
            c["pinned_swaps"], TASKS * TOPK, wp, EPS_E),
        "cliff_ratio=%s ge_50=%s" % (cr, "PASS" if c["cliff_ge_50"] else "FAIL"),
        "f64_control winner_exact=%d winner_f64=%d flip=%s" % (
            c["winner_exact"], c["winner_f64"],
            "PASS" if (c["winner_exact"] == 1 and c["winner_f64"] == 0) else "FAIL"),
        "sha256=%s" % cert["sha256"],
        "mutants total=%d semantic=%d hash=%d rejected=%d false_accepts=%d" % (
            total, semantic_total, hash_total, rejected, false_accepts),
        "VERDICT: %s" % ("PASS" if pass_all else "FAIL"),
    ]
    sys.stdout.write("\n".join(lines) + "\n")
    return 0 if pass_all else 1


if __name__ == "__main__":
    sys.exit(main())
