#!/usr/bin/env python3
"""Compare merged LoRA adapters on synthetic trajectories and offline Qwen domains.

Use run_guarded.sh for GPU runs. See README.md for sampling, controls and gates.
"""
from __future__ import annotations

import argparse
import ctypes as ct
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sysconfig
import threading
import time
from typing import Any

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parent
VERDICT_PATH = ROOT / "STAGE1_VERDICT.json"
RECEIPTS_DIR = ROOT / "receipts"

DEFAULT_QWEN_SNAPSHOT = (
    Path.home()
    / ".cache/huggingface/hub/models--Qwen--Qwen2.5-0.5B/snapshots/060db6499f32faf8b98477b0a26969ef7d8b9987"
)
NUMINA_PARQUET = (
    Path.home()
    / ".cache/huggingface/hub/datasets--project-numina--NuminaMath-LEAN/snapshots/51fa67f1f647ae1ecd81eef9f19306aa8a7b3a94/data/train-00000-of-00001.parquet"
)
GSM8K_TRAIN_PARQUET = (
    Path.home()
    / ".cache/huggingface/hub/datasets--openai--gsm8k/snapshots/740312add88f781978c0658806c59bc2815b9866/main/train-00000-of-00001.parquet"
)
GSM8K_TEST_PARQUET = (
    Path.home()
    / ".cache/huggingface/hub/datasets--openai--gsm8k/snapshots/740312add88f781978c0658806c59bc2815b9866/main/test-00000-of-00001.parquet"
)

CORE = ("seq_lora", "ewc_diag_lora", "rand_subspace_lora", "soca_viterbi")
EWC_GRID = {"A": (0.05, 0.5, 5.0, 50.0), "B": (5.0, 50.0, 500.0, 5000.0)}


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise RuntimeError("CHECK FAILED: " + msg)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def seed_everything(seed: int) -> None:
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def summary_stats(values: list[float]) -> dict[str, Any]:
    n = len(values)
    mu = float(statistics.mean(values))
    if n < 2:
        return {"n": n, "mean": mu, "sd": 0.0, "ci95": [mu, mu]}
    sd = float(statistics.stdev(values))
    t_crit = {2: 12.7062, 3: 4.30265, 4: 3.18245, 5: 2.77645, 6: 2.57058, 8: 2.36462}.get(n, 1.96)
    delta = t_crit * sd / math.sqrt(n)
    return {"n": n, "mean": mu, "sd": sd, "ci95": [mu - delta, mu + delta]}


