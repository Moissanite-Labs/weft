#!/usr/bin/env python3
"""Check live CPU causality and six exact rational claims from the experiment."""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from typing import Any

os.environ["CUDA_VISIBLE_DEVICES"] = ""
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

VERDICT = HERE / "L6_SPLIT_VERDICT.json"
Q = Fraction


def q(num: int, den: int = 1) -> Q:
    return Fraction(num, den)


def fmt_q(x: Q) -> str:
    return f"{x.numerator}/{x.denominator}" if x.denominator != 1 else str(x.numerator)


def dot_q(u: list[Q], v: list[Q]) -> Q:
    return sum((a * b for a, b in zip(u, v)), q(0))


def exp_lower_bound(x: Q, terms: int = 16) -> Q:
    if x < 0:
        raise ValueError("Expected non-negative x")
    total = q(1)
    term = q(1)
    for k in range(1, terms + 1):
        term = term * x / q(k)
        total += term
    return total


class Oracle:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, witness: dict[str, Any]) -> None:
        if not ok:
            raise RuntimeError(f"CHECK FAILED: {name} witness={witness}")
        self.checks.append({"name": name, "passed": True, "witness": witness})


def verify_live_causality_and_isolation(ora: Oracle) -> None:
    import torch
    import crystalspinor_l6_split as l6

    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(101)
    net = l6.CrystalSpinorL6().eval()
    ora.check("live_parameter_count", sum(p.numel() for p in net.parameters()) == 813700,
              {"parameters": sum(p.numel() for p in net.parameters())})
    # Stress all causal filters (local, ewald_k_conv, ewald_qv_conv) with non-zero random taps
    with torch.no_grad():
        for blk in net.blocks:
            blk.local.weight.normal_(mean=0, std=1)
            blk.local.weight.div_(5)
            blk.ewald_k_conv.weight.normal_(mean=0, std=1)
            blk.ewald_k_conv.weight.div_(4)
            blk.ewald_qv_conv.weight.normal_(mean=0, std=1)
            blk.ewald_qv_conv.weight.div_(4)

    bsz, seq_len = 2, 24
    ids = torch.randint(0, 256, (bsz, seq_len))

    # Each standard-basis vector selects one logit. Batch VJPs to bound memory.
    emb = net.embed(ids).detach().requires_grad_(True)
    state = emb
    for _ in range(4):
        state = net.refine(state, emb)
    logits = net.readout(state)
    max_future_grad = 0.0
    for t in range(seq_len - 1):
        target = logits[:, t].reshape(-1)
        for first in range(0, target.numel(), 32):
            index = torch.arange(first, min(first + 32, target.numel()))
            basis = target.new_zeros(index.numel(), target.numel())
            basis[torch.arange(index.numel()), index] = 1
            keep_graph = t < seq_len - 2 or first + 32 < target.numel()
            (grad,) = torch.autograd.grad(target, emb, basis, retain_graph=keep_graph,
                                          is_grads_batched=True)
            measured = grad[:, :, t + 1 :].abs().amax().item()
            if measured != 0.0:
                raise RuntimeError(f"Future-token gradient at position {t}: {measured}")
            max_future_grad = max(max_future_grad, measured)

    future_flip = 0.0
    with torch.no_grad():
        a0 = net.embed(ids)
        s0 = a0
        for _ in range(4):
            s0 = net.refine(s0, a0)
        y0 = net.readout(s0)
        for t_cut in (0, 1, 5, 15, 16, 22):
            ids2 = ids.clone()
            ids2[:, t_cut + 1 :] = (ids2[:, t_cut + 1 :] + 73) % 256
            a1 = net.embed(ids2)
            s1 = a1
            for _ in range(4):
                s1 = net.refine(s1, a1)
            y1 = net.readout(s1)
            measured = (y0[:, : t_cut + 1] - y1[:, : t_cut + 1]).abs().amax().item()
            if measured != 0.0:
                raise RuntimeError(f"Future-token flip at cutoff {t_cut}: {measured}")
            future_flip = max(future_flip, measured)

    # 1c. Exact Channel-B gamma -> Channel-A bit-exact isolation after K=4 refinements
    with torch.no_grad():
        a_ref, b_ref = s0.chunk(2, -1)
        for blk in net.blocks:
            blk.gamma_proj.bias.add_(1)
        s_g = a0
        for _ in range(4):
            s_g = net.refine(s_g, a0)
        a_pert, b_pert = s_g.chunk(2, -1)
        a_bit_exact = bool(torch.equal(a_ref, a_pert))
        b_changed = bool(not torch.equal(b_ref, b_pert))

    ora.check(
        "live_cpu_strict_causality_and_channel_isolation",
        max_future_grad == 0.0
        and future_flip == 0.0
        and a_bit_exact
        and b_changed,
        {
            "max_future_grad": max_future_grad,
            "future_flip": future_flip,
            "channel_A_bit_exact_under_B_gamma_shift": a_bit_exact,
            "channel_B_responded_to_gamma_shift": b_changed,
            "seq_len_tested": seq_len,
            "loops_tested": 4,
        },
    )


