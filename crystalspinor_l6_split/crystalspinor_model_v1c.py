"""Fixed-point stores and scan primitives."""
from __future__ import annotations

from dataclasses import dataclass

import torch

from crystalspinor_model import CrystalSpinorConfig, IsometricExitHead

LSB = 2 ** -15

FEEDBACK = "error_feedback"

Q411 = 2**-11

NEAREST = "round_half_even"

TRUNCATE = "truncate"

def q115(x, mode=NEAREST):
    if mode not in (NEAREST, TRUNCATE, FEEDBACK):
        raise ValueError(f"Unknown Q1.15 rounding {mode!r}")
    scale = x * 32768
    code = scale.round() if mode != TRUNCATE else scale.trunc()
    return code.clamp(-32768, 32767) * LSB

def q411(x):
    return (x * 2048).round().clamp(-16384, 16383) * Q411

def stable_beta(y, phi):
    """Real channels of 1 - exp(-y + i phi), including at odd multiples of pi."""
    radius = torch.exp(-y)
    sine, cosine = phi.sin(), phi.cos()
    # Use the complementary form for cos(phi) < 0, where it is well-conditioned.
    denominator = 1 + cosine.clamp_min(0)
    angular = torch.where(cosine >= 0, sine.square() / denominator, 1 - cosine)
    return torch.stack((-torch.expm1(-y) + radius * angular, -radius * sine), -1)

def lift(s):
    x, y, z = s.unbind(-1)
    north = z >= 0
    denom = (2 * (1 + torch.where(north, z, -z))).sqrt()
    large = denom * 0.5
    zero = torch.zeros_like(x)
    return torch.stack((torch.where(north, large, x / denom),
                        torch.where(north, zero, -y / denom),
                        torch.where(north, x / denom, large),
                        torch.where(north, y / denom, zero)), -1).unflatten(-1, (2, 2))

def hopf(psi):
    a, b, c, d = psi.flatten(-2).unbind(-1)
    upper, lower = a.square() + b.square(), c.square() + d.square()
    norm = upper + lower
    good = norm > 1e-30
    denom = torch.where(good, norm, 1)
    return torch.stack((2 * (a * c + b * d) / denom,
                        2 * (a * d - b * c) / denom,
                        torch.where(good, (upper - lower) / denom, 1)), -1)

def unit_spinor(psi):
    sq = psi.square().sum((-2, -1), keepdim=True)
    north = psi.new_tensor([[1., 0.], [0., 0.]])
    return torch.where(sq <= 1e-30, north, psi / sq.clamp_min(1e-30).sqrt())

def pcs_matrices(u, beta):
    """2x2 complex operators represented as a pair of real 2x2 matrices."""
    real, imag = u.unbind(-1)
    outer = real.unsqueeze(-1) * real.unsqueeze(-2) + imag.unsqueeze(-1) * imag.unsqueeze(-2)
    cross = imag.unsqueeze(-1) * real.unsqueeze(-2) - real.unsqueeze(-1) * imag.unsqueeze(-2)
    r, i = beta[..., 0, None, None], beta[..., 1, None, None]
    eye = torch.eye(2, dtype=u.dtype, device=u.device)
    return torch.stack((eye - (r * outer - i * cross), -(i * outer + r * cross)), -3)

def cmatrix_mul(left, right):
    ar, ai = left.unbind(-3)
    br, bi = right.unbind(-3)
    return torch.stack((ar @ br - ai @ bi, ar @ bi + ai @ br), -3)

def capply(matrix, spin):
    real, imag = matrix.unbind(-3)
    x, y = spin.unbind(-1)
    # Elementwise dot products avoid small GEMM dispatch in the event path.
    x, y = x.unsqueeze(-2), y.unsqueeze(-2)
    return torch.stack(((real * x - imag * y).sum(-1),
                        (real * y + imag * x).sum(-1)), -1)

def normalize_matrix(matrix):
    return matrix / matrix.square().sum((-3, -2, -1), keepdim=True).clamp_min(1e-30).sqrt()

