#!/usr/bin/env python3
"""Six tied attention models on graph equilibria. Run GPU jobs via run_guarded.sh."""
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

ARMS = ("std_mha", "std_mha_prenorm", "kf_rev_attn", "hsa_ungated", "hsa_conservative", "hsa_gated")
GATED = ("hsa_conservative", "hsa_gated")
EVAL_DEPTHS = (6, 12, 24, 48)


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
    check(bool(values) and all(map(math.isfinite, values)), "invalid summary data")
    clean = list(map(float, values))
    n = len(clean)
    if n == 0:
        return {"n": 0, "mean": float("nan"), "sd": 0.0, "ci95": [float("nan"), float("nan")]}
    mu = float(statistics.mean(clean))
    if n < 2:
        return {"n": n, "mean": mu, "sd": 0.0, "ci95": [mu, mu]}
    sd = float(statistics.stdev(clean))
    t_crit = {2: 12.7062, 3: 4.30265, 4: 3.18245, 5: 2.77645, 6: 2.57058, 8: 2.36462}.get(n, 1.96)
    delta = t_crit * sd / math.sqrt(n)
    return {"n": n, "mean": mu, "sd": sd, "ci95": [mu - delta, mu + delta]}


# ---------------------------------------------------------------- NVML Telemetry Meter
class NVMLMeter:
    """Direct NVML C API telemetry (50 ms polling, trapezoidal Joules & peak device MiB)."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.samples: list[tuple[int, int, int]] = []
        self.poll_error = None
        self.done = threading.Event()
        self.worker: threading.Thread | None = None
        self.lib = None
        self.dev = ct.c_void_p()
        self.t0_ns = 0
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
            self.poll_error = exc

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
        if self.poll_error:
            raise self.poll_error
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
            "energy_j_per_step": joules / steps,
            "scope": "Whole GPU, includes setup and evaluation, no idle subtraction. Steps count optimizer updates.",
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


def norm_upper(matrix: torch.Tensor, skew: bool = False) -> torch.Tensor:
    """Schatten-32 upper bound for a real symmetric or skew matrix.

    For normal matrices ||A^16||_F^2 = sum sigma_i^32. Each nonzero
    singular value of a skew matrix occurs at least twice. Scale first
    to keep powers in range and avoid synchronizing a CUDA eigensolver.
    """
    scale = torch.linalg.vector_norm(matrix, dim=(-2, -1), keepdim=True).clamp_min(1e-12)
    power = matrix / scale
    for _ in range(4):
        power = power @ power
    total = power.square().sum(dim=(-2, -1)) / (2 if skew else 1)
    return scale[..., 0, 0] * total.clamp_min(1e-32).pow(1 / 32)


def sharp_ceiling(h: float, m: float, rho: float, gamma: float) -> float:
    """Return sqrt(12) times the allowed skew norm with slack on its square."""
    check(h > 0 and m > 0 and rho >= 0 and 0 < gamma < 1, "invalid gate")
    beta_sq = 2 * m / h - m * m - m * rho
    check(beta_sq > 0, "no strict stability budget")
    return math.sqrt(12 * gamma * beta_sq)


# ---------------------------------------------------------------- Attention Operators (Matched Params!)
class MatchedAttentionCore(nn.Module):
    """Unified parameter container guaranteeing bit-exact integer parameter parity across all arms.

    Parameters:
      W_Q, W_K, W_V, W_O : (D, D) each
      head_alpha         : (H,)
    Total: 4 * D^2 + H parameters in EVERY arm.
    """

    def __init__(
        self,
        arm: str,
        d_model: int,
        n_heads: int,
        step_h: float,
        damp_m: float,
        rho_pot: float,
        gate_gamma: float = 0.90,
    ) -> None:
        super().__init__()
        check(arm in ARMS, f"unknown arm {arm}")
        check(d_model % n_heads == 0, "d_model must be divisible by n_heads")
        check(n_heads % 2 == 0, "n_heads must be even for 50/50 Hodge split")
        self.arm = arm
        self.d_model = d_model
        self.n_heads = n_heads
        self.d_head = d_model // n_heads
        self.n_pot = n_heads // 2
        self.n_curl = n_heads // 2
        self.inv_sqrt_dh = 1.0 / math.sqrt(self.d_head)

        self.step_h = float(step_h)
        self.damp_m = float(damp_m)
        self.rho_pot = float(rho_pot)
        self.gate_gamma = float(gate_gamma)

        self.w_max = sharp_ceiling(step_h, damp_m, rho_pot, gate_gamma)

        if arm == "hsa_conservative":
            check(step_h * (2 * damp_m + rho_pot) < 2, "invalid conservative gate")
            beta_sq = (2*damp_m/step_h - damp_m**2) * (
                1 - step_h*rho_pot / (2*(1 - step_h*damp_m)))
            self.w_max = math.sqrt(12 * gate_gamma * beta_sq)

        scale = 1.0 / math.sqrt(d_model)
        self.W_Q = nn.Parameter(torch.empty(d_model, d_model))
        self.W_K = nn.Parameter(torch.empty(d_model, d_model))
        self.W_V = nn.Parameter(torch.empty(d_model, d_model))
        self.W_O = nn.Parameter(torch.empty(d_model, d_model))
        self.head_alpha = nn.Parameter(torch.zeros(n_heads))

        nn.init.normal_(self.W_Q, std=scale)
        nn.init.normal_(self.W_K, std=scale)
        nn.init.normal_(self.W_V, std=scale)
        nn.init.normal_(self.W_O, std=scale)

    def _compute_sym_psd_channel_map(self, Wv_slice: torch.Tensor, Wo_slice: torch.Tensor) -> torch.Tensor:
        """Exact symmetric PSD channel operator M_pot = (D/(2*d_s)) (Wv Wv^T + Wo^T Wo), clamped <= rho_pot."""
        d_s = Wv_slice.shape[1]
        M_raw = 0.5 * (float(self.d_model) / float(d_s)) * (Wv_slice @ Wv_slice.T + Wo_slice.T @ Wo_slice)
        M_raw = 0.5 * (M_raw + M_raw.T)
        lam_max = norm_upper(M_raw)
        scale = torch.clamp(self.rho_pot / (lam_max + 1e-6), max=1.0)
        return M_raw * scale

    def _compute_sym_curl_channel_map(self, Wv_h: torch.Tensor, Wo_h: torch.Tensor) -> torch.Tensor:
        """Exact symmetric channel operator M_curl = 0.5 * (Wv Wo + Wo^T Wv^T) = M_curl^T (O(1) spectral init)."""
        M = Wv_h @ Wo_h
        return 0.5 * (M + M.T)

    def channels(self, diagnostics: bool):
        """Only the spatial matrices vary with depth."""
        if self.arm.startswith("std_mha"):
            return None
        dp = self.d_model if self.arm == "kf_rev_attn" else self.n_pot * self.d_head
        pot = self._compute_sym_psd_channel_map(self.W_V[:, :dp], self.W_O[:dp])
        curl = []
        for i in range(dp, self.d_model, self.d_head):
            j = i + self.d_head
            M = self._compute_sym_curl_channel_map(self.W_V[:, i:j], self.W_O[i:j])
            bound = norm_upper(M) if diagnostics or self.arm in GATED else None
            curl.append((M, bound))
        return pot, curl

    def forward(
        self,
        X: torch.Tensor,
        channels,
        X_qk: torch.Tensor,
        return_diag: bool = False,
    ) -> tuple[torch.Tensor, dict[str, torch.Tensor] | None]:
        B, N, D = X.shape
        H, dh = self.n_heads, self.d_head

        Q = (X_qk @ self.W_Q).view(B, N, H, dh).transpose(1, 2)  # (B, H, N, dh)
        K = (X_qk @ self.W_K).view(B, N, H, dh).transpose(1, 2)  # (B, H, N, dh)

        if self.arm.startswith("std_mha"):
            values = X_qk if self.arm == "std_mha_prenorm" else X
            V = (values @ self.W_V).view(B, N, H, dh).transpose(1, 2)  # (B, H, N, dh)
            logits = torch.matmul(Q, K.transpose(-1, -2)) * self.inv_sqrt_dh  # (B, H, N, N)
            A_heads = F.softmax(logits, dim=-1)
            w_h = F.softmax(self.head_alpha, dim=0)  # (H,)
            g_h = (float(H) * w_h).view(1, H, 1, 1)
            out_h = torch.matmul(A_heads, V) * g_h  # (B, H, N, dh)
            out_cat = out_h.transpose(1, 2).contiguous().view(B, N, D)
            delta = out_cat @ self.W_O
            diag = None
            if return_diag:
                A_mix = torch.sum(A_heads * w_h.view(1, H, 1, 1), dim=1)  # (B, N, N)
                diag = {"A_eff": A_mix.detach(), "w_curl": torch.zeros(B, device=X.device), "gate": torch.ones(B, device=X.device)}
            return delta, diag

        if self.arm == "kf_rev_attn":
            # Symmetric PSD logits per head: S^(h) = (Q_h Q_h^T + K_h K_h^T) / (2 sqrt(dh))
            S_h = 0.5 * self.inv_sqrt_dh * (
                torch.matmul(Q, Q.transpose(-1, -2)) + torch.matmul(K, K.transpose(-1, -2))
            )
            S_h = 0.5 * (S_h + S_h.transpose(-1, -2))
            log_w = F.log_softmax(self.head_alpha, dim=0).view(1, H, 1, 1)
            # Pre-normalized kernel fusion in log-space: softmax_j(LSE_h(log w_h + S^(h)))
            L_mix = torch.logsumexp(S_h + log_w, dim=1)  # (B, N, N), exact symmetric!
            A_pot = F.softmax(L_mix, dim=-1)  # (B, N, N), provably reversible!
            M_pot = channels[0]
            diff_X = X - torch.matmul(A_pot, X)  # (I - A_pot) X
            delta = -torch.matmul(diff_X, M_pot)
            diag = None
            if return_diag:
                diag = {"A_eff": A_pot.detach(), "w_curl": torch.zeros(B, device=X.device), "gate": torch.ones(B, device=X.device)}
            return delta, diag

        # Hodge-Split Attention: hsa_ungated or hsa_gated
        hp = self.n_pot
        Q_p, K_p = Q[:, :hp], K[:, :hp]  # (B, hp, N, dh)
        Q_c, K_c = Q[:, hp:], K[:, hp:]  # (B, hc, N, dh)

        # Bank 1: Pre-Normalized Kernel-Fused Reversible Potential Heads
        S_p = 0.5 * self.inv_sqrt_dh * (
            torch.matmul(Q_p, Q_p.transpose(-1, -2)) + torch.matmul(K_p, K_p.transpose(-1, -2))
        )
        S_p = 0.5 * (S_p + S_p.transpose(-1, -2))
        log_wp = F.log_softmax(self.head_alpha[:hp], dim=0).view(1, hp, 1, 1)
        L_mix = torch.logsumexp(S_p + log_wp, dim=1)  # (B, N, N), symmetric!
        A_pot = F.softmax(L_mix, dim=-1)

        # A common scalar preserves detailed balance. Clipping individual degrees would break it.
        log_d = torch.logsumexp(L_mix, dim=-1)
        log_d_centered = log_d - log_d.mean(dim=-1, keepdim=True)
        d_half = torch.exp(0.5 * log_d_centered)  # (B, N)
        d_inv_half = torch.exp(-0.5 * log_d_centered)  # (B, N)
        u_dir = d_half / torch.linalg.vector_norm(d_half, dim=-1, keepdim=True)  # (B, N), unit norm

        M_pot = channels[0]
        delta_pot = -torch.matmul(X - torch.matmul(A_pot, X), M_pot)

        # Bank 2: D-Metric Skew-Symmetric Curl Heads
        # Exact D-tangent projection P_D = I - u_dir u_dir^T guarantees:
        #   (1) exact D-skew symmetry <X, K_D X M_curl>_D = 0,
        #   (2) K_D 1 = 0, (3) d^T K_D = 0, (4) ||K_D||_{D->D} = ||K_tilde||_2 (no 1/d_min blowup!).
        logits_c = torch.matmul(Q_c, K_c.transpose(-1, -2)) * self.inv_sqrt_dh  # (B, hc, N, N)
        A_c = F.softmax(logits_c, dim=-1)
        K_raw = 0.5 * (A_c - A_c.transpose(-1, -2))  # (B, hc, N, N), skew-symmetric!

        # Project K_raw onto P_D K_raw P_D in O(N^2) without forming dense P_D:
        #   (P_D K P_D) = K - u (u^T K) - (K u) u^T  (since u^T K u = 0 for skew K!)
        u_exp = u_dir.unsqueeze(1)  # (B, 1, N)
        Ku = torch.matmul(K_raw, u_exp.unsqueeze(-1))  # (B, hc, N, 1)
        uTK = torch.matmul(u_exp.unsqueeze(-2), K_raw)  # (B, hc, 1, N)
        K_tilde = K_raw - torch.matmul(u_exp.unsqueeze(-1), uTK) - torch.matmul(Ku, u_exp.unsqueeze(-2))
        K_tilde = 0.5 * (K_tilde - K_tilde.transpose(-1, -2))  # enforce exact fp32 skew!

        need_bound = self.arm in GATED or return_diag
        if need_bound:
            k_spec_heads = norm_upper(K_tilde, skew=True)

        # Compute channel operators M_curl_c and total curl norm w_curl
        g_curl = F.softplus(self.head_alpha[hp:] + 1.0)  # (hc,) > 0, O(1) initial curl gain
        curl_terms: list[torch.Tensor] = []
        w_curl_total = torch.zeros(B, device=X.device, dtype=X.dtype)

        # Transform X once into D^{1/2}-whitened space for D-skew action K_D X = D^{-1/2} K_tilde (D^{1/2} X)
        X_w = X * d_half.unsqueeze(-1)  # (B, N, D)

        for idx, (M_c, m_spec_c) in enumerate(channels[1]):
            if need_bound:
                w_curl_total = w_curl_total + g_curl[idx] * math.sqrt(12.0) * k_spec_heads[:, idx] * m_spec_c
            KX_w = torch.matmul(K_tilde[:, idx], X_w) * d_inv_half.unsqueeze(-1)  # K_D X
            curl_terms.append(g_curl[idx] * torch.matmul(KX_w, M_c))

        delta_curl_raw = sum(curl_terms[1:], curl_terms[0])

        if self.arm in GATED:
            gate = torch.clamp(self.w_max / (w_curl_total + 1e-8), max=1.0)  # (B,)
        else:
            gate = torch.ones(B, device=X.device, dtype=X.dtype)

        delta = delta_pot + gate.view(B, 1, 1) * delta_curl_raw
        diag = None
        if return_diag:
            # Effective spatial operator on A_pot (reversible) + curl diagnostics
            diag = {
                "A_eff": A_pot.detach(),
                "w_curl": (gate * w_curl_total).detach(),
                "w_curl_raw": w_curl_total.detach(),
                "gate": gate.detach(),
            }
        return delta, diag


class LoopedHodgeTransformer(nn.Module):
    """Weight-tied looped Transformer sharing identical encoder, norm, loop dynamics & readout across arms."""

    def __init__(
        self,
        arm: str,
        in_dim: int,
        out_dim: int,
        d_model: int = 64,
        n_heads: int = 4,
        step_h: float = 0.4,
        damp_m: float = 0.30,
        rho_pot: float = 1.4,
    ) -> None:
        super().__init__()
        self.arm = arm
        self.d_model = d_model
        self.n_heads = n_heads
        self.step_h = float(step_h)
        self.damp_m = float(damp_m)
        self.rho_pot = float(rho_pot)

        self.enc = nn.Linear(in_dim, d_model)
        self.norm_qk = nn.LayerNorm(d_model)
        self.attn = MatchedAttentionCore(
            arm=arm,
            d_model=d_model,
            n_heads=n_heads,
            step_h=step_h,
            damp_m=damp_m,
            rho_pot=rho_pot,
        )
        self.readout = nn.Linear(d_model, out_dim)

    def forward(
        self,
        Z: torch.Tensor,
        depth: int,
        return_metrics: bool = False,
    ) -> tuple[torch.Tensor, dict[str, float]]:
        X_in = self.enc(Z)
        X = X_in
        last_diag: dict[str, torch.Tensor] | None = None
        rel_step_res = 0.0
        max_state_norm = 0.0

        channels = self.attn.channels(return_metrics)
        for t in range(depth):
            X_qk = self.norm_qk(X if self.arm == "std_mha_prenorm" else X + X_in)
            want_diag = return_metrics and (t == depth - 1)
            delta, diag = self.attn(X, channels, X_qk, return_diag=want_diag)
            X_next = X + self.step_h * (-self.damp_m * (X - X_in) + delta)
            if return_metrics:
                if t == depth - 1:
                    diff_norm = torch.linalg.norm(X_next - X, dim=(-2, -1))
                    cur_norm = torch.linalg.norm(X_next, dim=(-2, -1)) + 1e-8
                    rel_step_res = float((diff_norm / cur_norm).mean().item())
                    last_diag = diag
                sn = float(torch.linalg.norm(X_next, dim=(-2, -1)).mean().item())
                if sn > max_state_norm:
                    max_state_norm = sn
            X = X_next

        out = self.readout(X)
        metrics: dict[str, float] = {}
        if return_metrics and last_diag is not None:
            A_eff = last_diag["A_eff"]  # (B, N, N)
            kolm_gap = compute_max_kolmogorov_gap(A_eff)
            metrics = {
                "rel_step_residual": rel_step_res,
                "max_state_norm": max_state_norm,
                "kolm_3cycle_gap": kolm_gap,
                "mean_w_curl": float(last_diag["w_curl"].mean().item()),
                "mean_gate": float(last_diag["gate"].mean().item()),
            }
        return out, metrics


@torch.no_grad()
def compute_max_kolmogorov_gap(A: torch.Tensor) -> float:
    """Exact max_{i,j,k} |A_ij A_jk A_ki - A_ik A_kj A_ji| averaged across batch (subsampled to N<=12)."""
    B, N, _ = A.shape
    M = min(N, 12)
    As = A[: min(B, 16), :M, :M]
    # Vectorized 3-cycle tensor: fwd[b,i,j,k] = A[b,i,j] * A[b,j,k] * A[b,k,i]
    fwd = As.unsqueeze(3) * As.unsqueeze(1) * As.transpose(1, 2).unsqueeze(2)
    rev = As.unsqueeze(2) * As.transpose(1, 2).unsqueeze(1) * As.transpose(1, 2).unsqueeze(3)
    gaps = torch.amax(torch.abs(fwd - rev), dim=(1, 2, 3))
    return float(gaps.mean().item())


def estimate_attn_macs_per_step(arm: str, n_tokens: int, d_model: int, n_heads: int,
                                batch: int, depth: int) -> float:
    """Forward matrix products per example per loop, amortizing shared channel work."""
    n, d, c = n_tokens, d_model, n_heads // 2
    if arm.startswith("std_mha"):
        return 4 * n * d**2 + 2 * n**2 * d
    if arm == "kf_rev_attn":
        return 3 * n * d**2 + 3 * n**2 * d + 6 * d**3 / (batch * depth)
    # Q,K, potential and c curl maps. Two matvecs and two outer products per projection.
    base = (3+c) * n*d**2 + (2.5+c) * n**2*d + 4*c*n**2
    # Gram maps and channel norm powers once per batch. Four powers per spatial skew.
    gated = arm in GATED
    return base + (5.5 + 4*c*gated)*d**3 / (batch*depth) + 4*c*n**3*gated


# ---------------------------------------------------------------- Synthetic Regimes (A & B)
def generate_regime_a_dataset(
    n_samples: int,
    n_nodes: int,
    seed: int,
    screen_lambda: float = 0.22,
    hub_max: float = 3.0,
) -> tuple[torch.Tensor, torch.Tensor]:
    """Regime A: Irregular multi-scale undirected graph screened harmonic equilibrium.

    Ground truth: (lambda I + L_W) u* = lambda s, where L_W = I - D_W^{-1} W (W = W^T > 0).
    Strongly non-uniform degrees (hub + local clusters) so post-norm vs pre-norm curl is live!
    Node feature Z_i = [W_{i,:} / max(W), coords_i (4D), s_i (2D)] -> in_dim = n_nodes + 6.
    """
    rng = np.random.default_rng(seed)
    in_dim = n_nodes + 6
    Z_all = np.zeros((n_samples, n_nodes, in_dim), dtype=np.float32)
    Y_all = np.zeros((n_samples, n_nodes, 2), dtype=np.float32)

    I_n = np.eye(n_nodes, dtype=np.float64)
    for idx in range(n_samples):
        coords = rng.normal(0.0, 1.0, size=(n_nodes, 4))
        coords = coords / (np.linalg.norm(coords, axis=1, keepdims=True) + 1e-8)
        sq_dist = np.sum((coords[:, None, :] - coords[None, :, :]) ** 2, axis=-1)

        # Heterogeneous multi-scale symmetric affinity (irregular degree profile!)
        hub_weights = rng.uniform(0.3, hub_max, size=(n_nodes,))
        W_local = np.exp(-2.2 * sq_dist)
        W_hub = 0.35 * np.outer(hub_weights, hub_weights) * np.exp(-0.6 * sq_dist)
        W = W_local + W_hub
        W = 0.5 * (W + W.T)
        d = np.sum(W, axis=1, keepdims=True)
        A_W = W / d
        L_W = I_n - A_W

        # Sparse-ish boundary/source signals
        s = rng.normal(0.0, 1.0, size=(n_nodes, 2))
        mask = (rng.uniform(0.0, 1.0, size=(n_nodes, 1)) < 0.45).astype(np.float64)
        if mask.sum() < 2.0:
            mask[:2, 0] = 1.0
        s = s * mask

        u_star = np.linalg.solve(screen_lambda * I_n + L_W, screen_lambda * s)

        W_feat = W / (np.max(W) + 1e-8)
        Z_all[idx, :, :n_nodes] = W_feat.astype(np.float32)
        Z_all[idx, :, n_nodes : n_nodes + 4] = coords.astype(np.float32)
        Z_all[idx, :, n_nodes + 4 :] = s.astype(np.float32)
        Y_all[idx] = u_star.astype(np.float32)

    return torch.from_numpy(Z_all), torch.from_numpy(Y_all)


def generate_regime_b_dataset(
    n_samples: int,
    n_nodes: int,
    seed: int,
    alpha: float = 0.75,
    longer: bool = False,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
    """Regime B: Asymmetric directed cyclic world-model state tracking (O(N)-invariant IDs!).

    Each instance builds a random directed cycle decomposition (disjoint cycles of lengths >= 3),
    assigns fresh Haar-random orthonormal node IDs e_i, gives node i input [e_i, e_{pi(i)}, s_i],
    and targets the exact directed advection-diffusion equilibrium:
      u* = (1 - alpha) (I - alpha P_pi)^{-1} s,  where (P_pi u)_i = u_{pi(i)}.
    Also returns (pred_idx, succ_idx) of the impulse node for crisp binary directional accuracy!
    """
    rng = np.random.default_rng(seed)
    width = 9 if longer else n_nodes
    in_dim = 2 * width + 2
    Z_all = np.zeros((n_samples, n_nodes, in_dim), dtype=np.float32)
    Y_all = np.zeros((n_samples, n_nodes, 2), dtype=np.float32)
    pred_idx = np.zeros((n_samples,), dtype=np.int64)
    succ_idx = np.zeros((n_samples,), dtype=np.int64)

    I_n = np.eye(n_nodes, dtype=np.float64)
    # Cycle partitions of n_nodes (all cycles length >= 3!)
    if n_nodes == 9:
        partitions = ([9], [6, 3], [5, 4], [3, 3, 3])
    elif n_nodes == 12:
        partitions = ([12], [6, 6], [4, 4, 4], [5, 4, 3])
    else:
        partitions = ([n_nodes],)

    for idx in range(n_samples):
        # Fresh random orthogonal basis Q in O(n_nodes)
        G = rng.normal(0.0, 1.0, size=(n_nodes, n_nodes))
        Q_orth, R_mat = np.linalg.qr(G)
        Q_orth = Q_orth * np.sign(np.diag(R_mat))[None, :]

        if longer:
            # Keep the trained input width. A random projection gives unit, nonorthogonal IDs.
            Q_orth = Q_orth[:, :width]
            Q_orth /= np.linalg.norm(Q_orth, axis=1, keepdims=True)

        part = partitions[idx % len(partitions)]
        perm_nodes = rng.permutation(n_nodes)
        pi = np.zeros(n_nodes, dtype=np.int64)
        pi_inv = np.zeros(n_nodes, dtype=np.int64)
        cycles: list[np.ndarray] = []
        cursor = 0
        for clen in part:
            cyc = perm_nodes[cursor : cursor + clen]
            cursor += clen
            if rng.uniform() < 0.5:
                cyc = cyc[::-1].copy()
            cycles.append(cyc)
            for k in range(clen):
                u = int(cyc[k])
                v = int(cyc[(k + 1) % clen])
                pi[u] = v
                pi_inv[v] = u

        P_pi = np.zeros((n_nodes, n_nodes), dtype=np.float64)
        for i in range(n_nodes):
            P_pi[i, pi[i]] = 1.0

        # Channel 0: sharp impulse +1 on one anchor node i0 (with random sign in channel 1 on another node)
        s = np.zeros((n_nodes, 2), dtype=np.float64)
        anchor_cyc = cycles[0]
        i0 = int(anchor_cyc[0])
        s[i0, 0] = 1.0
        for cyc in cycles[1:]:
            s[int(cyc[0]), 0] = 1.0 if rng.uniform() < 0.5 else -1.0
        j0 = int(anchor_cyc[len(anchor_cyc) // 2])
        if longer:
            j0 = int(rng.integers(n_nodes))
        s[j0, 1] = 1.0 if rng.uniform() < 0.5 else -1.0

        u_star = np.linalg.solve(I_n - alpha * P_pi, (1.0 - alpha) * s)

        # Since (P_pi u)_i = u_{pi(i)}, u_star[pi^{-1}(i0), 0] = alpha * u_star[i0, 0] > u_star[pi(i0), 0]!
        pred_idx[idx] = int(pi_inv[i0])
        succ_idx[idx] = int(pi[i0])

        Z_all[idx, :, :width] = Q_orth.astype(np.float32)
        Z_all[idx, :, width : 2 * width] = Q_orth[pi].astype(np.float32)
        Z_all[idx, :, 2 * width :] = s.astype(np.float32)
        Y_all[idx] = u_star.astype(np.float32)

    return (
        torch.from_numpy(Z_all),
        torch.from_numpy(Y_all),
        torch.from_numpy(pred_idx),
        torch.from_numpy(succ_idx),
    )


# ---------------------------------------------------------------- Train & Eval Engine
def train_and_evaluate_arm(
    arm: str,
    regime: str,
    seed: int,
    device: torch.device,
    train_data: tuple[torch.Tensor, ...],
    val_data: tuple[torch.Tensor, ...],
    ood_data: tuple[torch.Tensor, ...],
    d_model: int,
    n_heads: int,
    train_depth: int,
    epochs: int,
    batch_size: int,
    lr: float,
) -> dict[str, Any]:
    seed_everything(seed * 100)
    Z_tr, Y_tr = train_data[0].to(device), train_data[1].to(device)
    in_dim = int(Z_tr.shape[-1])
    out_dim = int(Y_tr.shape[-1])
    n_nodes = int(Z_tr.shape[1])

    model = LoopedHodgeTransformer(
        arm=arm,
        in_dim=in_dim,
        out_dim=out_dim,
        d_model=d_model,
        n_heads=n_heads,
        step_h=0.4,
        damp_m=0.30,
        rho_pot=1.4,
    ).to(device)

    n_params_total = sum(p.numel() for p in model.parameters())
    n_params_attn = sum(p.numel() for p in model.attn.parameters())
    macs_step = estimate_attn_macs_per_step(arm, n_nodes, d_model, n_heads, batch_size, train_depth)

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(epochs, 1), eta_min=lr * 0.1)

    n_tr = Z_tr.shape[0]
    total_steps = 0
    total_tokens = 0
    final_train_mse = float("nan")

    model.train()
    graph = None
    # Capture only forward/backward. Optimizer, permutation and schedule stay eager.
    # The first three batches are ordinary updates. Capture records, replay executes.
    static_z, static_y = torch.empty_like(Z_tr[:batch_size]), torch.empty_like(Y_tr[:batch_size])

    def gradients(z, y):
        opt.zero_grad(set_to_none=True)
        pred, _ = model(z, depth=train_depth)
        loss = F.mse_loss(pred, y)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
        return loss

    check(n_tr % batch_size == 0, "need whole batches")
    start_time = time.perf_counter()
    shuffle = torch.Generator(device=device).manual_seed(seed * 100)
    for ep in range(epochs):
        perm = torch.randperm(n_tr, device=device, generator=shuffle)
        losses = []
        for idx in perm.split(batch_size):
            static_z.copy_(Z_tr[idx])
            static_y.copy_(Y_tr[idx])
            if device.type == "cuda" and total_steps >= 3:
                if graph is None:
                    graph = torch.cuda.CUDAGraph()
                    with torch.cuda.graph(graph, stream=torch.cuda.current_stream()):
                        captured_loss = gradients(static_z, static_y)
                graph.replay()
                loss = captured_loss
            else:
                loss = gradients(static_z, static_y)
            opt.step()
            losses.append(loss.detach().clone())
            total_steps += 1
            total_tokens += batch_size * n_nodes * train_depth
        scheduler.step()
        final_train_mse = torch.stack(losses).mean().item()
        check(math.isfinite(final_train_mse), f"nonfinite training loss {arm} {seed} {ep}")
    train_seconds = time.perf_counter() - start_time

    model.eval()
    def evaluate(data, depth):
        Z, Y, *indices = (x.to(device) for x in data)
        pred, diag = model(Z, depth=depth, return_metrics=True)
        mse = F.mse_loss(pred, Y).item()
        check(math.isfinite(mse), f"nonfinite evaluation {arm} {seed} {depth}")
        if regime == "B":
            rows = torch.arange(len(Z), device=device)
            gap = pred[rows, indices[0], 0] - pred[rows, indices[1], 0]
            diag.update(dir_acc=(gap > 0).float().mean().item(), dir_margin=gap.mean().item())
        return dict(mse=mse, **diag)

    with torch.no_grad():
        eval_by_depth = {f"T{T}": evaluate(val_data, T) for T in EVAL_DEPTHS}
        ood = evaluate(ood_data, 48)

    mse_6 = eval_by_depth["T6"]["mse"]
    mse_48 = eval_by_depth["T48"]["mse"]
    extrap_ratio = mse_48 / max(mse_6, 1e-12)

    del model, opt, scheduler, Z_tr, Y_tr
    return {
        "arm": arm,
        "train_seconds": train_seconds,
        "ood_T48": ood,
        "seed": seed,
        "n_params_total": n_params_total,
        "n_params_attn": n_params_attn,
        "attn_macs_per_step": macs_step,
        "final_train_mse": final_train_mse,
        "eval_by_depth": eval_by_depth,
        "extrap_ratio_48_over_6": extrap_ratio,
        "steps": total_steps,
        "tokens": total_tokens,
    }


def run_regime(
    regime: str,
    seeds: list[int],
    device: torch.device,
    smoke_cpu: bool,
) -> dict[str, Any]:
    n_nodes = 12 if regime == "A" else 9
    d_model = 64
    n_heads = 4
    train_depth = 6
    if smoke_cpu:
        n_train, n_val, epochs, batch_size, lr = 256, 64, 30, 32, 5e-3
    else:
        n_train, n_val, epochs, batch_size, lr = 1024, 256, 75, 64, 4e-3

    per_arm_runs: dict[str, list[dict[str, Any]]] = {arm: [] for arm in ARMS}
    total_steps = 0
    total_tokens = 0
    param_counts: dict[str, tuple[int, int]] = {}

    for seed in seeds:
        if regime == "A":
            tr = generate_regime_a_dataset(n_train, n_nodes, seed=1000 + seed)
            ood = generate_regime_a_dataset(n_val, n_nodes, 5000 + seed, screen_lambda=0.08, hub_max=9)
            va = generate_regime_a_dataset(n_val, n_nodes, seed=2000 + seed)
        else:
            tr = generate_regime_b_dataset(n_train, n_nodes, seed=3000 + seed)
            ood = generate_regime_b_dataset(n_val, 18, 6000 + seed, longer=True)
            va = generate_regime_b_dataset(n_val, n_nodes, seed=4000 + seed)

        for arm in ARMS:
            res = train_and_evaluate_arm(
                arm=arm,
                regime=regime,
                seed=seed,
                device=device,
                train_data=tr,
                val_data=va,
                ood_data=ood,
                d_model=d_model,
                n_heads=n_heads,
                train_depth=train_depth,
                epochs=epochs,
                batch_size=batch_size,
                lr=lr,
            )
            print(regime, seed, arm, round(res["train_seconds"], 2), "s", flush=True)
            per_arm_runs[arm].append(res)
            total_steps += res["steps"]
            total_tokens += res["tokens"]
            param_counts[arm] = (res["n_params_total"], res["n_params_attn"])

    # Check parameter counts across arms.
    unique_counts = set(param_counts.values())
    check(len(unique_counts) == 1, f"parameter parity broken across arms: {param_counts}")

    summary: dict[str, Any] = {}
    for arm in ARMS:
        runs = per_arm_runs[arm]
        depth_summary: dict[str, Any] = {}
        for T in EVAL_DEPTHS:
            tk = f"T{T}"
            d_entry: dict[str, Any] = {
                "mse": summary_stats([r["eval_by_depth"][tk]["mse"] for r in runs]),
                "rel_step_residual": summary_stats([r["eval_by_depth"][tk]["rel_step_residual"] for r in runs]),
                "kolm_3cycle_gap": summary_stats([r["eval_by_depth"][tk]["kolm_3cycle_gap"] for r in runs]),
                "mean_w_curl": summary_stats([r["eval_by_depth"][tk]["mean_w_curl"] for r in runs]),
                "mean_gate": summary_stats([r["eval_by_depth"][tk]["mean_gate"] for r in runs]),
            }
            if regime == "B":
                d_entry["dir_acc"] = summary_stats([r["eval_by_depth"][tk]["dir_acc"] for r in runs])
                d_entry["dir_margin"] = summary_stats([r["eval_by_depth"][tk]["dir_margin"] for r in runs])
            depth_summary[tk] = d_entry
        summary[arm] = {
            "n_params_total": param_counts[arm][0],
            "n_params_attn": param_counts[arm][1],
            "attn_macs_per_step": runs[0]["attn_macs_per_step"],
            "extrap_ratio_48_over_6": summary_stats([r["extrap_ratio_48_over_6"] for r in runs]),
            "by_depth": depth_summary,
        }

    # Falsifiable scientific checks
    hsa_g = summary["hsa_gated"]
    kf = summary["kf_rev_attn"]
    std = summary["std_mha"]
    hsa_u = summary["hsa_ungated"]

    if regime == "A":
        verdict = {
            "hsa_gated_T48_mse": hsa_g["by_depth"]["T48"]["mse"]["mean"],
            "kf_rev_attn_T48_mse": kf["by_depth"]["T48"]["mse"]["mean"],
            "std_mha_T48_mse": std["by_depth"]["T48"]["mse"]["mean"],
            "hsa_ungated_T48_mse": hsa_u["by_depth"]["T48"]["mse"]["mean"],
            "hsa_gated_beats_std_at_T48": hsa_g["by_depth"]["T48"]["mse"]["mean"] < std["by_depth"]["T48"]["mse"]["mean"],
            "kf_rev_zero_kolm_gap": kf["by_depth"]["T48"]["kolm_3cycle_gap"]["mean"] < 1e-6,
            "hsa_gated_stable_extrap": hsa_g["extrap_ratio_48_over_6"]["mean"] < 2.0,
        }
    else:
        verdict = {
            "kf_rev_attn_T24_dir_acc": kf["by_depth"]["T24"]["dir_acc"]["mean"],
            "hsa_gated_T24_dir_acc": hsa_g["by_depth"]["T24"]["dir_acc"]["mean"],
            "std_mha_T24_dir_acc": std["by_depth"]["T24"]["dir_acc"]["mean"],
            "hsa_ungated_T24_dir_acc": hsa_u["by_depth"]["T24"]["dir_acc"]["mean"],
            "hsa_gated_T48_mse": hsa_g["by_depth"]["T48"]["mse"]["mean"],
            "kf_rev_attn_T48_mse": kf["by_depth"]["T48"]["mse"]["mean"],
            "std_mha_T48_mse": std["by_depth"]["T48"]["mse"]["mean"],
            "hsa_ungated_T48_mse": hsa_u["by_depth"]["T48"]["mse"]["mean"],
            "kf_rev_blind_control_confirmed": abs(kf["by_depth"]["T24"]["dir_acc"]["mean"] - 0.5) < 0.12,
            "hsa_gated_beats_kf_on_dir_acc": hsa_g["by_depth"]["T24"]["dir_acc"]["mean"] > kf["by_depth"]["T24"]["dir_acc"]["mean"] + 0.20,
            "hsa_gated_beats_std_at_T48": hsa_g["by_depth"]["T48"]["mse"]["mean"] < std["by_depth"]["T48"]["mse"]["mean"],
        }

    # Retain the original mean checks above and test each paired seed separately.
    paired = []
    for i, seed in enumerate(seeds):
        runs = {a: per_arm_runs[a][i] for a in ARMS}
        def metric(a, t, k):
            return runs[a]["eval_by_depth"][t][k]
        checks = {f"lower_mse_than_{a}": metric("hsa_gated","T48","mse") < metric(a,"T48","mse")
                  for a in ("std_mha", "std_mha_prenorm")}
        if regime == "A":
            checks.update(stable=runs["hsa_gated"]["extrap_ratio_48_over_6"] < 2,
                          reversible=metric("kf_rev_attn","T48","kolm_3cycle_gap") < 1e-6)
        else:
            control = metric("kf_rev_attn","T24","dir_acc")
            checks.update(near_chance=abs(control - 0.5) < 0.12,
                          separates=metric("hsa_gated","T24","dir_acc") > control + 0.20,
                          higher_direction=metric("hsa_gated","T48","dir_acc") >
                          max(metric(a,"T48","dir_acc") for a in ("std_mha", "std_mha_prenorm")))
        paired.append(dict(seed=seed, checks=checks, passed=all(checks.values())))
    verdict["paired_passes"] = sum(r["passed"] for r in paired)
    verdict["all_seeds_pass"] = all(r["passed"] for r in paired)
    return {
        "paired": paired,
        "regime": regime,
        "config": {
            "n_nodes": n_nodes,
            "d_model": d_model,
            "n_heads": n_heads,
            "train_depth": train_depth,
            "eval_depths": list(EVAL_DEPTHS),
            "n_train": n_train,
            "n_val": n_val,
            "epochs": epochs,
            "batch_size": batch_size,
            "lr": lr,
            "seeds": seeds,
            "smoke_cpu": smoke_cpu,
            "h": 0.4, "m": 0.30, "rho": 1.4, "gamma": 0.90,
            "ood": "lambda=0.08, hub_max=9" if regime == "A" else "N=18, projected IDs, independent second impulse",
        },
        "param_parity_verified": True,
        "params_total_all_arms": param_counts["hsa_gated"][0],
        "params_attn_all_arms": param_counts["hsa_gated"][1],
        "summary": summary,
        "verdict": verdict,
        "per_arm_runs": per_arm_runs,
        "total_steps": total_steps,
        "total_tokens": total_tokens,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Hodge-Split Attention Benchmark Suite")
    parser.add_argument("--regime", choices=("A", "B", "all"), default="all")
    parser.add_argument("--seeds", type=str, default="0,1,2,3,4")
    parser.add_argument("--smoke-cpu", action="store_true", help="Fast CPU-only smoke verification (zero GPU touch)")
    args = parser.parse_args()

    if args.smoke_cpu:
        check(
            not torch.cuda.is_available(),
            "--smoke-cpu must run with CUDA_VISIBLE_DEVICES='' (no GPU visible!)",
        )
        device = torch.device("cpu")
        seeds = [0]
        nvml_enabled = False
        verdict_file = RECEIPTS_DIR / "CPU_SMOKE_VERDICT.json"
    else:
        check(os.environ.get("ALETHEIA_RESOURCE_GUARD_ACTIVE") == "1", "use run_guarded.sh")
        check(torch.cuda.is_available(), "CUDA GPU required for full benchmark (use --smoke-cpu on CPU)")
        device = torch.device("cuda:0")
        seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]
        check(seeds and len(set(seeds)) == len(seeds), "need distinct seeds")
        torch.cuda.set_stream(torch.cuda.Stream())
        nvml_enabled = True
        verdict_file = VERDICT_PATH

    doc: dict[str, Any] = json.loads(verdict_file.read_text(encoding="utf-8")) if verdict_file.exists() else {}
    run_key = f"hodge_attn_{args.regime}" + ("_cpu_smoke" if args.smoke_cpu else "_gpu")
    entry: dict[str, Any] = {
        "status": "running",
        "script_sha256": sha256_file(Path(__file__)),
        "torch": torch.__version__,
        "numpy": np.__version__,
        "python": os.sys.version.split()[0],
        "cuda": torch.version.cuda if not args.smoke_cpu else "disabled_cpu_smoke",
        "device": torch.cuda.get_device_name(0) if not args.smoke_cpu else "cpu",
        "started_utc": time.strftime("%FT%TZ", time.gmtime()),
        "regimes": {},
    }
    doc[run_key] = entry
    atomic_write_json(verdict_file, doc)

    meter = NVMLMeter(enabled=nvml_enabled)
    meter.start()
    tot_tokens = 0
    tot_steps = 0

    regimes_to_run = ("A", "B") if args.regime == "all" else (args.regime,)
    for reg in regimes_to_run:
        res = run_regime(regime=reg, seeds=seeds, device=device, smoke_cpu=args.smoke_cpu)
        entry["regimes"][reg] = res
        tot_tokens += res["total_tokens"]
        tot_steps += res["total_steps"]
        atomic_write_json(verdict_file, doc)

    entry["telemetry"] = meter.finish(run_key, tot_tokens, tot_steps)
    if not args.smoke_cpu:
        entry["peak_allocated_mib"] = torch.cuda.max_memory_allocated() / (2**20)
        entry["peak_reserved_mib"] = torch.cuda.max_memory_reserved() / (2**20)
    else:
        entry["peak_allocated_mib"] = 0.0
        entry["peak_reserved_mib"] = 0.0

    # Persist the measured results before clearing the CUDA cache.
    entry["pre_teardown_checkpoint"] = True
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

    compact_out: dict[str, Any] = {
        "run_key": run_key,
        "status": entry["status"],
        "exit_allocated_bytes": entry["exit_allocated_bytes"],
        "wall_seconds": round(entry["telemetry"]["wall_seconds"], 2),
        "verdict_file": str(verdict_file.relative_to(ROOT)),
    }
    for reg in regimes_to_run:
        r = entry["regimes"][reg]
        compact_out[f"regime_{reg}_params"] = {
            "total": r["params_total_all_arms"],
            "attn": r["params_attn_all_arms"],
            "parity": r["param_parity_verified"],
        }
        compact_out[f"regime_{reg}_verdict"] = r["verdict"]
    print(json.dumps(compact_out, indent=2), flush=True)
    check(mem_ok, "GPU memory postcondition failed (exit_allocated_bytes != 0 or peak VRAM >= 6.5 GiB)")


if __name__ == "__main__":
    main()