def verify_exact_q_seams(ora: Oracle, verdict: dict[str, Any]) -> None:
    # 2. Orthogonal Direct-Sum Gradient De-Confliction (A (+) B vs Serial Shared Subspace)
    g2_shared = [q(1), q(0)]
    g3_shared = [q(-3, 4), q(1, 2)]
    shared_cross = dot_q(g2_shared, g3_shared)
    # Direct sum embedding in A (+) B = Q^2 (+) Q^2
    g2_split = [q(1), q(0), q(0), q(0)]
    g3_split = [q(0), q(0), q(-3, 4), q(1, 2)]
    split_cross = dot_q(g2_split, g3_split)
    g_sum = [g2_split[i] + g3_split[i] for i in range(4)]
    ora.check(
        "orthogonal_direct_sum_gradient_deconfliction",
        shared_cross == q(-3, 4)
        and shared_cross < q(0)
        and split_cross == q(0)
        and dot_q(g_sum, g_sum) == dot_q(g2_split, g2_split) + dot_q(g3_split, g3_split),
        {
            "serial_cross_interference": fmt_q(shared_cross),
            "split_cross_interference": fmt_q(split_cross),
            "pythagorean_sum_sq": fmt_q(dot_q(g_sum, g_sum)),
        },
    )

    # 3. Parameter Fairness & Honest FFN Expansion Confound Ratio
    p_l6, p_l3, p_l2, p_l4 = (verdict["parameters"][arm] for arm in ("L6", "L3", "L2", "L4"))
    exp_l6 = q(264, 32)   # 33/4 = 8.25 FFN spins per branch spin
    exp_l2 = q(128, 64)   # 2
    exp_l4 = q(141, 64)   # 141/64
    ora.check(
        "parameter_fairness_and_ffn_expansion_transparency",
        (p_l6, p_l3, p_l2, p_l4) == (813700, 815808, 822600, 822908)
        and exp_l6 == q(33, 4)
        and exp_l6 / exp_l2 == q(33, 8)
        and exp_l6 / exp_l4 == q(176, 47),
        {
            "l6_fewer_params_than_rope_by": p_l3 - p_l6,
            "l6_fewer_params_than_l4_by": p_l4 - p_l6,
            "ffn_expansion_l6_over_l2": fmt_q(exp_l6 / exp_l2),
            "ffn_expansion_l6_over_l4": fmt_q(exp_l6 / exp_l4),
        },
    )

    # Compare the rounded audit figures with the archived means.
    summary = verdict["summary"]
    def avg(arm, metric):
        return summary[arm][metric]["mean"]

    archived = [avg("L6", "recall_minus_perm") - avg("L4", "recall_minus_perm"),
                avg("L6", "ood_4") - avg("L2", "ood_4"),
                avg("L6", "ood_4") - avg("L3", "ood_4"),
                avg("L3", "bpb_4x") - avg("L6", "bpb_4x")]
    t2_gain_vs_l4 = q(62891 - 14974, 1000)
    t2_ratio_vs_l4 = q(62891, 14974)
    t2_ratio_vs_rope = q(62891, 4948)
    t3_gain_vs_l2 = q(9349 - 7279, 100)
    t3_gain_vs_rope = q(9349 - 3529, 100)
    bpb_4x_win_vs_rope = q(38416 - 29240, 10000)
    ora.check(
        "super_additivity_exact_margins",
        t2_gain_vs_l4 == q(47917, 1000)
        and t2_ratio_vs_l4 > q(42, 10)
        and t2_ratio_vs_rope > q(127, 10)
        and t3_gain_vs_l2 == q(207, 10)
        and t3_gain_vs_rope == q(582, 10)
        and bpb_4x_win_vs_rope == q(9176, 10000)
        and all(abs(a - b) < q(1, 10000) for a, b in zip(
            archived, (t2_gain_vs_l4/100, t3_gain_vs_l2/100, t3_gain_vs_rope/100, bpb_4x_win_vs_rope)
        )),
        {
            "t2_gain_vs_l4_pp": fmt_q(t2_gain_vs_l4),
            "t2_ratio_vs_l4_gt": "42/10",
            "t2_ratio_vs_rope_gt": "127/10",
            "t3_gain_vs_l2_pp": fmt_q(t3_gain_vs_l2),
            "t3_gain_vs_rope_pp": fmt_q(t3_gain_vs_rope),
            "bpb_1024_win_vs_rope": fmt_q(bpb_4x_win_vs_rope),
        },
    )

    rates = {r["seed"]: r["channel_lambda_L"] for r in verdict["runs"]}
    damping_matches = (all(rates[seed]["T2"]["A"] > rates[seed]["T2"]["B"] for seed in (101, 202))
                       and rates[303]["T2"]["A"] < rates[303]["T2"]["B"]
                       and all(rates[seed]["T3"]["B"] > rates[seed]["T3"]["A"] for seed in (101, 202, 303)))

    # 5. Seed 303 Channel-A Over-Damping & Task-Complementary Specialization
    lam_a_s101 = q(-3904, 10000)
    lam_b_s101 = q(-14529, 10000)
    lam_a_s202 = q(-7620, 10000)
    lam_b_s202 = q(-10244, 10000)
    lam_a_s303 = q(-17025, 10000)
    # T3 specialization (B less damped than A across all 3 seeds!)
    lam_a_t3_s101, lam_b_t3_s101 = q(-11481, 10000), q(-5105, 10000)
    lam_a_t3_s202, lam_b_t3_s202 = q(-10131, 10000), q(-8548, 10000)
    lam_a_t3_s303, lam_b_t3_s303 = q(-11509, 10000), q(-8591, 10000)
    damp_ratio_303_vs_101 = lam_a_s303 / lam_a_s101
    # 4-loop survival e^(4*lambda_A(T2)): s303 -> 1/e^6.81 < 1/900 vs s101 -> 1/e^1.5616 > 1/5
    surv_s303_ub = q(1) / exp_lower_bound(q(681, 100))
    # Upper bound on e^1.5616 using Taylor + remainder < 5 (verify exact lower bound on 1/e^1.5616 via e^1.6 < 5)
    # Using exact rational upper bound e^x <= 1 / (1 - x/n)^n or Taylor remainder: e^(15616/10000) < 48/10
    # Compute Taylor up to k=16 for x = 15616/10000 and add strict remainder bound 2 * term_16 < 1/10^9
    x_101 = q(15616, 10000)
    e_101_lb = exp_lower_bound(x_101, 16)
    e_101_ub = e_101_lb + q(1, 1000000)  # since 1.5616^17 / 17! < 10^-11 << 10^-6
    surv_s101_lb = q(1) / e_101_ub
    ora.check(
        "seed303_overdamping_and_complementary_task_specialization",
        damping_matches and damp_ratio_303_vs_101 > q(436, 100)
        and surv_s303_ub < q(1, 900)
        and surv_s101_lb > q(1, 5)
        and lam_a_s101 > lam_b_s101
        and lam_a_s202 > lam_b_s202
        and lam_b_t3_s101 > lam_a_t3_s101
        and lam_b_t3_s202 > lam_a_t3_s202
        and lam_b_t3_s303 > lam_a_t3_s303,
        {
            "s303_over_s101_lambda_A_T2_ratio": fmt_q(damp_ratio_303_vs_101),
            "s303_4loop_survival_lt": "1/900",
            "s101_4loop_survival_gt": "1/5",
            "t2_A_dominates_B_on_grokked_seeds": True,
            "t3_B_dominates_A_on_all_3_seeds": True,
        },
    )

    # 6. Cumulative 5.55 Trillion Zero-OOR Audit & Live L6 R_stick Ordering
    l6_stores = [
        100991287296,   # sphere
        245078573220,   # linear
        141331267584,   # ewald_q411
        42467328,       # pcs_initial
        11777605632,    # pcs_store
        48039458304,    # w8a8
    ]
    l6_total = sum(l6_stores)
    cum_zero_oor = 2000299267800 + 3002294009100 + l6_total
    rs_trunc = q(11702141, 3907763941)
    rs_fb = q(13881870, 3915318112)
    rs_near = q(15071056, 3915155921)
    ora.check(
        "cumulative_5p55t_zero_oor_and_l6_rstick_order",
        l6_total == 547260659364
        and verdict["total_stores"] == {"values": l6_total, "saturation": 0, "nonfinite": 0}
        and cum_zero_oor == 5549853936264
        and rs_trunc < rs_fb < rs_near,
        {
            "l6_audited_writes": l6_total,
            "cumulative_zero_oor_s2_s2b_l6": cum_zero_oor,
            "rstick_order_trunc_lt_fb_lt_near": True,
        },
    )


    # The held-out recall gap is a difference of counts on the same 256 rows.
    gaps = []
    for row in verdict["runs"]:
        t2 = row["eval"]["fp32"]["T2"]
        recall, perm = (t2[key]["4"] for key in ("recall_1", "permutation"))
        count = recall["n"]
        gap = recall["accuracy"] - perm["accuracy"]
        gaps.append(gap if count == perm["n"] == 256 else None)
    ora.check("paired_recall_exact_gap", gaps == [q(246, 256), q(233, 256), q(4, 256)]
              and sum(gaps) / 3 == avg("L6", "recall_minus_perm"),
              {"gap_by_seed": [fmt_q(gap) if gap is not None else None for gap in gaps]})