# ---------------------------------------------------------------- NVML Telemetry Meter
class NVMLMeter:
    """Direct NVML C API telemetry (50 ms polling, trapezoidal Joules & peak device MiB)."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.samples: list[tuple[int, int, int]] = []
        self.done = threading.Event()
        self.worker: threading.Thread | None = None
        self.lib = None
        self.dev = ct.c_void_p()
        self.t0_ns = 0
        self.error = None
        if self.enabled:
            self.lib = ct.CDLL("libnvidia-ml.so.1")
            check(self.lib.nvmlInit_v2() == 0, "NVML init failed")
            uuid = str(torch.cuda.get_device_properties(0).uuid)
            if not uuid.startswith("GPU-"):
                uuid = "GPU-" + uuid
            check(self.lib.nvmlDeviceGetHandleByUUID(uuid.encode(), ct.byref(self.dev)) == 0, "NVML UUID lookup")
            self.worker = threading.Thread(target=self._poll, daemon=True)

    def _sample(self) -> None:
        if not self.enabled or self.lib is None:
            return
        mw = ct.c_uint()
        mem = (ct.c_ulonglong * 3)()
        check(self.lib.nvmlDeviceGetPowerUsage(self.dev, ct.byref(mw)) == 0, "NVML power read")
        check(self.lib.nvmlDeviceGetMemoryInfo(self.dev, ct.byref(mem)) == 0, "NVML mem read")
        self.samples.append((time.perf_counter_ns(), int(mw.value), int(mem[2])))

    def _poll(self) -> None:
        try:
            while not self.done.wait(0.05):
                self._sample()
        except Exception as exc:
            self.error = exc

    def start(self) -> None:
        self.t0_ns = time.perf_counter_ns()
        if self.enabled:
            torch.cuda.synchronize()
            self._sample()
            if self.worker is not None:
                self.worker.start()

    def finish(self, key: str, tokens: int, steps: int) -> dict[str, Any]:
        if not self.enabled:
            sec = max((time.perf_counter_ns() - self.t0_ns) * 1e-9, 1e-6)
            return {
                "mode": "cpu_smoke",
                "wall_seconds": sec,
                "wall_ms_per_step": sec * 1000.0 / max(steps, 1),
                "tokens": tokens,
                "steps": steps,
                "sampled_device_peak_mib": 0.0,
            }
        torch.cuda.synchronize()
        self.done.set()
        if self.worker is not None:
            self.worker.join()
        self._sample()
        if self.lib is not None:
            self.lib.nvmlShutdown()
        if self.error is not None:
            raise self.error
        s = self.samples
        check(len(s) >= 2 and min(w for _, w, _ in s) > 0, "NVML missing power samples")
        RECEIPTS_DIR.mkdir(parents=True, exist_ok=True)
        trace_path = RECEIPTS_DIR / f"{key}_nvml.csv"
        trace_path.write_text(
            "ns,mW,device_used_bytes\n" + "".join(f"{ns},{mw},{used}\n" for ns, mw, used in s),
            encoding="utf-8",
        )
        sec = max((s[-1][0] - s[0][0]) * 1e-9, 1e-9)
        joules = sum((b[0] - a[0]) * (a[1] + b[1]) for a, b in zip(s, s[1:])) * 5e-13
        peak_mib = max(x[2] for x in s) / (2**20)
        return {
            "mode": "nvml_gpu",
            "wall_seconds": sec,
            "wall_ms_per_step": sec * 1000.0 / max(steps, 1),
            "nvml_avg_power_w": joules / sec,
            "energy_j": joules,
            "energy_wh_run": joules / 3600.0,
            "energy_j_per_tok": joules / max(tokens, 1),
            "energy_tok_per_j": tokens / max(joules, 1e-9),
            "tokens": tokens,
            "steps": steps,
            "samples": len(s),
            "sampled_device_peak_mib": peak_mib,
            "trace": str(trace_path.relative_to(ROOT)),
            "sha256": sha256_file(trace_path),
        }


# ---------------------------------------------------------------- SOCA Core Math Operators
class CurvatureSketch:
    """Zero-replay rank-k eigen-sketch of accumulated input activation Gram C^(<t).

    Maintains:
      U     : (d, k_cur) orthonormal basis of top eigenvectors of accumulated C^(<t)
      lam   : (k_cur,)   top eigenvalues
      rho   : float      exact mean eigenvalue of discarded tail (d - k_cur) dims
      hbar  : float      exact mean eigenvalue tr(C^(<t)) / d (for scale-invariant alpha)
      count : int        number of merged tasks
    """

    def __init__(self, d_in: int, max_rank: int) -> None:
        self.d_in = d_in
        self.max_rank = min(max_rank, d_in)
        self.U: torch.Tensor | None = None
        self.lam: torch.Tensor | None = None
        self.rho: float = 0.0
        self.tail_max = 0.0
        self.hbar: float = 0.0
        self.count: int = 0

    @torch.no_grad()
    def update_from_gram(self, C_new: torch.Tensor) -> None:
        """Truncated merge of new task covariance C_new (d x d, FP32) with prior sketch."""
        C_new = 0.5 * (C_new.float() + C_new.float().T)
        if self.count == 0 or self.U is None or self.lam is None:
            C_tot = C_new
        else:
            # Reconstruct exact sketched prior metric: U diag(lam - rho) U^T + rho I
            diff = torch.clamp(self.lam - self.rho, min=0.0)
            C_prior = (self.U * diff.unsqueeze(0)) @ self.U.T
            C_prior.diagonal().add_(self.rho)
            C_tot = C_prior + C_new
            C_tot = 0.5 * (C_tot + C_tot.T)

        evals, evecs = torch.linalg.eigh(C_tot)
        evals = torch.clamp(evals, min=0.0)
        # Sort descending
        order = torch.argsort(evals, descending=True)
        evals = evals[order]
        evecs = evecs[:, order]

        k = self.max_rank
        self.U = evecs[:, :k].contiguous()
        self.tail_max = float(evals[k].item()) if k < self.d_in else 0.0
        self.lam = evals[:k].clone()
        tail_sum = float(evals[k:].sum().item()) if k < self.d_in else 0.0
        self.rho = tail_sum / max(self.d_in - k, 1) if k < self.d_in else 0.0
        self.hbar = float(evals.mean().item())
        self.count += 1

    @torch.no_grad()
    def projector_factors(
        self,
        a_ridge: float,
        random_null: bool = False,
        rng_gen: torch.Generator | None = None,
    ) -> tuple[torch.Tensor | None, torch.Tensor | None]:
        """Return (U_proj, s_weights) for P_perp(alpha) = I - U diag(s) U^T.

        s_i = sigma_i / (sigma_i + alpha), with scale-invariant alpha = a_ridge * hbar.
        If random_null=True, replaces U with a Haar-random orthonormal matrix Q_rand of
        IDENTICAL shape and IDENTICAL spectral shrinkage s_weights (matched-DOF null!).
        """
        if self.count == 0 or self.U is None or self.lam is None or self.hbar <= 0.0:
            return None, None
        alpha = max(a_ridge * self.hbar, 1e-12)
        s_weights = self.lam / (self.lam + alpha)
        if not random_null:
            return self.U, s_weights
        # Haar-random orthonormal basis Q_rand of exact same shape (d, k)
        d, k = self.U.shape
        g = torch.randn((d, k), generator=rng_gen, dtype=torch.float32, device=self.U.device)
        Q, R = torch.linalg.qr(g, mode="reduced")
        signs = torch.sign(torch.diagonal(R))
        signs = torch.where(signs == 0, torch.ones_like(signs), signs)
        Q = Q * signs.unsqueeze(0)
        return Q.contiguous(), s_weights

    @torch.no_grad()
    def schur_free_capacity(self, C_new: torch.Tensor, a_ridge: float, use_tail_max: bool = False) -> tuple[float, float]:
        """Exact pre-training Schur free-capacity score kappa in [0, 1] and leak proxy mu_leak.

        kappa = tr(S_{B|A}(alpha)) / tr(C_new)
              = 1 - sum_i s_i (u_i^T C_new u_i) / tr(C_new).
        mu_leak = max(alpha / 4, rho) / hbar  using the mean tail as a proxy.
        """
        tr_new = float(torch.trace(C_new.float()).item())
        if self.count == 0 or self.U is None or self.lam is None or tr_new <= 1e-12:
            return 1.0, 0.0
        U, s_weights = self.projector_factors(a_ridge=a_ridge, random_null=False)
        check(U is not None and s_weights is not None, "projector missing for schur score")
        CU = C_new.float() @ U
        quad = (U * CU).sum(dim=0)  # u_i^T C_new u_i
        blocked = float((s_weights * quad).sum().item())
        kappa = max(0.0, min(1.0, 1.0 - blocked / tr_new))
        alpha = max(a_ridge * self.hbar, 1e-12)
        mu_leak = max(0.25 * alpha, self.tail_max if use_tail_max else self.rho) / max(self.hbar, 1e-12)
        return kappa, mu_leak

    @torch.no_grad()
    def metric_inner_and_norm_sq(self, dW1: torch.Tensor, dW2: torch.Tensor) -> tuple[float, float, float]:
        """Compute <dW1, dW2>_C, ||dW1||_C^2, ||dW2||_C^2 under sketched C^(<t)."""
        if self.count == 0 or self.U is None or self.lam is None:
            return 0.0, 0.0, 0.0
        diff = torch.clamp(self.lam - self.rho, min=0.0)
        a1 = dW1.float() @ self.U
        a2 = dW2.float() @ self.U
        inner = float(((a1 * diff.unsqueeze(0)) * a2).sum().item() + self.rho * (dW1.float() * dW2.float()).sum().item())
        n1 = float(((a1 * diff.unsqueeze(0)) * a1).sum().item() + self.rho * (dW1.float() * dW1.float()).sum().item())
        n2 = float(((a2 * diff.unsqueeze(0)) * a2).sum().item() + self.rho * (dW2.float() * dW2.float()).sum().item())
        return inner, max(n1, 0.0), max(n2, 0.0)


def viterbi_allocate_ranks(
    kappas: list[float],
    leak_ratios: list[float],
    ranks: tuple[int, ...],
    total_budget: int,
    r_bar: int,
    gamma_depth: float = 1.8,
    w_risk: float = 0.35,
    w_cpl: float = 0.15,
) -> tuple[list[int], float]:
    """Exact budget-constrained Viterbi DP for SOCA layer rank allocation.

    Uses scale-normalized Schur free capacity kappa_rel = kappa_l / mean(kappa) for
    concave plasticity yield, and estimated leakage mu_leak = max(alpha/4, rho)/hbar
    amplified by depth multiplier M_l for direct + adjacent bilinear cascade risk.
    Minimizes sum_l stage_cost(l, r_l) + sum_{l>=1} trans_cost(l, r_{l-1}, r_l)
    subject to sum_l r_l == total_budget, r_l in ranks.
    """
    L = len(kappas)
    check(L >= 1, "empty layer list in Viterbi")
    denom = max(L - 1, 1)
    M_depth = [gamma_depth ** ((L - 1 - ell) / denom) for ell in range(L)]
    mean_kap = max(sum(kappas) / L, 1e-6)
    mean_leak = max(sum(leak_ratios) / L, 1e-6)
    kap_rel = [k / mean_kap for k in kappas]
    leak_rel = [m / mean_leak for m in leak_ratios]

    def stage_cost(ell: int, r: int) -> float:
        # Cascade risk scales with depth multiplier M_l * normalized leak estimate
        risk = w_risk * M_depth[ell] * leak_rel[ell] * (r / r_bar)
        # Concave plasticity utility scales with normalized Schur free capacity kappa_rel
        util = kap_rel[ell] * math.sqrt(r / r_bar)
        return risk - util

    def trans_cost(ell: int, r_prev: int, r_cur: int) -> float:
        if r_prev == 0 or r_cur == 0:
            return 0.0
        # Term III bilinear cross-layer cascade from upstream leak into current adapter
        return w_cpl * M_depth[ell] * leak_rel[ell - 1] * (math.sqrt(r_prev * r_cur) / r_bar)

    dp: list[dict[tuple[int, int], float]] = [{} for _ in range(L)]
    parent: list[dict[tuple[int, int], int]] = [{} for _ in range(L)]

    for r in ranks:
        if r <= total_budget:
            dp[0][(r, r)] = stage_cost(0, r)

    for ell in range(1, L):
        rem_layers = L - 1 - ell
        max_rem = rem_layers * max(ranks)
        min_rem = rem_layers * min(ranks)
        for (b_prev, r_prev), prev_val in dp[ell - 1].items():
            for r in ranks:
                b_new = b_prev + r
                if b_new > total_budget:
                    continue
                if b_new + max_rem < total_budget or b_new + min_rem > total_budget:
                    continue
                cand = prev_val + trans_cost(ell, r_prev, r) + stage_cost(ell, r)
                key = (b_new, r)
                if key not in dp[ell] or cand < dp[ell][key]:
                    dp[ell][key] = cand
                    parent[ell][key] = r_prev

    best_val = float("inf")
    best_r = -1
    for r in ranks:
        key = (total_budget, r)
        if key in dp[L - 1] and dp[L - 1][key] < best_val:
            best_val = dp[L - 1][key]
            best_r = r
    check(best_r >= 0, f"Viterbi budget {total_budget} infeasible for L={L}, ranks={ranks}")

    schedule = [0] * L
    cur_b, cur_r = total_budget, best_r
    for ell in range(L - 1, -1, -1):
        schedule[ell] = cur_r
        if ell > 0:
            prev_r = parent[ell][(cur_b, cur_r)]
            cur_b -= cur_r
            cur_r = prev_r
    check(sum(schedule) == total_budget, "Viterbi schedule violates exact budget parity")
    return schedule, best_val


class SOCALinearAdapter(nn.Module):
    """Forward-reparameterized LoRA / SOCA wrapper around a frozen nn.Linear.

    When rank == 0, executes base(x) directly (0 adapter params, 0 adapter FLOPs).
    When rank > 0, applies P_perp INSIDE forward pass: A_eff = A - (A U diag(s)) U^T,
    so the filter also applies after adaptive optimizer rescaling.
    """

    def __init__(
        self,
        base: nn.Linear,
        rank: int,
        lora_alpha: float,
        proj_U: torch.Tensor | None = None,
        proj_s: torch.Tensor | None = None,
    ) -> None:
        super().__init__()
        self.base = base
        self.base.weight.requires_grad_(False)
        if self.base.bias is not None:
            self.base.bias.requires_grad_(False)
        self.rank = int(rank)
        self.lora_alpha = float(lora_alpha)
        self.in_features = base.in_features
        self.out_features = base.out_features
        if self.rank > 0:
            self.scale = self.lora_alpha / math.sqrt(float(self.rank))
            self.lora_A = nn.Parameter(torch.empty((self.rank, self.in_features), dtype=torch.float32, device=base.weight.device))
            self.lora_B = nn.Parameter(torch.zeros((self.out_features, self.rank), dtype=torch.float32, device=base.weight.device))
            nn.init.kaiming_uniform_(self.lora_A, a=math.sqrt(5.0))
        else:
            self.scale = 0.0
            self.register_parameter("lora_A", None)
            self.register_parameter("lora_B", None)

        if proj_U is not None and proj_s is not None:
            self.register_buffer("proj_U", proj_U.to(device=base.weight.device, dtype=torch.float32))
            self.register_buffer("proj_s", proj_s.to(device=base.weight.device, dtype=torch.float32))
        else:
            self.register_buffer("proj_U", None)
            self.register_buffer("proj_s", None)

    def effective_A(self) -> torch.Tensor:
        check(self.lora_A is not None, "effective_A called on rank-0 adapter")
        A_eff = self.lora_A
        if self.proj_U is not None and self.proj_s is not None:
            AU = A_eff @ self.proj_U
            A_eff = A_eff - (AU * self.proj_s.unsqueeze(0)) @ self.proj_U.T
        return A_eff

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out = self.base(x)
        if self.rank == 0:
            return out
        A_eff = self.effective_A()
        hidden = F.linear(x, A_eff.to(x.dtype))
        delta = F.linear(hidden, self.lora_B.to(x.dtype)) * self.scale
        return out + delta

    @torch.no_grad()
    def delta_weight(self) -> torch.Tensor:
        if self.rank == 0:
            return torch.zeros((self.out_features, self.in_features), dtype=torch.float32, device=self.base.weight.device)
        return (self.lora_B @ self.effective_A()) * self.scale

    @torch.no_grad()
    def merge_into_base(self) -> torch.Tensor:
        # Round the sum once. Measure the actual represented change for cosine.
        old = self.base.weight.float().clone()
        self.base.weight.copy_(old + self.delta_weight())
        return self.base.weight.float() - old


class EWCKroneckerDiag:
    """Online anchor at the last merge, with a sum of diagonal Kronecker products."""

    def __init__(self):
        self.factors = []

    def accumulate(self, f_out, c_in):
        def normalize(v):
            return v / v.mean().clamp_min(torch.finfo(v.dtype).tiny)
        self.factors.append({k: (normalize(f_out[k]), normalize(c_in[k])) for k in c_in})

    def penalty(self, adapters):
        terms = []
        entries = 0
        for name, ad in adapters.items():
            A, B = ad.effective_A(), ad.lora_B
            for factors in self.factors:
                fo, ci = factors[name]
                left = (B * fo[:, None]).T @ B
                right = (A * ci[None, :]) @ A.T
                terms.append((left * right).sum() * ad.scale**2)
            entries += ad.in_features * ad.out_features
        return 500.0 * torch.stack(terms).sum() / entries


# ---------------------------------------------------------------- Track A: Synthetic World-Model Transformer
class RMSNorm(nn.Module):
    def __init__(self, d: int, eps: float = 1e-6) -> None:
        super().__init__()
        self.weight = nn.Parameter(torch.ones(d))
        self.eps = eps

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        var = x.float().pow(2).mean(dim=-1, keepdim=True)
        return (x.float() * torch.rsqrt(var + self.eps)).to(x.dtype) * self.weight


class MiniCausalBlock(nn.Module):
    def __init__(self, d_model: int, n_heads: int, d_ff: int) -> None:
        super().__init__()
        self.n_heads = n_heads
        self.head_dim = d_model // n_heads
        self.norm1 = RMSNorm(d_model)
        self.q_proj = nn.Linear(d_model, d_model, bias=False)
        self.k_proj = nn.Linear(d_model, d_model, bias=False)
        self.v_proj = nn.Linear(d_model, d_model, bias=False)
        self.o_proj = nn.Linear(d_model, d_model, bias=False)
        self.norm2 = RMSNorm(d_model)
        self.fc1 = nn.Linear(d_model, d_ff, bias=False)
        self.fc2 = nn.Linear(d_ff, d_model, bias=False)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        B, T, D = x.shape
        h = self.norm1(x)
        q = self.q_proj(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        k = self.k_proj(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        v = self.v_proj(h).view(B, T, self.n_heads, self.head_dim).transpose(1, 2)
        attn = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        attn = attn.transpose(1, 2).contiguous().view(B, T, D)
        x = x + self.o_proj(attn)
        h2 = self.norm2(x)
        x = x + self.fc2(F.silu(self.fc1(h2)))
        return x


class MiniWorldTransformer(nn.Module):
    def __init__(self, vocab_size: int = 128, seq_len: int = 48, n_layers: int = 6, d_model: int = 128, n_heads: int = 4, d_ff: int = 256) -> None:
        super().__init__()
        self.vocab_size = vocab_size
        self.seq_len = seq_len
        self.n_layers = n_layers
        self.d_model = d_model
        self.tok_emb = nn.Embedding(vocab_size, d_model)
        self.pos_emb = nn.Embedding(seq_len, d_model)
        self.layers = nn.ModuleList([MiniCausalBlock(d_model, n_heads, d_ff) for _ in range(n_layers)])
        self.norm_f = RMSNorm(d_model)
        self.lm_head = nn.Linear(d_model, vocab_size, bias=False)

    def forward(self, input_ids: torch.Tensor) -> Any:
        B, T = input_ids.shape
        pos = torch.arange(T, device=input_ids.device).unsqueeze(0)
        x = self.tok_emb(input_ids) + self.pos_emb(pos)
        for blk in self.layers:
            x = blk(x)
        logits = self.lm_head(self.norm_f(x))
        return logits


def generate_track_a_dataset(task_name: str, n_seqs: int, seq_len: int, seed: int) -> torch.Tensor:
    """All trajectories start with the same token. Dynamics and actions are observable."""
    rng = np.random.default_rng(seed)
    data = np.zeros((n_seqs, seq_len), dtype=np.int64)

    if task_name == "base_background":
        # Mild background pretraining: alternating local step / echo grammar over shared vocab
        for i in range(n_seqs):
            x = int(rng.integers(0, 32))
            step = int(rng.choice([1, 2, 3, 31]))
            data[i, 0] = 95
            data[i, 1] = 32 + step
            data[i, 2] = x
            for t in range(3, seq_len):
                x = (x + step) % 32
                data[i, t] = x
        return torch.from_numpy(data)

    if task_name == "task0_mod_affine":
        # T1: Modular linear dynamical system x_{k+1} = (a * x_k + b) mod 32, a in {3, 5, 7, 9}
        a_choices = [3, 5, 7, 9]
        for i in range(n_seqs):
            a_idx = int(rng.integers(0, 4))
            a = a_choices[a_idx]
            b = int(rng.integers(1, 16))
            x = int(rng.integers(0, 32))
            data[i, 0] = 95
            data[i, 1] = 32 + a_idx
            data[i, 2] = 40 + b
            data[i, 3] = x
            for t in range(4, seq_len):
                x = (a * x + b) % 32
                data[i, t] = x
        return torch.from_numpy(data)

    if task_name == "task1_xor_shift":
        # T2: Bitwise XOR-shift + parity automaton: emits [state, parity_tag, state, parity_tag, ...]
        for i in range(n_seqs):
            mask = int(rng.integers(1, 32))
            shift = int(rng.integers(1, 8))
            x = int(rng.integers(0, 32))
            data[i, 0] = 95
            data[i, 1] = 64 + mask
            data[i, 2] = 56 + shift
            data[i, 3] = x
            t = 4
            while t < seq_len:
                x = ((x ^ mask) + shift) % 32
                data[i, t] = x
                t += 1
                if t < seq_len:
                    data[i, t] = 100 + (bin(x).count("1") % 4)
                    t += 1
        return torch.from_numpy(data)

    if task_name == "task2_dyck_state":
        # T3: Deterministic stack push/pop world model:
        # Action tokens: 104..119 push value v=0..15; 120 pops and next token is popped value (0..15) or 31 if empty
        for i in range(n_seqs):
            stack: list[int] = []
            data[i, 0] = 95
            t = 1
            while t < seq_len:
                if len(stack) == 0 or (len(stack) < 5 and rng.random() < 0.6):
                    v = int(rng.integers(0, 16))
                    stack.append(v)
                    data[i, t] = 104 + v
                    t += 1
                else:
                    data[i, t] = 120
                    t += 1
                    if t < seq_len:
                        data[i, t] = stack.pop()
                        t += 1
        return torch.from_numpy(data)

    if task_name == "task3_cayley_walk":
        # T4: Non-abelian Dihedral group D_16 (32 elements: state = 16*f + r, r in 0..15, f in {0,1})
        # Generators: 121=rot+1, 122=rot+3, 123=right reflection (f -> 1-f), 124=rot-2
        for i in range(n_seqs):
            r = int(rng.integers(0, 16))
            f = int(rng.integers(0, 2))
            data[i, 0] = 95
            data[i, 1] = 16 * f + r
            t = 2
            while t < seq_len:
                g = int(rng.integers(0, 4))
                data[i, t] = 121 + g
                t += 1
                if g == 0:
                    r = (r + (1 if f == 0 else 15)) % 16
                elif g == 1:
                    r = (r + (3 if f == 0 else 13)) % 16
                elif g == 2:
                    f = 1 - f
                else:
                    r = (r + (14 if f == 0 else 2)) % 16
                if t < seq_len:
                    data[i, t] = 16 * f + r
                    t += 1
        return torch.from_numpy(data)

    raise ValueError("unknown Track A task: " + task_name)


# ---------------------------------------------------------------- Module Wrapping & Tap Helpers
def get_layer_module_specs(model: nn.Module, track: str) -> list[list[tuple[str, str, str]]]:
    """Return per-layer list of (full_name, attr_name, tap_key).

    Modules sharing identical input activations share the same tap_key (saving memory & compute!).
    """
    specs: list[list[tuple[str, str, str]]] = []
    if track == "A":
        for ell in range(len(model.layers)):
            specs.append([
                (f"layers.{ell}.q_proj", "q_proj", f"L{ell}.attn_in"),
                (f"layers.{ell}.k_proj", "k_proj", f"L{ell}.attn_in"),
                (f"layers.{ell}.v_proj", "v_proj", f"L{ell}.attn_in"),
                (f"layers.{ell}.o_proj", "o_proj", f"L{ell}.o_in"),
                (f"layers.{ell}.fc1", "fc1", f"L{ell}.mlp_in"),
                (f"layers.{ell}.fc2", "fc2", f"L{ell}.fc2_in"),
            ])
        return specs
    if track == "B":
        # Qwen2ForCausalLM: all 5 modules per layer have d_in = hidden_size (896) and exact per-layer param symmetry!
        layers = model.model.layers
        for ell in range(len(layers)):
            specs.append([
                (f"model.layers.{ell}.self_attn.q_proj", "self_attn.q_proj", f"L{ell}.attn_in"),
                (f"model.layers.{ell}.self_attn.v_proj", "self_attn.v_proj", f"L{ell}.attn_in"),
                (f"model.layers.{ell}.self_attn.o_proj", "self_attn.o_proj", f"L{ell}.o_in"),
                (f"model.layers.{ell}.mlp.gate_proj", "mlp.gate_proj", f"L{ell}.mlp_in"),
                (f"model.layers.{ell}.mlp.up_proj", "mlp.up_proj", f"L{ell}.mlp_in"),
            ])
        return specs
    raise ValueError("unknown track: " + track)


def get_parent_and_leaf(root: nn.Module, dotted: str) -> tuple[nn.Module, str]:
    parts = dotted.split(".")
    parent = root
    for p in parts[:-1]:
        parent = getattr(parent, p)
    return parent, parts[-1]


def unwrap_base_linear(mod: nn.Module) -> nn.Linear:
    if isinstance(mod, SOCALinearAdapter):
        return mod.base
    check(isinstance(mod, nn.Linear), f"expected nn.Linear, got {type(mod)}")
    return mod


def attach_adapters(
    model: nn.Module,
    layer_specs: list[list[tuple[str, str, str]]],
    rank_schedule: list[int],
    lora_alpha: float,
    projectors: dict[str, tuple[torch.Tensor | None, torch.Tensor | None]],
) -> tuple[dict[str, SOCALinearAdapter], int]:
    """Wrap target linears with SOCALinearAdapter according to rank_schedule; return (adapters, total_params)."""
    adapters: dict[str, SOCALinearAdapter] = {}
    total_params = 0
    for ell, mods in enumerate(layer_specs):
        r = rank_schedule[ell]
        for full_name, _, tap_key in mods:
            parent, leaf = get_parent_and_leaf(model, full_name)
            base = unwrap_base_linear(getattr(parent, leaf))
            proj_U, proj_s = projectors.get(tap_key, (None, None))
            ad = SOCALinearAdapter(base, rank=r, lora_alpha=lora_alpha, proj_U=proj_U, proj_s=proj_s)
            setattr(parent, leaf, ad)
            adapters[full_name] = ad
            if r > 0:
                total_params += r * (base.in_features + base.out_features)
    return adapters, total_params


@torch.no_grad()
def merge_and_detach_adapters(
    model: nn.Module,
    layer_specs: list[list[tuple[str, str, str]]],
    adapters: dict[str, SOCALinearAdapter],
) -> dict[str, torch.Tensor]:
    """Merge adapter deltas into base weights and restore plain nn.Linear modules."""
    deltas: dict[str, torch.Tensor] = {}
    for mods in layer_specs:
        for full_name, _, _ in mods:
            ad = adapters[full_name]
            dW = ad.merge_into_base()
            deltas[full_name] = dW.detach().cpu()
            parent, leaf = get_parent_and_leaf(model, full_name)
            setattr(parent, leaf, ad.base)
    return deltas


def _enable_act_ckpt(model: nn.Module) -> None:
    if hasattr(model, "activation_checkpointing_enable"):
        model.activation_checkpointing_enable(activation_checkpointing_kwargs={"use_reentrant": False})
    elif hasattr(model, "gradient_checkpointing_enable"):
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})


@torch.no_grad()
def collect_tap_grams(
    model: nn.Module,
    layer_specs: list[list[tuple[str, str, str]]],
    batches: list[torch.Tensor],
    device: torch.device,
    is_hf_model: bool = False,
) -> dict[str, torch.Tensor]:
    """One forward calibration pass computing exact empirical input Gram C = (1/N) X^T X per unique tap."""
    model.eval()
    tap_to_mod: dict[str, nn.Module] = {}
    for mods in layer_specs:
        for full_name, _, tap_key in mods:
            if tap_key not in tap_to_mod:
                parent, leaf = get_parent_and_leaf(model, full_name)
                tap_to_mod[tap_key] = getattr(parent, leaf)

    accum: dict[str, torch.Tensor] = {}
    counts: dict[str, int] = {}
    handles = []

    def make_hook(tk: str):
        def hook(_mod, inp, _out):
            x = inp[0].detach().float().reshape(-1, inp[0].shape[-1])
            gram = x.T @ x
            if tk not in accum:
                accum[tk] = gram
                counts[tk] = int(x.shape[0])
            else:
                accum[tk].add_(gram)
                counts[tk] += int(x.shape[0])
        return hook

    for tk, mod in tap_to_mod.items():
        handles.append(mod.register_forward_hook(make_hook(tk)))

    try:
        for batch in batches:
            inp = batch.to(device)
            if is_hf_model:
                model.model(input_ids=inp, use_cache=False)
            else:
                _ = model(inp)
    finally:
        for h in handles:
            h.remove()

    return {tk: (accum[tk] / max(counts[tk], 1)).contiguous() for tk in accum}


def collect_ewc_kronecker_fisher(
    model: nn.Module,
    layer_specs: list[list[tuple[str, str, str]]],
    batches: list[torch.Tensor],
    device: torch.device,
    is_hf_model: bool,
) -> tuple[dict[str, torch.Tensor], dict[str, torch.Tensor]]:
    """Estimate diagonal factors using token activations and loss gradients."""
    model.eval()
    c_in_acc: dict[str, torch.Tensor] = {}
    f_out_acc: dict[str, torch.Tensor] = {}
    counts: dict[str, int] = {}
    handles = []

    # Enable temporary grad on base weights only to trigger backward hooks cleanly
    mod_map: dict[str, nn.Linear] = {}
    for mods in layer_specs:
        for full_name, _, _ in mods:
            parent, leaf = get_parent_and_leaf(model, full_name)
            lin = unwrap_base_linear(getattr(parent, leaf))
            mod_map[full_name] = lin

    def make_fwd(name: str):
        def hook(_mod, inp, out):
            x = inp[0].detach().float().reshape(-1, inp[0].shape[-1])
            sq = x.pow(2).sum(dim=0)
            if name not in c_in_acc:
                c_in_acc[name] = sq
                counts[name] = int(x.shape[0])
            else:
                c_in_acc[name].add_(sq)
                counts[name] += int(x.shape[0])

            def bwd_tensor_hook(grad: torch.Tensor) -> None:
                g = grad.detach().float().reshape(-1, grad.shape[-1])
                gsq = g.pow(2).sum(dim=0)
                if name not in f_out_acc:
                    f_out_acc[name] = gsq
                else:
                    f_out_acc[name].add_(gsq)

            if out.requires_grad:
                out.register_hook(bwd_tensor_hook)

        return hook

    saved_req = {}
    for name, lin in mod_map.items():
        saved_req[name] = lin.weight.requires_grad
        lin.weight.requires_grad_(True)
        handles.append(lin.register_forward_hook(make_fwd(name)))

    try:
        for batch in batches:
            inp = batch.to(device)
            model.zero_grad(set_to_none=True)
            if is_hf_model:
                out = model(input_ids=inp, labels=inp, use_cache=False)
                loss = out.loss
            else:
                logits = model(inp[:, :-1])
                loss = F.cross_entropy(logits[:, 3:].reshape(-1, logits.shape[-1]), inp[:, 4:].reshape(-1))
            loss.backward()
            del loss
            if is_hf_model:
                del out
    finally:
        for h in handles:
            h.remove()
        model.zero_grad(set_to_none=True)
        for name, lin in mod_map.items():
            lin.weight.requires_grad_(saved_req[name])
    c_in_out = {n: (c_in_acc[n] / max(counts[n], 1)).detach() for n in c_in_acc}
    f_out_out = {n: (f_out_acc[n] / max(counts[n], 1)).detach() for n in f_out_acc}
    return f_out_out, c_in_out


# ---------------------------------------------------------------- Track A Runner
@torch.no_grad()
def eval_track_a(
    model: MiniWorldTransformer,
    eval_data: torch.Tensor,
    device: torch.device,
    batch_size: int = 64,
) -> tuple[float, float]:
    """Evaluate causal next-token CE loss and next-token accuracy (excluding prefix tokens 0..2)."""
    model.eval()
    total_loss = 0.0
    total_correct = 0
    total_toks = 0

    for start in range(0, len(eval_data), batch_size):
        batch = eval_data[start : start + batch_size].to(device)
        inp = batch[:, :-1]
        tgt = batch[:, 1:]
        logits = model(inp)

        # Score positions >= 3 (after domain prompt header tokens 0..2)
        sl_logits = logits[:, 3:, :].float()
        sl_tgt = tgt[:, 3:]
        loss = F.cross_entropy(sl_logits.reshape(-1, sl_logits.shape[-1]), sl_tgt.reshape(-1), reduction="sum")
        preds = sl_logits.argmax(dim=-1)
        total_loss += float(loss.item())
        total_correct += int((preds == sl_tgt).sum().item())
        total_toks += int(sl_tgt.numel())

    return total_loss / max(total_toks, 1), total_correct / max(total_toks, 1)


# ---------------------------------------------------------------- Track B: Real Cached Qwen2.5-0.5B
def load_track_b_domain_texts(n_train: int = 320, n_eval: int = 96) -> dict[str, tuple[list[str], list[str], dict[str, Any]]]:
    """Load 3 strictly offline, locally verified real-world domains with zero train/test leakage."""
    import pyarrow.parquet as pq

    check(NUMINA_PARQUET.exists(), f"missing cached NuminaMath-LEAN: {NUMINA_PARQUET}")
    check(GSM8K_TRAIN_PARQUET.exists() and GSM8K_TEST_PARQUET.exists(), "missing cached GSM8K parquets")

    # Domain 1: Lean 4 formal theorems + proofs (NuminaMath-LEAN)
    t_lean = pq.read_table(NUMINA_PARQUET, columns=["formal_statement", "formal_proof"])
    lean_texts: list[str] = []
    for i in range(len(t_lean)):
        fp = t_lean["formal_proof"][i].as_py()
        if fp and len(fp) >= 120 and fp.strip() not in lean_texts:
            lean_texts.append(fp.strip())
            if len(lean_texts) >= n_train + n_eval:
                break
    check(len(lean_texts) >= n_train + n_eval, "insufficient NuminaMath-LEAN proofs")
    lean_train = lean_texts[:n_train]
    lean_eval = lean_texts[n_train : n_train + n_eval]

    # Domain 2: GSM8K grade-school arithmetic reasoning (official disjoint train vs test splits)
    t_gsm_tr = pq.read_table(GSM8K_TRAIN_PARQUET, columns=["question", "answer"])
    t_gsm_ev = pq.read_table(GSM8K_TEST_PARQUET, columns=["question", "answer"])
    gsm_train = [
        f"Question: {t_gsm_tr['question'][i].as_py().strip()}\nSolution: {t_gsm_tr['answer'][i].as_py().strip()}"
        for i in range(min(n_train, len(t_gsm_tr)))
    ]
    gsm_eval = [
        f"Question: {t_gsm_ev['question'][i].as_py().strip()}\nSolution: {t_gsm_ev['answer'][i].as_py().strip()}"
        for i in range(min(n_eval, len(t_gsm_ev)))
    ]

    # Domain 3: CPython stdlib source code (strictly disjoint file split: top-level vs subpackages)
    stdlib_dir = Path(sysconfig.get_path("stdlib"))
    train_files = sorted(p for p in stdlib_dir.glob("*.py") if "test" not in p.name.lower())
    eval_files: list[Path] = []
    for sub in ("email", "urllib", "http", "json", "logging"):
        subdir = stdlib_dir / sub
        if subdir.is_dir():
            eval_files.extend(sorted(p for p in subdir.glob("*.py") if "test" not in p.name.lower()))
    check(len(train_files) >= 40 and len(eval_files) >= 15, "insufficient CPython stdlib source files")
    check(set(train_files).isdisjoint(set(eval_files)), "Python train/eval file leakage")

    def chunk_py_files(files: list[Path], target_n: int, chunk_chars: int = 1200) -> list[str]:
        chunks: list[str] = []
        for p in files:
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for off in range(0, max(len(txt) - 200, 1), chunk_chars):
                seg = txt[off : off + chunk_chars].strip()
                if len(seg) >= 200:
                    chunks.append(f"# File: {p.name}\n{seg}")
                    if len(chunks) >= target_n:
                        return chunks
        return chunks

    py_train = chunk_py_files(train_files, n_train)
    py_eval = chunk_py_files(eval_files, n_eval)
    check(len(py_train) >= n_train and len(py_eval) >= n_eval, "insufficient Python code chunks")

    return {
        "lean4_formal": (lean_train, lean_eval, {"source": str(NUMINA_PARQUET), "train_n": len(lean_train), "eval_n": len(lean_eval)}),
        "gsm8k_math": (gsm_train, gsm_eval, {"source": str(GSM8K_TRAIN_PARQUET), "train_n": len(gsm_train), "eval_n": len(gsm_eval)}),
        "python_code": (py_train, py_eval, {"source": str(stdlib_dir), "train_files": len(train_files), "eval_files": len(eval_files)}),
    }


def tokenize_packed_blocks(tokenizer: Any, texts: list[str], seq_len: int, max_blocks: int) -> torch.Tensor:
    """Pack domain texts into fixed-length non-overlapping token blocks (causal LM)."""
    eos = tokenizer.eos_token_id
    buf: list[int] = []
    blocks: list[list[int]] = []
    for txt in texts:
        ids = tokenizer(txt, add_special_tokens=False)["input_ids"]
        buf.extend(ids)
        buf.append(eos)
        while len(buf) >= seq_len:
            blocks.append(buf[:seq_len])
            buf = buf[seq_len:]
            if len(blocks) >= max_blocks:
                return torch.tensor(blocks, dtype=torch.long)
    check(len(blocks) >= 16, f"too few packed blocks ({len(blocks)})")
    return torch.tensor(blocks, dtype=torch.long)


@torch.no_grad()
def eval_track_b(model: nn.Module, eval_blocks: torch.Tensor, device: torch.device, batch_size: int = 4) -> float:
    model.eval()
    total_loss = 0.0
    total_toks = 0
    for start in range(0, len(eval_blocks), batch_size):
        batch = eval_blocks[start : start + batch_size].to(device)
        out = model(input_ids=batch, labels=batch, use_cache=False)
        n_tok = int(batch.shape[0] * (batch.shape[1] - 1))
        total_loss += float(out.loss.float().item()) * n_tok
        total_toks += n_tok
    return total_loss / max(total_toks, 1)


# ---------------------------------------------------------------- Preregistered Kill Gates
def aggregate_and_grade(
    results_by_arm: dict[str, list[dict[str, Any]]],
    min_paired_wins: int,
) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for arm, runs in results_by_arm.items():
        summary[arm] = {
            "mean_forgetting_pos": summary_stats([r["mean_forgetting_pos"] for r in runs]),
            "mean_forgetting_raw": summary_stats([r["mean_forgetting_raw"] for r in runs]),
            "final_avg_loss": summary_stats([r["final_avg_loss"] for r in runs]),
            "final_task_loss": summary_stats([r["final_task_loss"] for r in runs]),
            "final_task_gain": summary_stats([r["final_task_gain"] for r in runs]),
            "mean_abs_curvature_cos": summary_stats([r["mean_abs_curvature_cos"] for r in runs]),
        }
        if "final_avg_acc" in runs[0]:
            summary[arm]["final_avg_acc"] = summary_stats([r["final_avg_acc"] for r in runs])

    seq_runs = results_by_arm["seq_lora"]
    ewc_runs = results_by_arm["ewc_diag_lora"]
    rnd_runs = results_by_arm["rand_subspace_lora"]
    soca_runs = results_by_arm["soca_viterbi"]
    n_seeds = len(soca_runs)

    seq_f = summary["seq_lora"]["mean_forgetting_pos"]["mean"]
    soca_f = summary["soca_viterbi"]["mean_forgetting_pos"]["mean"]
    forget_reduction = seq_f / max(soca_f, 1e-6)

    wins_vs_seq = sum(s["final_avg_loss"] < b["final_avg_loss"] for s, b in zip(soca_runs, seq_runs))
    wins_vs_ewc = sum(s["final_avg_loss"] < b["final_avg_loss"] for s, b in zip(soca_runs, ewc_runs))
    wins_vs_rnd = sum(s["final_avg_loss"] < b["final_avg_loss"] for s, b in zip(soca_runs, rnd_runs))

    seq_gain = summary["seq_lora"]["final_task_gain"]["mean"]
    soca_gain = summary["soca_viterbi"]["final_task_gain"]["mean"]
    plasticity_ratio = soca_gain / seq_gain if seq_gain > 0 else None

    gates = {
        "gate1_forgetting_reduction_ge_3x": {
            "ratio": forget_reduction,
            "seq_lora_forget": seq_f,
            "soca_viterbi_forget": soca_f,
            "pass": bool(forget_reduction >= 3.0),
        },
        "gate2_beats_ewc_diag_paired": {
            "wins": wins_vs_ewc,
            "total": n_seeds,
            "required": min_paired_wins,
            "pass": bool(wins_vs_ewc >= min_paired_wins),
        },
        "gate3_beats_rand_subspace_null_paired": {
            "wins": wins_vs_rnd,
            "total": n_seeds,
            "required": min_paired_wins,
            "pass": bool(wins_vs_rnd >= min_paired_wins),
        },
        "gate4_plasticity_retention_ge_60pct": {
            "ratio": plasticity_ratio,
            "seq_lora_gain": seq_gain,
            "soca_viterbi_gain": soca_gain,
            "pass": bool(plasticity_ratio is not None and plasticity_ratio >= 0.60),
        },
        "diagnostic_wins_vs_seq_lora": {"wins": wins_vs_seq, "total": n_seeds},
    }
    if "soca_uniform" in results_by_arm:
        wins = sum(s["final_avg_loss"] < b["final_avg_loss"]
                   for s, b in zip(soca_runs, results_by_arm["soca_uniform"], strict=True))
        gates["diagnostic_wins_vs_uniform"] = {"wins": wins, "total": n_seeds}
    all_pass = all(
        gates[k]["pass"]
        for k in (
            "gate1_forgetting_reduction_ge_3x",
            "gate2_beats_ewc_diag_paired",
            "gate3_beats_rand_subspace_null_paired",
            "gate4_plasticity_retention_ge_60pct",
        )
    )
    return {"summary": summary, "kill_gates": gates, "verdict": "PASS" if all_pass else "FAIL"}


def check_splits(parts):
    sets = [set(map(tuple, block.tolist())) for block in parts]
    for i in range(len(parts)):
        for j in range(i):
            check(sets[i].isdisjoint(sets[j]), "overlapping sequences across splits")


def synthetic_splits(task, length, seed, smoke):
    n, m, v = (256, 128, 32) if smoke else (2048, 512, 128)
    pool = generate_track_a_dataset(task, 4 * (m + v), length, seed + 50)
    unique = list(dict.fromkeys(map(tuple, pool.tolist())))[:m + v]
    check(len(unique) == m + v, "insufficient unique holdout trajectories")
    held = set(unique)
    train = generate_track_a_dataset(task, 4 * n, length, seed + 10)
    rows = [row for row in train.tolist() if tuple(row) not in held][:n]
    check(len(rows) == n, "insufficient training trajectories")
    return torch.tensor(rows), torch.tensor(unique[m:]), torch.tensor(unique[:m])


def offline_splits(path):
    from transformers import AutoTokenizer
    tok = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
    domains = load_track_b_domain_texts(n_train=384, n_eval=96)
    splits = []
    for train, test, _ in domains.values():
        chunks = [train[:320], train[320:], test]
        for i, texts in enumerate(chunks):
            for prev in chunks[:i]:
                check(set(texts).isdisjoint(prev), "document overlap")
        splits.append(tuple(tokenize_packed_blocks(tok, texts, 256, cap)
                            for texts, cap in zip(chunks, (256, 32, 48), strict=True)))
    return list(domains), splits


def base_a(seed, device, smoke):
    length, depth, width, batch_size, steps = (32, 3, 64, 32, 30) if smoke else (48, 6, 128, 64, 180)
    tasks = ["task0_mod_affine", "task1_xor_shift", "task2_dyck_state", "task3_cayley_walk"]
    splits = [synthetic_splits(t, length, seed * 100 + i, smoke) for i, t in enumerate(tasks)]
    data = generate_track_a_dataset("base_background", 256 if smoke else 2048, length, seed * 100 + 1)
    model = MiniWorldTransformer(128, length, depth, width, 4, 2 * width).to(device)
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=0.01)
    rng = np.random.default_rng(seed * 1000 + 7)
    for _ in range(steps):
        batch = data[rng.integers(0, len(data), size=batch_size)].to(device)
        logits = model(batch[:, :-1])
        loss = F.cross_entropy(logits.reshape(-1, 128), batch[:, 1:].reshape(-1))
        opt.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
    opt.zero_grad(set_to_none=True)
    return model, tasks, splits, steps, steps * batch_size * (length - 1)


def evaluate(model, blocks, device, bs, hf):
    check(not any(isinstance(m, SOCALinearAdapter) for m in model.modules()), "unmerged evaluation")
    if hf:
        return [eval_track_b(model, b, device, bs) for b in blocks], []
    rows = [eval_track_a(model, b, device, bs) for b in blocks]
    return [x[0] for x in rows], [x[1] for x in rows]


def fit_task(model, train, indices, device, hf, lr, ewc, strength, adapters, expected):
    params = [p for p in model.parameters() if p.requires_grad]
    check(sum(p.numel() for p in params) == expected, "actual trainable count")
    opt = torch.optim.AdamW(params, lr=lr, weight_decay=0.0)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=len(indices), eta_min=lr * 0.1)
    model.train()
    for batches in indices:
        opt.zero_grad(set_to_none=True)
        for idx in batches:
            batch = train[idx].to(device)
            if hf:
                loss = model(input_ids=batch, labels=batch, use_cache=False).loss
            else:
                logits = model(batch[:, :-1])
                loss = F.cross_entropy(logits[:, 3:].reshape(-1, 128), batch[:, 4:].reshape(-1))
            (loss / len(batches)).backward()
        if strength and ewc.factors:
            (strength * ewc.penalty(adapters)).backward()
        torch.nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
        opt.step()
        sched.step()
    check(sched.last_epoch == len(indices), "step count")
    opt.zero_grad(set_to_none=True)


def run_arm(model, device, cfg, splits, seed, arm, strength, base_losses, indices):
    hf = cfg["track"] == "B"
    bs, rank, ridge = cfg["batch_size"], cfg["r_bar"], cfg["a_ridge"]
    specs = get_layer_module_specs(model, cfg["track"])
    depth = len(specs)
    sketches = {}
    expected = 0
    for mods in specs:
        for name, _, tap in mods:
            layer = model.get_submodule(name)
            d = layer.in_features
            expected += rank * (d + layer.out_features)
            sketches[tap] = CurvatureSketch(d, 192 if hf else d // 2)
    check(expected == (3096576 if hf else 86016 if rank == 8 else 10752), "adapter dimensions")
    null_rng = torch.Generator(device=device).manual_seed(seed * 997 + (29 if hf else 13))
    ewc = EWCKroneckerDiag()
    previous = None
    losses, accuracy, cosines, plans = [], [], [], []
    train, valid, test = zip(*splits)
    for t, data in enumerate(train):
        cal = list(data[:bs * (6 if hf else 4)].split(bs))
        inputs = cal if hf else [x[:, :-1] for x in cal]
        ks, means, maxima = [1.] * depth, [0.] * depth, [0.] * depth
        if t:
            grams = collect_tap_grams(model, specs, inputs, device, hf)
            for i, mods in enumerate(specs):
                taps = sorted({tk for _, _, tk in mods})
                values = [sketches[k].schur_free_capacity(grams[k], ridge) for k in taps]
                ks[i] = statistics.mean(x[0] for x in values)
                means[i] = statistics.mean(x[1] for x in values)
                maxima[i] = statistics.mean(max(ridge / 4, sketches[k].tail_max /
                                                 max(sketches[k].hbar, 1e-12)) for k in taps)
            del grams
        ranks = [rank] * depth
        if t and arm in ("soca_viterbi", "soca_tail_max"):
            leak = maxima if arm == "soca_tail_max" else means
            ranks, _ = viterbi_allocate_ranks(ks, leak, tuple(cfg["rank_alphabet"]), depth * rank, rank)
        plans.append(dict(ranks=ranks, kappa=ks, mean_risk=means, max_risk=maxima))
        filters = {}
        if t and (arm.startswith("soca_") or arm == "rand_subspace_lora"):
            filters = {k: s.projector_factors(ridge, arm == "rand_subspace_lora", null_rng)
                       for k, s in sketches.items()}
        seed_everything(seed * 101 + t)
        adapters, count = attach_adapters(model, specs, ranks, cfg["lora_alpha"], filters)
        check(count == expected, "adapter budget")
        fit_task(model, data, indices[t], device, hf, cfg["lr"], ewc, strength, adapters, expected)
        current = merge_and_detach_adapters(model, specs, adapters)
        del adapters, filters
        if previous is not None:
            sums = np.zeros(3)
            for mods in specs:
                for name, _, tap in mods:
                    sums += sketches[tap].metric_inner_and_norm_sq(previous[name].to(device), current[name].to(device))
            check(sums[1] * sums[2] > 0, "undefined curvature cosine")
            cosines.append(float(sums[0] / math.sqrt(sums[1] * sums[2])))
        previous = current
        if t + 1 < len(train):
            # Same calibration examples and passes for every arm. Only EWC uses the factors.
            fo, ci = collect_ewc_kronecker_fisher(model, specs, cal, device, hf)
            if strength:
                ewc.accumulate(fo, ci)
            grams = collect_tap_grams(model, specs, inputs, device, hf)
            for tap, gram in grams.items():
                sketches[tap].update_from_gram(gram)
            del grams, gram
        row, acc = evaluate(model, test, device, bs, hf)
        losses.append(row)
        accuracy.append(acc)
        print(seed, arm, t, row, flush=True)
    val, _ = evaluate(model, valid, device, bs, hf)
    drift = [losses[-1][j] - losses[j][j] for j in range(len(train) - 1)]
    return dict(seed=seed, expected_adapter_params=expected, lambda_ewc=strength,
                base_task_losses=base_losses, loss_matrix=losses, validation_losses=val,
                mean_forgetting_pos=statistics.mean(max(0., x) for x in drift),
                mean_forgetting_raw=statistics.mean(drift), final_avg_loss=statistics.mean(losses[-1]),
                final_task_loss=losses[-1][-1], final_task_gain=base_losses[-1] - losses[-1][-1],
                plans=plans, curvature_cos=cosines, mean_abs_curvature_cos=statistics.mean(map(abs, cosines)),
                **({} if hf else dict(acc_matrix=accuracy, final_avg_acc=statistics.mean(accuracy[-1]))))


def run_track(track, seeds, smoke, path, ablate, device):
    hf = track == "B"
    if hf:
        from transformers import AutoModelForCausalLM
        tasks, splits = offline_splits(path)
        if smoke:
            return dict(status="packing_only", shapes=[[list(x.shape) for x in p] for p in splits])
        model = AutoModelForCausalLM.from_pretrained(str(path), dtype=torch.bfloat16,
                                                    local_files_only=True).to(device)
        _enable_act_ckpt(model)
        check(model.dtype == torch.bfloat16 and model.is_gradient_checkpointing, "BF16 checkpointing")
        base = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    steps, bs, ga = (75, 4, 2) if hf else (35, 32, 1) if smoke else (220, 64, 1)
    rank = 4 if smoke else 8
    cfg = dict(track=track, seeds=seeds, task_steps=steps, batch_size=bs, grad_accum=ga,
               r_bar=rank, rank_alphabet=[i * rank // 2 for i in range(5)], a_ridge=0.02,
               lora_alpha=2*rank, lr=3e-4 if hf else 4e-3, data={})
    if hf:
        cfg["model_snapshot"] = path.name
    grid = EWC_GRID[track]
    arms = ["seq_lora", "rand_subspace_lora", "soca_viterbi"]
    if ablate:
        arms += ["soca_uniform", "soca_tail_max"]
    strengths = {f"ewc_{v:g}": v for v in grid}
    results = {a: [] for a in arms + list(strengths)}
    total_steps = total_tokens = 0
    for seed in seeds:
        seed_everything(seed)
        if not hf:
            model, tasks, splits, nstep, ntok = base_a(seed, device, smoke)
            total_steps += nstep
            total_tokens += ntok
            base = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        cfg["tasks"] = tasks
        model.requires_grad_(False)
        model.load_state_dict(base)
        base_losses, _ = evaluate(model, [p[2] for p in splits], device, bs, hf)
        indices = []
        records = []
        for i, parts in enumerate(splits):
            check_splits(parts)
            rng = np.random.default_rng(seed * (20000 if hf else 10000) + i * 100 + (5 if hf else 3))
            sample = rng.integers(0, len(parts[0]), size=(steps, ga, bs))
            indices.append(sample)
            records.append(dict(shapes=[list(x.shape) for x in parts],
                                sha256=[hashlib.sha256(x.numpy().tobytes()).hexdigest() for x in parts],
                                indices_sha256=hashlib.sha256(sample.tobytes()).hexdigest()))
        cfg["data"][seed] = records
        for arm in results:
            model.load_state_dict(base)
            row = run_arm(model, device, cfg, splits, seed, arm, strengths.get(arm, 0.), base_losses, indices)
            results[arm].append(row)
            total_steps += steps * len(tasks)
            total_tokens += steps * ga * bs * sum(p[0].shape[1] - (1 if hf else 4) for p in splits)
            gc.collect()
            if hf:
                torch.cuda.empty_cache()
    validation = {a: statistics.mean(statistics.mean(r["validation_losses"]) for r in results[a])
                  for a in strengths}
    chosen = min(validation, key=validation.get)
    cfg.update(ewc_validation=validation, selected_lambda=strengths[chosen])
    results["ewc_diag_lora"] = results.pop(chosen)
    for rows in results.values():
        check([r["seed"] for r in rows] == seeds, "seed mismatch")
    agg = aggregate_and_grade(results, len(seeds) - int(not hf and len(seeds) >= 5))
    return dict(config=cfg, total_tokens=total_tokens, total_steps=total_steps, runs_by_arm=results, **agg)


# ---------------------------------------------------------------- Main Guarded Entrypoint
def parse_seeds(raw: str) -> list[int]:
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description="SOCA + Viterbi Continual World-Model Benchmark")
    parser.add_argument("--track", choices=("A", "B", "all"), default="all")
    parser.add_argument("--seeds-a", default="17,29,43,71,101")
    parser.add_argument("--seeds-b", default="17,29,43")
    parser.add_argument("--model-path", default=str(DEFAULT_QWEN_SNAPSHOT))
    parser.add_argument("--include-ablations", action="store_true", default=False)
    parser.add_argument("--smoke-cpu", action="store_true", default=False, help="Fast CPU-only dry smoke test (ZERO GPU usage)")
    args = parser.parse_args()

    os.environ["HF_HUB_OFFLINE"] = "1"
    torch.set_num_threads(2)

    if args.smoke_cpu:
        device = torch.device("cpu")
        verdict_file = RECEIPTS_DIR / "CPU_SMOKE_VERDICT.json"
        seeds_a = [17]
        seeds_b = [17]
        nvml_enabled = False
    else:
        check(os.getenv("ALETHEIA_RESOURCE_GUARD_ACTIVE") == "1", "run via run_guarded.sh")
        check(torch.cuda.is_available(), "CUDA required for GPU benchmark (pass --smoke-cpu for CPU dry test)")
        check(os.getenv("PYTORCH_CUDA_ALLOC_CONF") == "expandable_segments:True", "set PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True")
        device = torch.device("cuda:0")
        torch.cuda.set_per_process_memory_fraction(min(0.70, 5700 * 2**20 / torch.cuda.get_device_properties(0).total_memory))
        torch.cuda.reset_peak_memory_stats()
        verdict_file = VERDICT_PATH
        seeds_a = parse_seeds(args.seeds_a)
        seeds_b = parse_seeds(args.seeds_b)
        nvml_enabled = True

    doc: dict[str, Any] = json.loads(verdict_file.read_text(encoding="utf-8")) if verdict_file.exists() else {}
    run_key = f"soca_{args.track}" + ("_cpu_smoke" if args.smoke_cpu else "_gpu")
    entry: dict[str, Any] = {
        "status": "running",
        "script_sha256": sha256_file(Path(__file__)),
        "torch": torch.__version__,
        "cuda": torch.version.cuda if not args.smoke_cpu else "disabled_cpu_smoke",
        "device": torch.cuda.get_device_name(0) if not args.smoke_cpu else "cpu",
        "started_utc": time.strftime("%FT%TZ", time.gmtime()),
        "hf_hub_offline": os.environ.get("HF_HUB_OFFLINE"),
        "tracks": {},
    }
    doc[run_key] = entry
    atomic_write_json(verdict_file, doc)

    meter = NVMLMeter(enabled=nvml_enabled)
    meter.start()
    tot_tokens = 0
    tot_steps = 0

    for track in ("A", "B"):
        if args.track in (track, "all"):
            seeds = seeds_a if track == "A" else seeds_b
            check(len(set(seeds)) == len(seeds) > 0, "seeds must be unique")
            result = run_track(track, seeds, args.smoke_cpu, Path(args.model_path),
                               track == "A" or args.include_ablations, device)
            entry["tracks"][track] = result
            tot_tokens += result.get("total_tokens", 0)
            tot_steps += result.get("total_steps", 0)
            atomic_write_json(verdict_file, doc)

    entry["telemetry"] = meter.finish(run_key, tot_tokens, tot_steps)
    if not args.smoke_cpu:
        entry["peak_allocated_mib"] = torch.cuda.max_memory_allocated() / (2**20)
        entry["peak_reserved_mib"] = torch.cuda.max_memory_reserved() / (2**20)
    else:
        entry["peak_allocated_mib"] = 0.0
        entry["peak_reserved_mib"] = 0.0

    # Fsync BEFORE teardown!
    entry["status"] = "flushed_before_teardown"
    atomic_write_json(verdict_file, doc)

    gc.collect()
    if not args.smoke_cpu:
        torch.cuda.empty_cache()
        torch.cuda.synchronize()
        entry["exit_allocated_bytes"] = int(torch.cuda.memory_allocated())
        mem_ok = (
            entry["exit_allocated_bytes"] == 0
            and max(entry["peak_reserved_mib"], entry["telemetry"]["sampled_device_peak_mib"]) < 6656.0
        )
    else:
        entry["exit_allocated_bytes"] = 0
        mem_ok = True

    entry["finished_utc"] = time.strftime("%FT%TZ", time.gmtime())
    entry["status"] = "complete" if mem_ok else "resource_failure"
    atomic_write_json(verdict_file, doc)

    print(
        json.dumps(
            {
                "run_key": run_key,
                "status": entry["status"],
                "exit_allocated_bytes": entry["exit_allocated_bytes"],
                "peak_allocated_mib": round(entry["peak_allocated_mib"], 2),
                "peak_reserved_mib": round(entry["peak_reserved_mib"], 2),
                "track_A_verdict": entry["tracks"].get("A", {}).get("verdict"),
                "track_B_verdict": entry["tracks"].get("B", {}).get("verdict", entry["tracks"].get("B", {}).get("status")),
                "verdict_file": str(verdict_file),
            },
            indent=2,
        ),
        flush=True,
    )
    check(mem_ok, "GPU memory postcondition failed (exit_allocated_bytes != 0 or peak VRAM >= 6.5 GiB)")


if __name__ == "__main__":
    main()
