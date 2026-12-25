"""Spinor geometry and CPU scan primitives."""
from __future__ import annotations

from dataclasses import dataclass

from contextvars import ContextVar

from typing import Dict, List, Literal, Optional, Tuple

import torch

import torch.nn as nn

import torch.nn.functional as F

activation_observer = ContextVar("crystalspinor_activation_observer", default=None)

def observe_activation(name: str, x: torch.Tensor) -> torch.Tensor:
    observer = activation_observer.get()
    return x if observer is None else observer(name, x)

def stereographic_to_s2(xy: torch.Tensor) -> torch.Tensor:
    """Rational inverse stereographic projection R^{2m} -> (S^2)^m subset R^{3m}.

    Maps (a, b) -> (2a, 2b, 1 - a^2 - b^2) / (1 + a^2 + b^2).
    Properties:
      - Exact unit norm ||s_c||_2 == 1 identically (zero sqrt, exact over Q!).
      - Exact crest bound S_act <= sqrt(3) on (S^2)^m.
      - Globally 2-Lipschitz everywhere on R^2 (||D Phi||_2 = 2/(1 + r^2) <= 2),
        eliminating the 1/||v|| -> inf Lipschitz pole of raw 3D normalization v/||v||!
    """
    if xy.shape[-1] % 2 != 0:
        raise ValueError(f"Expected last dim divisible by 2, got {xy.shape[-1]}")
    orig = xy.shape
    pairs = xy.reshape(*orig[:-1], -1, 2)
    a = pairs[..., 0]
    b = pairs[..., 1]
    r_sq = a * a + b * b
    denom = 1.0 + r_sq
    sx = (2.0 * a) / denom
    sy = (2.0 * b) / denom
    sz = (1.0 - r_sq) / denom
    return torch.stack((sx, sy, sz), dim=-1).reshape(*orig[:-1], -1)

def project_product_s2(x: torch.Tensor, eps: float = 1e-12) -> torch.Tensor:
    """Project (..., 3*m) tensor onto product of unit 2-spheres (S^2)^m.

    Zero vectors deterministically map to +e_z = (0, 0, 1) so every spin
    channel stays strictly on S^2 with ||s_c||_2 == 1 and S_act <= sqrt(3).
    """
    if x.shape[-1] % 3 != 0:
        raise ValueError(f"Expected last dim divisible by 3, got {x.shape[-1]}")
    orig_shape = x.shape
    v = x.reshape(*orig_shape[:-1], -1, 3)
    norm_sq = (v * v).sum(dim=-1, keepdim=True)
    deg = norm_sq <= (eps * eps)
    # Replace degenerate zero vectors before sqrt so backward gradient stays finite.
    fallback = torch.zeros_like(v)
    fallback[..., 2] = 1.0
    v_safe = torch.where(deg, fallback, v)
    v_unit = v_safe / torch.sqrt((v_safe * v_safe).sum(dim=-1, keepdim=True))
    return v_unit.reshape(orig_shape)

def project_unit_sphere(x: torch.Tensor, eps: float = 1e-12) -> torch.Tensor:
    """Project (..., d) tensor onto unit sphere S^{d-1} with safe zero fallback."""
    norm_sq = (x * x).sum(dim=-1, keepdim=True)
    deg = norm_sq <= (eps * eps)
    fallback = torch.zeros_like(x)
    fallback[..., 0] = 1.0
    x_safe = torch.where(deg, fallback, x)
    return x_safe / torch.sqrt((x_safe * x_safe).sum(dim=-1, keepdim=True))

def hopf_spinor_to_bloch(psi: torch.Tensor, eps: float = 1e-30) -> torch.Tensor:
    """Projective Hopf map pi: C^2 \\ {0} -> S^2.

    Args:
        psi: complex tensor of shape (..., 2)
    Returns:
        real tensor of shape (..., 3) with unit Bloch vectors
        s = (psi^dagger sigma psi) / (psi^dagger psi).
    """
    if psi.shape[-1] != 2:
        raise ValueError(f"Expected spinor last dim 2, got {psi.shape[-1]}")
    a = psi[..., 0]
    b = psi[..., 1]
    a_sq = a.real * a.real + a.imag * a.imag
    b_sq = b.real * b.real + b.imag * b.imag
    denom = a_sq + b_sq
    deg = denom <= eps
    denom_safe = torch.where(deg, torch.ones_like(denom), denom)
    ab_conj = a.conj() * b
    sx = (2.0 * ab_conj.real) / denom_safe
    sy = (2.0 * ab_conj.imag) / denom_safe
    sz = (a_sq - b_sq) / denom_safe
    sz = torch.where(deg, torch.ones_like(sz), sz)
    sx = torch.where(deg, torch.zeros_like(sx), sx)
    sy = torch.where(deg, torch.zeros_like(sy), sy)
    return torch.stack((sx, sy, sz), dim=-1)