def inclusive_prefix(values, axis, compose):
    """Work-efficient ordered scan. Batches all independent pairs at each tree level."""
    length = values[0].shape[axis]
    if length == 1:
        return values

    def select(items, start, end, stride):
        index = (slice(None),) * axis + (slice(start, end, stride),)
        return tuple(item[index] for item in items)

    paired = compose(select(values, 1, None, 2), select(values, 0, length - 1, 2))
    odd = inclusive_prefix(paired, axis, compose)
    count = (length - 1) // 2
    even_tail = compose(select(values, 2, None, 2), select(odd, 0, count, 1))
    interleaved = []
    for original, o, e in zip(values, odd, even_tail):
        evens = torch.cat((original.narrow(axis, 0, 1), e), axis)
        both = torch.stack((evens.narrow(axis, 0, length // 2), o), axis + 1).flatten(axis, axis + 1)
        interleaved.append(torch.cat((both, evens.narrow(axis, length // 2, 1)), axis) if length % 2 else both)
    return tuple(interleaved)

def pad_time(x, chunk_size):
    if chunk_size < 1 or x.shape[1] < 1:
        raise ValueError("Scan requires a positive chunk size and at least one event")
    pad = (-x.shape[1]) % chunk_size
    return torch.cat((x, x.new_zeros((x.shape[0], pad, *x.shape[2:]))), dim=1) if pad else x

def pcs_wy_scan_chunked(u, beta, psi0, chunk_size=16):
    """Apply the same WY products by composing real 2x2 PCS transfers directly."""
    length = u.shape[1]
    matrices = pcs_matrices(pad_time(u, chunk_size), pad_time(beta, chunk_size))
    matrices = matrices.unflatten(1, (-1, chunk_size))
    within, = inclusive_prefix((matrices,), 2, lambda a, b: (cmatrix_mul(a[0], b[0]),))
    ends = normalize_matrix(within[:, :, -1])
    starts, = inclusive_prefix((ends,), 1, lambda a, b: (normalize_matrix(cmatrix_mul(a[0], b[0])),))
    initial = psi0.unsqueeze(1)
    inputs = torch.cat((initial, unit_spinor(capply(starts[:, :-1], initial))), dim=1)
    path = capply(within, inputs.unsqueeze(2)).flatten(1, 2)[:, :length]
    return hopf(path), unit_spinor(path[:, -1])

def ewald_delta_chunked(key, query, value, beta, chunk_size=16, m0=None, alpha_recip=1.0):
    """Vectorized Compact-WY solves and an ordered affine prefix over chunk carries."""
    if not 0 < alpha_recip <= 1:
        raise ValueError("alpha_recip must lie in (0, 1]")
    length = key.shape[1]
    k, q, v, gate = (pad_time(x, chunk_size).unflatten(1, (-1, chunk_size)).transpose(2, 3)
                     for x in (key, query, value, beta.unsqueeze(-1)))
    decay = alpha_recip ** torch.arange(1, chunk_size + 1, device=k.device, dtype=k.dtype)
    v_unscaled = v / decay[:, None]
    eye = torch.eye(k.shape[-1], dtype=k.dtype, device=k.device)
    mask = torch.arange(chunk_size, device=k.device)
    lower = mask[:, None] > mask[None, :]
    gram = k @ k.transpose(-1, -2)
    # The diagonal is structurally one, and its value is ignored by the solver.
    coeff = torch.where(lower, gram * gate, 0)
    rhs = torch.cat((k, v_unscaled), dim=-1) * gate
    p, u = torch.linalg.solve_triangular(coeff, rhs, upper=False, unitriangular=True).split(
        (k.shape[-1], v.shape[-1]), dim=-1)
    kt = k.transpose(-1, -2)
    full_decay = decay[-1]
    transfer = full_decay * (eye - kt @ p)
    drive = full_decay * (kt @ u)
    if m0 is None:
        m0 = k.new_zeros((k.shape[0], k.shape[2], v.shape[-1], k.shape[-1]))
    initial = m0.transpose(-1, -2).unsqueeze(1)

    def compose(later, earlier):
        a, b = later
        c, d = earlier
        return a @ c, a @ d + b

    a, b = inclusive_prefix((transfer, drive), 1, compose)
    starts = torch.cat((initial, a[:, :-1] @ initial + b[:, :-1]), dim=1)
    read = torch.where(~lower.T, q @ kt, 0)
    out = decay[:, None] * (q @ starts + read @ (u - p @ starts))
    # Padded events are no-ops in the true state. Undo their pure decay.
    last = (a[:, -1:] @ initial + b[:, -1:]).squeeze(1) / alpha_recip ** ((-length) % chunk_size)
    return out.transpose(2, 3).flatten(1, 2)[:, :length], last.transpose(-1, -2)

@dataclass
class Config(CrystalSpinorConfig):
    local_bank: bool = False
    exit_inside: bool = False

def direct_linear(module, x):
    return module(x)

def mixed_linear(module, x):
    with torch.autocast("cuda", dtype=torch.bfloat16):
        return module(x).float()

def identity_boundary(_name, x):
    return x

class BlockExit(IsometricExitHead):
    def rotation_matrix(self):
        w = self.omega
        x, y, z = w.unbind(-1)
        zero = torch.zeros_like(x)
        skew = torch.stack((zero, -z, y, z, zero, -x, -y, x, zero), -1).unflatten(-1, (3, 3))
        # (I + A)^-1 (I - A) = I + 2(A² - A)/(1 + ||omega||²).
        eye = torch.eye(3, dtype=w.dtype, device=w.device)
        return eye + 2 * (skew @ skew - skew) / (1 + w.square().sum(-1, keepdim=True).unsqueeze(-1))

import triton

import triton.language as tl

from triton.language.extra.cuda import libdevice

@triton.jit
def _store_q115(x, nearest: tl.constexpr):
    scaled = x * 32768.0
    code = libdevice.rint(scaled) if nearest else libdevice.trunc(scaled)
    return tl.minimum(32767.0, tl.maximum(-32768.0, code)) * (1.0 / 32768.0)

@triton.jit
def _ewald_kernel(keys, queries, values, gates, initial, path, final, stats,
                  ticks, heads: tl.constexpr, dk: tl.constexpr, dv: tl.constexpr,
                  alpha: tl.constexpr, dynamic: tl.constexpr, audit: tl.constexpr,
                  width: tl.constexpr):
    row = tl.program_id(0)
    stream, channel = row // dv, row % dv
    column = tl.arange(0, width)
    mask = column < dk
    bank = tl.load(initial + row * dk + column, mask, 0)
    peaks = tl.full((width,), 0, tl.float32)
    worst = tl.full((width,), 0, tl.float32)
    clips = tl.full((width,), 0, tl.int32)
    nonfinite = tl.full((width,), 0, tl.int32)
    for tick in range(ticks):
        offset = tick * heads + stream
        k = tl.load(keys + offset * dk + column, mask, 0)
        q = tl.load(queries + offset * dk + column, mask, 0)
        v = tl.load(values + offset * dv + channel)
        gate = tl.load(gates + offset)
        prior = alpha * bank
        error = v - tl.sum(prior * k, 0)
        candidate = prior + (gate * error) * k
        if dynamic:
            # A rounded reciprocal loses the first float above +32767/32768.
            # Compare endpoints directly before any rounding or clipping.
            positive = tl.max(candidate, 0)
            negative = -tl.min(candidate, 0)
            peak = tl.maximum(positive, negative)
            # Obtain 2**ceil(log2(peak)) without an approximate transcendental.
            bits = tl.maximum(peak, 1.e-30).to(tl.int32, bitcast=True)
            scale = ((bits + 0x007fffff) & 0x7f800000).to(tl.float32, bitcast=True)
            outside = (positive > scale - scale/32768.) | (negative > scale)
            scale = tl.where(outside, 2.*scale, scale)
            bank = _store_q115(candidate/scale,True)*scale
            step = scale/32768.
            high = scale-step
        else:
            scale = 8.
            step = 1./2048.
            high = scale-step
            bank = tl.maximum(-8.,tl.minimum(high,libdevice.rint(candidate*2048.)*step))
        if audit:
            absolute = tl.abs(candidate)
            good = absolute < float("inf")
            nonfinite += (mask & ~good).to(tl.int32)
            peaks = tl.maximum(peaks, tl.where(good & mask, absolute, 0.0))
            worst = tl.maximum(worst, tl.where(good & mask, tl.abs(candidate - bank) / step, 0.0))
            clips += (mask & ((candidate < -scale) | (candidate > high))).to(tl.int32)
        tl.store(path + offset * dv + channel, tl.sum(bank * q, 0))
    tl.store(final + row * dk + column, bank, mask)
    if audit:
        tl.store(stats + row * 4, tl.max(peaks, 0))
        tl.store(stats + row * 4 + 1, tl.max(worst, 0))
        tl.store(stats + row * 4 + 2, tl.sum(clips, 0))
        tl.store(stats + row * 4 + 3, tl.sum(nonfinite, 0))