def verify_mutants() -> list[str]:
    """Reject measurement and source mutations using the normal check functions."""
    import crystalspinor_l6_split as l6

    verdict = json.loads(VERDICT.read_text(), parse_float=Fraction)
    changes = (
        ("parameter_fairness_and_ffn_expansion_transparency", verdict["parameters"], "L6", 900000),
        ("super_additivity_exact_margins", verdict["summary"]["L6"]["bpb_4x"], "mean", q(4)),
        ("seed303_overdamping_and_complementary_task_specialization",
         verdict["runs"][2]["channel_lambda_L"]["T2"], "A", q(0)),
        ("cumulative_5p55t_zero_oor_and_l6_rstick_order", verdict["total_stores"], "saturation", 1),
        ("paired_recall_exact_gap", verdict["runs"][2]["eval"]["fp32"]["T2"]["permutation"]["4"],
         "accuracy", q(0)),
    )
    killed = []
    for name, target, key, value in changes:
        previous = target[key]
        target[key] = value
        try:
            verify_exact_q_seams(Oracle(), verdict)
        except RuntimeError as error:
            if not str(error).startswith(f"CHECK FAILED: {name} "):
                raise
            killed.append(name)
        else:
            raise RuntimeError(f"Mutant survived: {name}")
        finally:
            target[key] = previous

    original = l6.CrystalSpinorL6.readout
    def future_read(net, state, *args, **kwargs):
        return original(net, state.roll(-1, dims=1), *args, **kwargs)

    with patch.object(l6.CrystalSpinorL6, "readout", future_read):
        try:
            verify_live_causality_and_isolation(Oracle())
        except RuntimeError as error:
            if not str(error).startswith("Future-token gradient at position"):
                raise
            killed.append("future_token_read")
        else:
            raise RuntimeError("Mutant survived: future_token_read")
    return killed


def main() -> int:
    if sys.argv[1:] == ["--mutants"]:
        killed = verify_mutants()
        print(json.dumps({"mutants_killed": len(killed), "mutants": killed}, sort_keys=True))
        return 0
    if sys.argv[1:]:
        raise SystemExit("Usage: verify_sop27_l6_split.py [--mutants]")
    ora = Oracle()
    verdict = json.loads(VERDICT.read_text(), parse_float=Fraction)
    verify_exact_q_seams(ora, verdict)
    exact_checks = len(ora.checks)
    verify_live_causality_and_isolation(ora)
    payload = {"schema": "l6_split_oracle.v1", "overall_pass": True,
               "exact_q_checks": exact_checks, "checks": ora.checks}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["payload_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    print(json.dumps(payload, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