def bloch_to_spinor_lift(s: torch.Tensor) -> torch.Tensor:
    """Singularity-free two-chart lift S^2 -> S^3 subset C^2 (pi(psi) == s).

    Uses north chart (n_z >= 0) and south chart (n_z < 0) so the denominator
    sqrt(2 * (1 + |s_z|)) >= sqrt(2) everywhere on S^2.
    """
    if s.shape[-1] != 3:
        raise ValueError(f"Expected Bloch vector last dim 3, got {s.shape[-1]}")
    sx, sy, sz = s[..., 0], s[..., 1], s[..., 2]
    north = sz >= 0.0
    # North chart: psi = [1 + sz, sx + i sy] / sqrt(2*(1+sz))
    dn = torch.sqrt(2.0 * (1.0 + torch.clamp(sz, min=0.0)))
    psi_n0 = (1.0 + torch.clamp(sz, min=0.0)) / dn
    psi_n1_re = sx / dn
    psi_n1_im = sy / dn
    # South chart: psi = [sx - i sy, 1 - sz] / sqrt(2*(1-sz))
    ds = torch.sqrt(2.0 * (1.0 - torch.clamp(sz, max=0.0)))
    psi_s0_re = sx / ds
    psi_s0_im = -sy / ds
    psi_s1 = (1.0 - torch.clamp(sz, max=0.0)) / ds

    p0_re = torch.where(north, psi_n0, psi_s0_re)
    p0_im = torch.where(north, torch.zeros_like(psi_n0), psi_s0_im)
    p1_re = torch.where(north, psi_n1_re, psi_s1)
    p1_im = torch.where(north, psi_n1_im, torch.zeros_like(psi_s1))
    return torch.stack((torch.complex(p0_re, p0_im), torch.complex(p1_re, p1_im)), dim=-1)

def minus_eigenstate_s2(n_hat: torch.Tensor) -> torch.Tensor:
    """Singularity-free two-chart (-1)-eigenstate u_-(n_hat) of (n_hat . sigma).

    Satisfies (n_hat . sigma) u_- = -u_- and ||u_-||_2 = 1 everywhere on S^2,
    with chart switch at n_z == 0 so denominator >= sqrt(2).
    """
    if n_hat.shape[-1] != 3:
        raise ValueError(f"Expected unit vector last dim 3, got {n_hat.shape[-1]}")
    nx, ny, nz = n_hat[..., 0], n_hat[..., 1], n_hat[..., 2]
    neg_hem = nz <= 0.0
    # Chart A (nz <= 0): [1 - nz, -(nx + i ny)] / sqrt(2*(1 - nz))
    da = torch.sqrt(2.0 * (1.0 - torch.clamp(nz, max=0.0)))
    a0_re = (1.0 - torch.clamp(nz, max=0.0)) / da
    a0_im = torch.zeros_like(a0_re)
    a1_re = -nx / da
    a1_im = -ny / da
    # Chart B (nz > 0): [nx - i ny, -(1 + nz)] / sqrt(2*(1 + nz))
    db = torch.sqrt(2.0 * (1.0 + torch.clamp(nz, min=0.0)))
    b0_re = nx / db
    b0_im = -ny / db
    b1_re = -(1.0 + torch.clamp(nz, min=0.0)) / db
    b1_im = torch.zeros_like(b1_re)

    u0 = torch.complex(torch.where(neg_hem, a0_re, b0_re), torch.where(neg_hem, a0_im, b0_im))
    u1 = torch.complex(torch.where(neg_hem, a1_re, b1_re), torch.where(neg_hem, a1_im, b1_im))
    return torch.stack((u0, u1), dim=-1)

def compute_s_act(x: torch.Tensor) -> torch.Tensor:
    """Compute activation crest factor S_act = ||x||_inf / RMS(x) along last dim."""
    rms = torch.sqrt((x * x).mean(dim=-1).clamp_min(1e-30))
    peak = x.abs().amax(dim=-1)
    return peak / rms

def build_pcs_factors(
    field_h: torch.Tensor,
    alpha_g: torch.Tensor,
    gamma_prec: torch.Tensor,
    dt: float = 1.0,
    eps: float = 1e-12,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Convert 3D effective fields H_{t,c} -> PCS-WY (u_-, beta).

    Args:
        field_h: (..., 3) real 3D effective field H
        alpha_g: broadcastable >= 0 Gilbert damping rate
        gamma_prec: broadcastable real gyromagnetic precession rate
        dt: positive time step (ZERO CFL wall!)
    Returns:
        u: (..., 2) complex unit (-n_hat) eigenstate
        beta: (...,) complex contraction-precession scalar 1 - r * exp(i * phi)
    """
    h_sq = (field_h * field_h).sum(dim=-1)
    zero_h = h_sq <= (eps * eps)
    h_norm = torch.sqrt(torch.where(zero_h, torch.ones_like(h_sq), h_sq))
    h_norm_true = torch.where(zero_h, torch.zeros_like(h_norm), h_norm)

    fallback_n = torch.zeros_like(field_h)
    fallback_n[..., 2] = 1.0
    n_hat = torch.where(zero_h.unsqueeze(-1), fallback_n, field_h / h_norm.unsqueeze(-1))

    u = minus_eigenstate_s2(n_hat)
    r = torch.exp(-dt * alpha_g * h_norm_true)
    observe_activation("pcs_contraction", r)
    phi = dt * gamma_prec * h_norm_true
    re_re = r * torch.cos(phi)
    re_im = r * torch.sin(phi)
    # beta = 1 - r * e^{i phi}; at |H|=0, r=1, phi=0 => beta=0 exactly.
    beta = torch.complex(1.0 - re_re, -re_im)
    return u, beta

def _assoc_prefix_mat2x2(mats: torch.Tensor) -> torch.Tensor:
    """Parallel O(log N) Hillis-Steele left-multiplying prefix product of 2x2 matrices.

    Given mats[..., k, 2, 2] for k = 0..N-1, returns exclusive prefix products:
        pref[..., 0] = I_2
        pref[..., k] = normalize(mats[..., k-1] @ ... @ mats[..., 0])
    Projective Frobenius normalization at every doubling stage prevents underflow
    at arbitrary sequence lengths while preserving Hopf projections pi(psi) identically.
    """
    n_chunks = mats.shape[-3]
    eye = torch.eye(2, dtype=mats.dtype, device=mats.device)
    eye_b = eye.expand(*mats.shape[:-3], 1, 2, 2).clone()
    if n_chunks <= 1:
        return eye_b

    # Normalize inputs up front (safe since each M_b is non-zero with det != 0 or rank >= 1)
    norms = torch.sqrt((mats.real * mats.real + mats.imag * mats.imag).sum(dim=(-2, -1), keepdim=True)).clamp_min(1e-30)
    cur = mats / norms

    step = 1
    while step < n_chunks:
        left = cur[..., step:, :, :]
        right = cur[..., :-step, :, :]
        prod = torch.matmul(left, right)
        p_norm = torch.sqrt((prod.real * prod.real + prod.imag * prod.imag).sum(dim=(-2, -1), keepdim=True)).clamp_min(1e-30)
        prod = prod / p_norm
        cur = torch.cat((cur[..., :step, :, :], prod), dim=-3)
        step <<= 1

    # Exclusive prefix: prepend I_2 and drop the last inclusive product
    return torch.cat((eye_b, cur[..., :-1, :, :]), dim=-3)

def pcs_wy_scan_sequential(
    u: torch.Tensor,
    beta: torch.Tensor,
    psi0: torch.Tensor,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Exact O(1)-state sequential PCS-WY scan.

    Args:
        u: (B, T, M, 2) complex unit eigenstates
        beta: (B, T, M) complex scalars in closed disk D(1, 1)
        psi0: (B, M, 2) complex initial unit spinors
    Returns:
        s_seq: (B, T, M, 3) real unit Bloch states on (S^2)^M
        psi_last: (B, M, 2) normalized final complex spinors
    """
    _, seq_len, _, _ = u.shape
    psi = psi0
    outs: List[torch.Tensor] = []
    for t in range(seq_len):
        u_t = u[:, t]          # (B, M, 2)
        b_t = beta[:, t]       # (B, M)
        proj = (u_t.conj() * psi).sum(dim=-1)          # (B, M)
        psi = psi - (b_t * proj).unsqueeze(-1) * u_t   # (B, M, 2)
        # Projective normalization prevents float underflow while preserving pi(psi) exactly
        p_norm = torch.sqrt((psi.real * psi.real + psi.imag * psi.imag).sum(dim=-1, keepdim=True)).clamp_min(1e-30)
        psi = psi / p_norm
        outs.append(hopf_spinor_to_bloch(psi))
    return torch.stack(outs, dim=1), psi

def pcs_wy_scan_chunked(
    u: torch.Tensor,
    beta: torch.Tensor,
    psi0: torch.Tensor,
    chunk_size: int = 16,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Exact chunked Compact-WY parallel scan for PCS-WY.

    Uses the singularity-free unit-lower-triangular formulation:
        L = I_C + diag(beta) * strictly_lower(U^* U)
        L W = diag(beta) U^*   =>   W = T_WY U^*
        M_b = I_2 - U_b W_b    (chunk transfer matrix)
        psi_{b, t} = psi_{in, b} - cumsum_{j <= t}(u_{b, j} * (W_b psi_{in, b})_j)
    Identical to pcs_wy_scan_sequential up to floating-point rounding (< 1e-12 in fp64)
    even when beta_t == 0.
    """
    if chunk_size < 1:
        raise ValueError(f"chunk_size must be >= 1, got {chunk_size}")
    bsz, seq_len, n_spins, _ = u.shape
    pad = (chunk_size - (seq_len % chunk_size)) % chunk_size
    if pad > 0:
        u_pad = torch.zeros((bsz, pad, n_spins, 2), dtype=u.dtype, device=u.device)
        u_pad[..., 0] = 1.0
        b_pad = torch.zeros((bsz, pad, n_spins), dtype=beta.dtype, device=beta.device)
        u_full = torch.cat((u, u_pad), dim=1)
        b_full = torch.cat((beta, b_pad), dim=1)
    else:
        u_full = u
        b_full = beta

    n_chunks = u_full.shape[1] // chunk_size
    # Reshape to (B, M, N_c, C, 2) and (B, M, N_c, C)
    u_c = u_full.permute(0, 2, 1, 3).reshape(bsz, n_spins, n_chunks, chunk_size, 2)
    b_c = b_full.permute(0, 2, 1).reshape(bsz, n_spins, n_chunks, chunk_size)

    # Gram matrix G = U^* U: (B, M, N_c, C, C), G_{ij} = u_i^* u_j
    gram = torch.matmul(u_c.conj(), u_c.transpose(-1, -2))
    tril_mask = torch.tril(
        torch.ones((chunk_size, chunk_size), dtype=torch.bool, device=u.device),
        diagonal=-1,
    )
    strict_lower = torch.where(tril_mask, gram, torch.zeros_like(gram))
    eye_c = torch.eye(chunk_size, dtype=u.dtype, device=u.device)
    # Unit lower-triangular L = I + diag(beta) * strict_lower(U^* U)
    l_mat = eye_c + b_c.unsqueeze(-1) * strict_lower

    # RHS = diag(beta) * U^*: (B, M, N_c, C, 2)
    rhs = b_c.unsqueeze(-1) * u_c.conj()
    # Batched unit-lower-triangular solve -> W = T_WY U^*
    w_mat = torch.linalg.solve_triangular(l_mat, rhs, upper=False, unitriangular=True)

    # Chunk 2x2 transfer matrices M_b = I_2 - U_b^T W_b (note: U_b has columns u_j => sum_j u_j w_j^T)
    # Here u_c is (..., C, 2) and w_mat is (..., C, 2), so U_col @ W = u_c^T @ w_mat: (..., 2, 2)
    eye2 = torch.eye(2, dtype=u.dtype, device=u.device)
    m_chunks = eye2 - torch.matmul(u_c.transpose(-1, -2), w_mat)

    # O(log N_c) parallel prefix product across chunks with projective normalization
    pref_m = _assoc_prefix_mat2x2(m_chunks)  # (B, M, N_c, 2, 2)

    # Chunk input spinors psi_in: (B, M, N_c, 2)
    psi_in = torch.matmul(pref_m, psi0.unsqueeze(2).unsqueeze(-1)).squeeze(-1)
    p_norm = torch.sqrt((psi_in.real * psi_in.real + psi_in.imag * psi_in.imag).sum(dim=-1, keepdim=True)).clamp_min(1e-30)
    psi_in = psi_in / p_norm

    # Intra-chunk updates z = W_b psi_in: (B, M, N_c, C)
    z = torch.matmul(w_mat, psi_in.unsqueeze(-1)).squeeze(-1)
    # Parallel prefix sum inside chunk: psi_{b, t} = psi_in - cumsum_{j <= t}(u_{b, j} * z_{b, j})
    delta = torch.cumsum(u_c * z.unsqueeze(-1), dim=-2)
    psi_all = psi_in.unsqueeze(-2) - delta  # (B, M, N_c, C, 2)

    # Project onto S^2 via Hopf map and trim padding
    psi_flat = psi_all.reshape(bsz, n_spins, n_chunks * chunk_size, 2)[:, :, :seq_len, :]
    s_seq = hopf_spinor_to_bloch(psi_flat).permute(0, 2, 1, 3).contiguous()  # (B, T, M, 3)

    psi_last = psi_flat[:, :, -1, :]
    last_norm = torch.sqrt((psi_last.real * psi_last.real + psi_last.imag * psi_last.imag).sum(dim=-1, keepdim=True)).clamp_min(1e-30)
    psi_last = psi_last / last_norm
    return s_seq, psi_last

def ewald_delta_sequential(
    phi: torch.Tensor,
    q: torch.Tensor,
    v: torch.Tensor,
    beta: torch.Tensor,
    m0: Optional[torch.Tensor] = None,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Exact sequential O(1)-state Causal Ewald orthogonal delta-rule memory.

    Update: M_t = M_{t-1} (I - beta_t phi_t phi_t^T) + beta_t v_t phi_t^T
    Read:   o_t = M_t q_t
    Note alpha_recip == 1 identically: orthogonal keys experience ZERO decay!

    Args:
        phi: (B, T, H, d_k) unit-norm keys
        q:   (B, T, H, d_k) unit-norm queries
        v:   (B, T, H, d_v) bounded values
        beta:(B, T, H) write gates in (0, 1)
        m0:  optional initial state (B, H, d_v, d_k)
    Returns:
        out: (B, T, H, d_v)
        m_last: (B, H, d_v, d_k)
    """
    bsz, seq_len, n_heads, d_k = phi.shape
    d_v = v.shape[-1]
    m_state = (
        torch.zeros((bsz, n_heads, d_v, d_k), dtype=phi.dtype, device=phi.device)
        if m0 is None
        else m0.clone()
    )
    outs: List[torch.Tensor] = []
    for t in range(seq_len):
        phi_t = phi[:, t]               # (B, H, d_k)
        q_t = q[:, t]                   # (B, H, d_k)
        v_t = v[:, t]                   # (B, H, d_v)
        b_t = beta[:, t].unsqueeze(-1)  # (B, H, 1)
        pred = torch.matmul(m_state, phi_t.unsqueeze(-1)).squeeze(-1)  # (B, H, d_v)
        err = b_t * (v_t - pred)                                       # (B, H, d_v)
        m_state = m_state + torch.matmul(err.unsqueeze(-1), phi_t.unsqueeze(-2))
        o_t = torch.matmul(m_state, q_t.unsqueeze(-1)).squeeze(-1)
        outs.append(o_t)
    return torch.stack(outs, dim=1), m_state

def ewald_delta_chunked(
    phi: torch.Tensor,
    q: torch.Tensor,
    v: torch.Tensor,
    beta: torch.Tensor,
    chunk_size: int = 16,
    m0: Optional[torch.Tensor] = None,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """Exact chunked Compact-WY scan for Causal O(1) Ewald orthogonal delta memory.

    Uses the identical unit-lower-triangular WY solve:
        L = I_C + diag(beta) * strict_lower(Phi Phi^T)
        P = L^{-1} (diag(beta) Phi)   [C x d_k]
        U = L^{-1} (diag(beta) V)     [C x d_v]
    Then for each chunk starting from state M_0 (d_v x d_k):
        W = U - P M_0^T               [C x d_v]
        O = Q M_0^T + tril(Q Phi^T) W [C x d_v]
        M_end = M_0 + W^T Phi         [d_v x d_k]
    Mathematically identical to ewald_delta_sequential (< 1e-12 in fp64).
    """
    if chunk_size < 1:
        raise ValueError(f"chunk_size must be >= 1, got {chunk_size}")
    bsz, seq_len, n_heads, d_k = phi.shape
    d_v = v.shape[-1]
    pad = (chunk_size - (seq_len % chunk_size)) % chunk_size
    if pad > 0:
        phi_f = torch.cat((phi, torch.zeros((bsz, pad, n_heads, d_k), dtype=phi.dtype, device=phi.device)), dim=1)
        q_f = torch.cat((q, torch.zeros((bsz, pad, n_heads, d_k), dtype=q.dtype, device=q.device)), dim=1)
        v_f = torch.cat((v, torch.zeros((bsz, pad, n_heads, d_v), dtype=v.dtype, device=v.device)), dim=1)
        b_f = torch.cat((beta, torch.zeros((bsz, pad, n_heads), dtype=beta.dtype, device=beta.device)), dim=1)
    else:
        phi_f, q_f, v_f, b_f = phi, q, v, beta

    n_chunks = phi_f.shape[1] // chunk_size
    # Permute to (B, H, N_c, C, D)
    phi_c = phi_f.permute(0, 2, 1, 3).reshape(bsz, n_heads, n_chunks, chunk_size, d_k)
    q_c = q_f.permute(0, 2, 1, 3).reshape(bsz, n_heads, n_chunks, chunk_size, d_k)
    v_c = v_f.permute(0, 2, 1, 3).reshape(bsz, n_heads, n_chunks, chunk_size, d_v)
    b_c = b_f.permute(0, 2, 1).reshape(bsz, n_heads, n_chunks, chunk_size)

    # Parallel across all chunks: build unit-lower-triangular L and solve for [P, U] jointly
    gram = torch.matmul(phi_c, phi_c.transpose(-1, -2))  # (B, H, N_c, C, C)
    strict_mask = torch.tril(
        torch.ones((chunk_size, chunk_size), dtype=torch.bool, device=phi.device),
        diagonal=-1,
    )
    causal_mask = torch.tril(
        torch.ones((chunk_size, chunk_size), dtype=torch.bool, device=phi.device),
        diagonal=0,
    )
    eye_c = torch.eye(chunk_size, dtype=phi.dtype, device=phi.device)
    l_mat = eye_c + b_c.unsqueeze(-1) * torch.where(strict_mask, gram, torch.zeros_like(gram))

    rhs_joint = torch.cat((b_c.unsqueeze(-1) * phi_c, b_c.unsqueeze(-1) * v_c), dim=-1)
    sol_joint = torch.linalg.solve_triangular(l_mat, rhs_joint, upper=False, unitriangular=True)
    p_all = sol_joint[..., :d_k]   # (B, H, N_c, C, d_k)
    u_all = sol_joint[..., d_k:]   # (B, H, N_c, C, d_v)

    q_phi = torch.matmul(q_c, phi_c.transpose(-1, -2))  # (B, H, N_c, C, C)
    q_phi_causal = torch.where(causal_mask, q_phi, torch.zeros_like(q_phi))

    m_state = (
        torch.zeros((bsz, n_heads, d_v, d_k), dtype=phi.dtype, device=phi.device)
        if m0 is None
        else m0.clone()
    )
    out_chunks: List[torch.Tensor] = []
    for c_idx in range(n_chunks):
        p_b = p_all[:, :, c_idx]           # (B, H, C, d_k)
        u_b = u_all[:, :, c_idx]           # (B, H, C, d_v)
        q_b = q_c[:, :, c_idx]             # (B, H, C, d_k)
        phi_b = phi_c[:, :, c_idx]         # (B, H, C, d_k)
        qp_b = q_phi_causal[:, :, c_idx]   # (B, H, C, C)

        m_t = m_state.transpose(-1, -2)    # (B, H, d_k, d_v)
        w_b = u_b - torch.matmul(p_b, m_t) # (B, H, C, d_v)
        o_b = torch.matmul(q_b, m_t) + torch.matmul(qp_b, w_b)
        out_chunks.append(o_b)
        m_state = m_state + torch.matmul(w_b.transpose(-1, -2), phi_b)

    out_full = torch.cat(out_chunks, dim=2)[:, :, :seq_len, :]  # (B, H, T, d_v)
    return out_full.permute(0, 2, 1, 3).contiguous(), m_state

class IsometricExitHead(nn.Module):
    """Exact orthogonal exit rotation decoupling contractive workspace from readout.

    Modes:
      - 'block_so3': independent SO(3) Cayley rotation per spinor channel (3x3 skew-sym).
                     Strictly preserves (S^2)^m AND S_act <= sqrt(3) at the exit!
      - 'global_cayley': full O(3m) Cayley transform Q = (I - A)(I + A)^{-1}, A = -A^T.
                         Strictly preserves L2 norm (kappa == 1.0, zero kick amplification).
    """

    def __init__(self, n_spins: int, mode: Literal["block_so3", "global_cayley"] = "block_so3") -> None:
        super().__init__()
        if mode not in ("block_so3", "global_cayley"):
            raise ValueError(f"Unsupported exit mode: {mode}")
        self.n_spins = n_spins
        self.dim = 3 * n_spins
        self.mode = mode
        if mode == "block_so3":
            # 3 skew-symmetric parameters per spinor channel (so(3) Lie algebra)
            self.omega = nn.Parameter(torch.zeros(n_spins, 3))
        else:
            # Strict upper-triangular generator of so(3m)
            self.skew_raw = nn.Parameter(torch.zeros(self.dim, self.dim))

    def rotation_matrix(self) -> torch.Tensor:
        """Return exact orthogonal matrix: (M, 3, 3) for block_so3 or (3M, 3M) for global_cayley."""
        if self.mode == "block_so3":
            wx, wy, wz = self.omega[:, 0], self.omega[:, 1], self.omega[:, 2]
            zeros = torch.zeros_like(wx)
            # Skew-symmetric A = [omega]_x
            row0 = torch.stack((zeros, -wz, wy), dim=-1)
            row1 = torch.stack((wz, zeros, -wx), dim=-1)
            row2 = torch.stack((-wy, wx, zeros), dim=-1)
            a_mat = torch.stack((row0, row1, row2), dim=-2)  # (M, 3, 3)
            eye3 = torch.eye(3, dtype=self.omega.dtype, device=self.omega.device).unsqueeze(0)
            # Cayley transform: (I + A)^{-1} (I - A) in SO(3) (exact, det == +1)
            return torch.linalg.solve(eye3 + a_mat, eye3 - a_mat)
        a_mat = 0.5 * (self.skew_raw - self.skew_raw.transpose(-1, -2))
        eye_d = torch.eye(self.dim, dtype=a_mat.dtype, device=a_mat.device)
        return torch.linalg.solve(eye_d + a_mat, eye_d - a_mat)

    def forward(self, s: torch.Tensor) -> torch.Tensor:
        q = self.rotation_matrix()
        if self.mode == "block_so3":
            orig = s.shape
            sv = s.reshape(*orig[:-1], self.n_spins, 3)
            out = torch.einsum("...mi,mji->...mj", sv, q)
            return out.reshape(orig)
        return torch.matmul(s, q.transpose(-1, -2))

@dataclass
class CrystalSpinorConfig:
    vocab_size: int = 256
    n_spins: int = 64              # d_model = 3 * n_spins = 192
    n_layers: int = 2              # physical recurrent layers
    n_loops: int = 4               # autonomous fixed-point iterations
    ewald_heads: int = 4           # Causal O(1) Ewald orthogonal memory heads
    ewald_dk: int = 32             # Ewald key dimension per head (capacity ceiling)
    ffn_spins: int = 128           # Product-sphere FFN spinor channels (384 dims)
    chunk_size: int = 16           # Compact-WY chunk length
    dt: float = 0.5                # PCS-WY step size (zero CFL limit)
    enable_precession: bool = True # False => gamma_prec == 0 ablation
    enable_ewald: bool = True      # False => Local-LLG ablation (no Ewald)
    exit_mode: Literal["block_so3", "global_cayley"] = "block_so3"
    logit_scale: float = 8.0       # Fixed geometric logit scale (no LayerNorm!)

    @property
    def d_model(self) -> int:
        return 3 * self.n_spins

    @property
    def ewald_dv(self) -> int:
        if self.d_model % self.ewald_heads != 0:
            raise ValueError("d_model must be divisible by ewald_heads")
        return self.d_model // self.ewald_heads

class CrystalSpinorBlock(nn.Module):
    """Single recurrent layer: PCS-WY + Causal O(1) Ewald + (S^2)^m Mixer.

    Contains ZERO RMSNorm, ZERO LayerNorm, ZERO RoPE.
    """

    def __init__(self, cfg: CrystalSpinorConfig) -> None:
        super().__init__()
        self.cfg = cfg
        d = cfg.d_model
        m = cfg.n_spins

        # 1. Causal O(1) Ewald orthogonal memory projections
        self.enable_ewald = cfg.enable_ewald
        if self.enable_ewald:
            self.ewald_k = nn.Linear(d, cfg.ewald_heads * cfg.ewald_dk, bias=False)
            self.ewald_q = nn.Linear(d, cfg.ewald_heads * cfg.ewald_dk, bias=False)
            # Rational stereographic lift R^{2m} -> (S^2)^m: globally 2-Lipschitz, zero 3D pole!
            self.ewald_v = nn.Linear(d, 2 * m, bias=True)
            self.ewald_beta = nn.Linear(d, cfg.ewald_heads, bias=True)
            self.ewald_out = nn.Linear(d, 2 * m, bias=True)
            nn.init.constant_(self.ewald_beta.bias, -1.0)

        # 2. PCS-WY effective field H(s, ewald, x_anchor) + damping/precession generators
        self.field_from_state = nn.Linear(d, d, bias=True)
        self.field_from_anchor = nn.Linear(d, d, bias=False)
        if self.enable_ewald:
            self.field_from_ewald = nn.Linear(d, d, bias=False)
        # Per-spinor positive Gilbert damping alpha_G = softplus(raw) + 0.05
        self.alpha_proj = nn.Linear(d, m, bias=True)
        nn.init.constant_(self.alpha_proj.bias, -0.5)
        # Per-spinor gyromagnetic precession gamma_prec (disabled cleanly if enable_precession=False)
        self.enable_precession = cfg.enable_precession
        if self.enable_precession:
            self.gamma_proj = nn.Linear(d, m, bias=True)
            nn.init.normal_(self.gamma_proj.bias, mean=0.0, std=0.5)
        # Learnable initial spinor state on S^2 for t=0 boundary
        self.psi0_bloch = nn.Parameter(torch.tensor([[0.0, 0.0, 1.0]]).repeat(m, 1))

        # 3. Product-Sphere (S^2)^{ffn_spins} Channel Mixer via rational stereographic lift
        #    (zero LayerNorm/RMSNorm, globally bounded Lipschitz everywhere!)
        self.mix_up = nn.Linear(d, 2 * cfg.ffn_spins, bias=True)
        self.mix_down = nn.Linear(3 * cfg.ffn_spins, d, bias=True)
        self.mix_gate = nn.Parameter(torch.zeros(m, 1))

    def forward(
        self,
        s_in: torch.Tensor,
        s_anchor: torch.Tensor,
        scan_mode: Literal["chunk_wy", "sequential"] = "chunk_wy",
        chunk_size: Optional[int] = None,
        return_diagnostics: bool = False,
    ) -> Tuple[torch.Tensor, Dict[str, torch.Tensor]]:
        """Forward pass strictly on (S^2)^m -> (S^2)^m."""
        bsz, seq_len, d = s_in.shape
        m = self.cfg.n_spins
        c_sz = self.cfg.chunk_size if chunk_size is None else chunk_size
        diag: Dict[str, torch.Tensor] = {}

        # A. Causal O(1) Ewald reciprocal memory (alpha_recip == 1)
        if self.enable_ewald:
            h_e = self.cfg.ewald_heads
            dk = self.cfg.ewald_dk
            dv = self.cfg.ewald_dv
            phi = observe_activation("ewald_key", project_unit_sphere(self.ewald_k(s_in).reshape(bsz, seq_len, h_e, dk)))
            q = observe_activation("ewald_query", project_unit_sphere(self.ewald_q(s_in).reshape(bsz, seq_len, h_e, dk)))
            v_s2 = observe_activation("sphere_ewald_value", stereographic_to_s2(self.ewald_v(s_in))).reshape(bsz, seq_len, h_e, dv)
            beta_e = observe_activation("ewald_gate", torch.sigmoid(self.ewald_beta(s_in)))
            if scan_mode == "chunk_wy":
                ewald_raw, _ = ewald_delta_chunked(phi, q, v_s2, beta_e, chunk_size=c_sz)
            elif scan_mode == "sequential":
                ewald_raw, _ = ewald_delta_sequential(phi, q, v_s2, beta_e)
            else:
                raise ValueError(f"Unknown scan_mode: {scan_mode}")
            ewald_s2 = observe_activation("sphere_ewald_out", stereographic_to_s2(self.ewald_out(ewald_raw.reshape(bsz, seq_len, d))))
            if return_diagnostics:
                diag["ewald_s_act"] = compute_s_act(ewald_s2).amax()
        else:
            ewald_s2 = None

        # B. Effective 3D field H_{t,c} & PCS-WY temporal scan
        h_vec = self.field_from_state(s_in) + self.field_from_anchor(s_anchor)
        if ewald_s2 is not None:
            h_vec = h_vec + self.field_from_ewald(ewald_s2)
        h_3d = observe_activation("field", h_vec).reshape(bsz, seq_len, m, 3)

        alpha_g = observe_activation("alpha", F.softplus(self.alpha_proj(s_in)) + 0.05)
        if self.enable_precession:
            gamma_p = self.gamma_proj(s_in)
        else:
            gamma_p = torch.zeros_like(alpha_g)

        u_pcs, beta_pcs = build_pcs_factors(h_3d, alpha_g, gamma_p, dt=self.cfg.dt)
        init_bloch = project_product_s2(self.psi0_bloch.reshape(-1)).reshape(m, 3)
        psi0 = bloch_to_spinor_lift(init_bloch).unsqueeze(0).expand(bsz, m, 2).contiguous()

        if scan_mode == "chunk_wy":
            s_pcs_3d, _ = pcs_wy_scan_chunked(u_pcs, beta_pcs, psi0, chunk_size=c_sz)
        elif scan_mode == "sequential":
            s_pcs_3d, _ = pcs_wy_scan_sequential(u_pcs, beta_pcs, psi0)
        else:
            raise ValueError(f"Unknown scan_mode: {scan_mode}")

        s_pcs = observe_activation("sphere_pcs", s_pcs_3d.reshape(bsz, seq_len, d))

        # C. Product-sphere (S^2)^{ffn_spins} channel mixer + pole-free geodesic sphere update
        h_mid = observe_activation("sphere_mixer", stereographic_to_s2(self.mix_up(s_pcs)))
        delta_t = observe_activation("mixer_delta", torch.tanh(self.mix_down(h_mid))).reshape(bsz, seq_len, m, 3)
        # Gate capped at 0.35 => ||s_pcs + gate * delta_t||_2 >= 1 - 0.35*sqrt(3) > 0.39 everywhere!
        gate = 0.35 * torch.sigmoid(self.mix_gate).reshape(1, 1, m, 1)
        s_blended = s_pcs.reshape(bsz, seq_len, m, 3) + gate * delta_t
        s_out = observe_activation("sphere_workspace", project_product_s2(s_blended.reshape(bsz, seq_len, d)))

        if return_diagnostics:
            diag["pcs_s_act"] = compute_s_act(s_pcs).amax()
            diag["mid_s_act"] = compute_s_act(h_mid).amax()
            diag["out_s_act"] = compute_s_act(s_out).amax()
        return s_out, diag
