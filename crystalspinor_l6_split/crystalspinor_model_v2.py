"""Recurrent model, reduced-precision stores and streaming state."""
from __future__ import annotations

import math

from typing import NamedTuple

import torch

from torch import nn

from torch.nn import functional as F

from crystalspinor_model import (
    CrystalSpinorBlock,
    project_product_s2,
    project_unit_sphere,
    stereographic_to_s2,
)

from crystalspinor_model_v1c import (
    Config,
    LSB,
    NEAREST,
    TRUNCATE,
    FEEDBACK,
    Q411,
    BlockExit,
    q115,
    q411,
    lift,
    hopf,
    capply,
    unit_spinor,
    stable_beta,
    pcs_matrices,
    pcs_wy_scan_chunked,
    ewald_delta_chunked,
    direct_linear,
    mixed_linear,
    identity_boundary,
    _store_q115,
    _ewald_kernel,
)

from triton_crystalspinor_kernels import pcs_wy_scan_triton, ewald_delta_triton

import triton

import triton.language as tl

from triton.language.extra.cuda import libdevice

RADIUS = 1 - 2**-14

Q214 = 2**-14

def q214(x):
    return (x * 16384).round().clamp(-32768, 32767) * Q214


def pow2_q115(x, dim=None):
    """Cover both signed endpoints directly, even immediately above +32767/32768."""
    hi = x.amax(dim=dim, keepdim=True)
    lo = x.amin(dim=dim, keepdim=True)
    peak = torch.maximum(hi, -lo)
    scale = peak.clamp_min(1e-30).log2().ceil().exp2()
    scale = torch.where((hi > scale - scale * LSB) | (lo < -scale), 2 * scale, scale)
    return q115(x / scale) * scale, scale

def build_pcs_factors(field, alpha, gamma, dt=1., magnitude_field=None):
    # Gain changes only the direction. Measure B before applying the gain.
    if magnitude_field is None:
        magnitude_field = field
    norm = field.square().sum(-1)
    direction = field / norm.clamp_min(1e-24).sqrt().unsqueeze(-1)
    axis = torch.where((norm <= 1e-24).unsqueeze(-1), field.new_tensor((0, 0, 1)), direction)
    sq = magnitude_field.square().sum(-1)
    size = torch.where(sq <= 1e-24, 0., sq.clamp_min(1e-24).sqrt())
    y = dt * alpha * size
    return lift(-axis), stable_beta(y, dt * gamma * size), torch.exp(-y)

def tangent_energy(axis, out, alpha, gamma, dt):
    """Frozen-axis derivative in B at the actual output. Orthogonal tangents
    dt alpha (n - (n·s')s') and dt gamma (n × s') share sin²(theta').
    """
    sin2 = torch.linalg.cross(axis, out).square().sum(-1)
    return sin2 * (dt * alpha).square(), sin2 * (dt * gamma).square()

def bounded_spin(psi, renormalize):
    if renormalize:
        return RADIUS * unit_spinor(psi)
    # Even between chunk normalizations, cancel radial roundoff growth before
    # adding feedback. This positive scalar has no effect on the Hopf image.
    norm = psi.square().sum((-2, -1), keepdim=True).sqrt()
    return psi * (RADIUS / norm.clamp_min(RADIUS))

def pcs_write(matrix, psi, mode=None, renormalize=False, audit=None):
    candidate = capply(matrix, psi)
    if renormalize:
        candidate = unit_spinor(candidate)
    if mode is None:
        return candidate
    candidate = bounded_spin(candidate, renormalize)
    stored = q115(candidate, mode)
    if audit is not None:
        audit("pcs_store", candidate, stored, LSB)
    return stored

def ewald_write(key, query, value, beta, bank, alpha_recip=1.0, mode=None, audit=None,
                read_before_write=False):
    prior = alpha_recip * bank
    error = value - (prior * key.unsqueeze(-2)).sum(-1)
    candidate = prior + (beta.unsqueeze(-1) * error).unsqueeze(-1) * key.unsqueeze(-2)
    if mode is not None and getattr(audit, "dynamic", False):
        stored, scale = pow2_q115(candidate, -1)
        audit("ewald_pow2", candidate, stored, scale * LSB)
    else:
        stored = candidate if mode is None else q411(candidate)
        if mode is not None and audit is not None:
            audit("ewald_q411", candidate, stored, Q411)
    read = bank if read_before_write else stored
    return (read * query.unsqueeze(-2)).sum(-1), stored

def pcs_recurrent(matrices, psi, mode, chunk_size, audit=None):
    if matrices.is_cuda:
        return _pcs_cuda(matrices, psi, mode, chunk_size, audit)
    path = []
    residual = 0
    for index, matrix in enumerate(matrices.unbind(1), 1):
        raw = bounded_spin(capply(matrix, psi), index % chunk_size == 0)
        next_psi = q115(raw + residual, mode)
        if audit is not None:
            audit("pcs_store", raw + residual, next_psi, LSB)
            audit.stuck(psi, raw, next_psi)
        if mode == FEEDBACK:
            residual = raw + residual - next_psi
        psi = next_psi
        path.append(psi)
    return torch.stack(path, 1), psi

def ewald_recurrent(key, query, value, beta, bank, alpha_recip, mode, audit=None):
    if key.is_cuda:
        return _ewald_cuda(key, query, value, beta, bank, alpha_recip, mode, audit)
    path = []
    for k, q, v, g in zip(*(x.unbind(1) for x in (key, query, value, beta))):
        out, bank = ewald_write(k, q, v, g, bank, alpha_recip, mode, audit)
        path.append(out)
    return torch.stack(path, 1), bank

class LayerState(NamedTuple):
    spin: torch.Tensor
    bank: torch.Tensor | None
    history: torch.Tensor

class StreamState(NamedTuple):
    tick: int
    layers: tuple[LayerState, ...]

class CrystalSpinorBlockV2(CrystalSpinorBlock):
    def __init__(self, cfg):
        super().__init__(cfg)
        d = cfg.d_model
        self.local = nn.Conv1d(d, d, 4, groups=d)
        with torch.no_grad():
            self.local.weight.copy_(torch.tensor([0., 0., .5, 1.]))
            self.local.bias.zero_()
            self.ewald_beta.bias.fill_(-4.)
            self.mix_gate.zero_()
        self.tangent_log = None

    def convolve(self, state, history=None):
        padded = F.pad(state, (0, 0, 3, 0)) if history is None else torch.cat((history, state), 1)
        return self.local(padded.transpose(1, 2)).transpose(1, 2).contiguous()

    def bank_inputs(self, state, linear, boundary):
        b, t, _ = state.shape
        h, dk, dv = self.cfg.ewald_heads, self.cfg.ewald_dk, self.cfg.ewald_dv
        key = project_unit_sphere(linear(self.ewald_k, state).reshape(b, t, h, dk))
        query = project_unit_sphere(linear(self.ewald_q, state).reshape(b, t, h, dk))
        value = boundary("sphere_ewald_value", stereographic_to_s2(linear(self.ewald_v, state)))
        return key, query, value.reshape(b, t, h, dv), linear(self.ewald_beta, state).sigmoid()

    def initial(self, batch):
        spins = self.cfg.n_spins
        psi = lift(project_product_s2(self.psi0_bloch.flatten()).reshape(spins, 3))
        bank = None
        if self.enable_ewald and not self.cfg.local_bank:
            bank = psi.new_zeros(batch, self.cfg.ewald_heads, self.cfg.ewald_dv, self.cfg.ewald_dk)
        return LayerState(psi.expand(batch, -1, -1, -1), bank, psi.new_zeros(batch, 3, self.cfg.d_model))

    def factors(self, state, anchor, read, linear, boundary, dt, alpha_scale, state_gain=1.):
        dynamic = linear(self.field_from_state, state)
        base = linear(self.field_from_anchor, anchor)
        if read is not None:
            reciprocal = boundary("sphere_ewald_out", stereographic_to_s2(
                linear(self.ewald_out, read.flatten(-2))))
            dynamic = dynamic + linear(self.field_from_ewald, reciprocal)
        field = (base + dynamic).unflatten(-1, (-1, 3))
        direction = field if state_gain == 1. else (base + state_gain * dynamic).unflatten(-1, (-1, 3))
        alpha = (F.softplus(linear(self.alpha_proj, state)) + 0.05) * alpha_scale
        gamma = linear(self.gamma_proj, state) if self.enable_precession else torch.zeros_like(alpha)
        if self.tangent_log is not None:
            self.tangent_args = (project_unit_sphere(direction), alpha, gamma, dt)
        return build_pcs_factors(direction, alpha, gamma, dt, field)

    def mix(self, spins, linear, boundary):
        pcs = boundary("sphere_pcs", spins.flatten(-2))
        hidden = boundary("sphere_mixer", stereographic_to_s2(linear(self.mix_up, pcs)))
        delta = linear(self.mix_down, hidden).tanh().unflatten(-1, (-1, 3))
        gate = self.mix_gate.sigmoid()
        out = project_product_s2((pcs.unflatten(-1, (-1, 3)) + gate * delta).flatten(-2))
        return boundary("sphere_workspace", out)

    def forward(self, state, anchor, linear, boundary, mode=None, audit=None,
                dt=None, alpha_scale=1.0, alpha_recip=1.0, zero_bank=False, state_gain=1.):
        dt = self.cfg.dt if dt is None else dt
        state = self.convolve(state)
        initial = self.initial(state.shape[0])
        read = None
        if self.enable_ewald and not zero_bank:
            k, q, v, gate = self.bank_inputs(state, linear, boundary)
            if self.cfg.local_bank:
                read = (k * q).sum(-1, keepdim=True) * gate.unsqueeze(-1) * v
            elif mode is None:
                scan = ewald_delta_triton if k.is_cuda else ewald_delta_chunked
                read, _ = scan(k, q, v, gate, self.cfg.chunk_size, initial.bank, alpha_recip)
            else:
                read, _ = ewald_recurrent(k, q, v, gate, initial.bank, alpha_recip, mode, audit)
        u, beta, rate = self.factors(state, anchor, read, linear, boundary, dt, alpha_scale, state_gain)
        if mode is None:
            scan = pcs_wy_scan_triton if u.is_cuda else pcs_wy_scan_chunked
            spins, _ = scan(u, beta, initial.spin, self.cfg.chunk_size)
        else:
            start = initial.spin * RADIUS
            if audit is not None:
                audit.rates(rate)
                audit('pcs_initial', start, q115(start, mode), LSB)
            path, _ = pcs_recurrent(pcs_matrices(u, beta), q115(start, mode),
                                    mode, self.cfg.chunk_size, audit)
            spins = hopf(path)
            if audit is not None:
                audit.denominators.append(path.square().sum((-2, -1)).amin())
        if self.tangent_log is not None:
            axis, alpha, gamma, dt = self.tangent_args
            mer, az = tangent_energy(axis, spins, alpha, gamma, dt)
            self.tangent_log.append(torch.stack((mer.sum(dtype=torch.float64), az.sum(dtype=torch.float64),
                                                 mer.new_tensor(mer.numel(), dtype=torch.float64))))
            del self.tangent_args
        return self.mix(spins, linear, boundary)

    def event(self, state, anchor, carry, tick, mode, alpha_recip, zero_bank, read_before_write):
        history = torch.cat((carry.history[:, 1:], state), 1)
        state = self.convolve(state, carry.history)
        bank = carry.bank
        read = None
        if self.enable_ewald and not zero_bank:
            k, q, v, gate = self.bank_inputs(state, direct_linear, identity_boundary)
            if self.cfg.local_bank:
                read = (k * q).sum(-1, keepdim=True) * gate.unsqueeze(-1) * v
            else:
                read, bank = ewald_write(k[:, 0], q[:, 0], v[:, 0], gate[:, 0], bank,
                                         alpha_recip, mode, read_before_write=read_before_write)
                read = read.unsqueeze(1)
        u, beta, _ = self.factors(state, anchor, read, direct_linear, identity_boundary,
                                  self.cfg.dt, 1.0)
        psi = pcs_write(pcs_matrices(u[:, 0], beta[:, 0]), carry.spin, mode,
                        tick % self.cfg.chunk_size == 0)
        return self.mix(hopf(psi).unsqueeze(1), direct_linear, identity_boundary), LayerState(psi, bank, history)

class LinearExit(nn.Module):
    """Twelve unrestricted 4x4 cross-triple maps, repeated four times (192 parameters)."""
    def __init__(self):
        super().__init__()
        init = torch.diag(torch.tensor([.85, .95, 1.05, 1.1]))
        self.weight = nn.Parameter(init.repeat(12, 1, 1))

    def forward(self, state):
        mixed = torch.einsum("...rmi,mji->...rmj", state.unflatten(-1, (4, 12, 4)), self.weight)
        return project_product_s2(mixed.flatten(-3))

def exit_stats(net):
    head = net.exit_head
    linear = isinstance(head, LinearExit)
    matrix = (head.weight if linear else head.rotation_matrix()).detach().double()
    sv = torch.linalg.svdvals(matrix)
    det = torch.linalg.det(matrix).prod() ** (4 if linear else 1)
    return dict(condition_number=(sv.max()/sv.min()).item(), determinant=det.item(),
                block_det=torch.linalg.det(matrix).tolist())

class CrystalSpinorV2(nn.Module):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.token_embed = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.blocks = nn.ModuleList(CrystalSpinorBlockV2(cfg) for _ in range(cfg.n_layers))
        self.exit_head = LinearExit() if cfg.exit_inside else BlockExit(cfg.n_spins)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        nn.init.normal_(self.lm_head.weight, std=1 / math.sqrt(cfg.d_model))

    def embed(self, ids, boundary=identity_boundary):
        return boundary("sphere_anchor", project_product_s2(self.token_embed(ids)))

    def refine(self, state, anchor, linear=direct_linear, boundary=identity_boundary,
               mode=None, audit=None, dt=None, alpha_scale=1.0, alpha_recip=1.0, zero_bank=False, state_gain=1.):
        for block in self.blocks:
            state = block(state, anchor, linear, boundary, mode, audit, dt, alpha_scale,
                          alpha_recip, zero_bank, state_gain)
        if self.cfg.exit_inside:
            state = boundary("sphere_exit", self.exit_head(state))
        return state

    def readout(self, state, position=None, linear=direct_linear, boundary=identity_boundary):
        if position is not None:
            state = state[position] if isinstance(position, tuple) else state[:, position]
        if not self.cfg.exit_inside:
            state = boundary("sphere_exit", self.exit_head(state))
        weight = project_unit_sphere(self.lm_head.weight)
        if linear is direct_linear or linear is mixed_linear:
            out = F.linear(state, weight)
        else:
            out = linear(self.lm_head, state, weight=weight)
        return out * (self.cfg.logit_scale / math.sqrt(self.cfg.n_spins))

    def initial_state(self, batch, depth=4, mode=None, *, zero_bank=False):
        if mode == FEEDBACK:
            raise ValueError("Feedback requires the full recurrent path")
        if depth < 1:
            raise ValueError("Streaming depth must be positive")
        mode_initial = []
        for _ in range(depth):
            for block in self.blocks:
                spin, bank, history = block.initial(batch)
                mode_initial.append(LayerState(q115(RADIUS * spin, mode) if mode else spin, None if zero_bank else bank, history))
        return StreamState(0, tuple(mode_initial))

    def step(self, event, state, *, mode=None, alpha_recip=1.0, zero_bank=False,
             read_before_write=False):
        """Commit one byte event, reading the updated bank by default."""
        anchor = self.embed(event.unsqueeze(1))
        work = anchor
        carries = []
        tick = state.tick + 1
        for index, carry in enumerate(state.layers):
            work, new_carry = self.blocks[index % len(self.blocks)].event(
                work, anchor, carry, tick, mode, alpha_recip, zero_bank, read_before_write)
            carries.append(new_carry)
            if self.cfg.exit_inside and (index + 1) % len(self.blocks) == 0:
                work = self.exit_head(work)
        return self.readout(work).squeeze(1), StreamState(tick, tuple(carries))

@triton.jit
def _pcs_kernel(mats, initial, path, final, stats, streams: tl.constexpr,
                ticks, chunk: tl.constexpr, nearest: tl.constexpr, feedback: tl.constexpr, audit: tl.constexpr,
                lanes: tl.constexpr):
    stream = tl.program_id(0) * lanes + tl.arange(0, lanes)
    mask = stream < streams
    a = tl.load(initial + stream * 4, mask, 0)
    b = tl.load(initial + stream * 4 + 1, mask, 0)
    c = tl.load(initial + stream * 4 + 2, mask, 0)
    d = tl.load(initial + stream * 4 + 3, mask, 0)
    peaks = tl.full((lanes,), 0, tl.float32)
    worst = tl.full((lanes,), 0, tl.float32)
    clips = tl.full((lanes,), 0, tl.int32)
    nonfinite = tl.full((lanes,), 0, tl.int32)
    ra = tl.full((lanes,), 0., tl.float32)
    rb, rc, rd = ra, ra, ra
    stuck, eligible = clips, clips
    for tick in range(ticks):
        offset = (tick * streams + stream) * 8
        r00 = tl.load(mats + offset, mask, 0)
        r01 = tl.load(mats + offset + 1, mask, 0)
        r10 = tl.load(mats + offset + 2, mask, 0)
        r11 = tl.load(mats + offset + 3, mask, 0)
        i00 = tl.load(mats + offset + 4, mask, 0)
        i01 = tl.load(mats + offset + 5, mask, 0)
        i10 = tl.load(mats + offset + 6, mask, 0)
        i11 = tl.load(mats + offset + 7, mask, 0)
        aa = (r00 * a - i00 * b) + (r01 * c - i01 * d)
        bb = (r00 * b + i00 * a) + (r01 * d + i01 * c)
        cc = (r10 * a - i10 * b) + (r11 * c - i11 * d)
        dd = (r10 * b + i10 * a) + (r11 * d + i11 * c)
        norm = tl.sqrt(tl.maximum(((aa * aa + bb * bb) + cc * cc) + dd * dd, 1e-30))
        radius = 1. - 1./16384.
        if (tick + 1) % chunk == 0:
            small = norm <= 1.e-15
            aa, bb = tl.where(small,1.,aa/norm), tl.where(small,0.,bb/norm)
            cc, dd = tl.where(small,0.,cc/norm), tl.where(small,0.,dd/norm)
            aa,bb,cc,dd = radius*aa,radius*bb,radius*cc,radius*dd
        else:
            scale = radius / tl.maximum(radius, norm)
            aa,bb,cc,dd = scale*aa,scale*bb,scale*cc,scale*dd
        old = (a,b,c,d)
        raw = (aa,bb,cc,dd)
        if feedback:
            aa,bb,cc,dd = aa+ra,bb+rb,cc+rc,dd+rd
        a = _store_q115(aa, nearest)
        b = _store_q115(bb, nearest)
        c = _store_q115(cc, nearest)
        d = _store_q115(dd, nearest)
        if feedback:
            ra,rb,rc,rd = aa-a,bb-b,cc-c,dd-d
        if audit:
            values = ((aa, a), (bb, b), (cc, c), (dd, d))
            for channel in tl.static_range(4):
                x, stored = values[channel]
                changed = (old[channel] != 0.) & (raw[channel] != old[channel])
                eligible += changed.to(tl.int32)
                stuck += (changed & (stored == old[channel])).to(tl.int32)
                absolute = tl.abs(x)
                good = absolute < float("inf")
                nonfinite += (~good).to(tl.int32)
                peaks = tl.maximum(peaks, tl.where(good, absolute, 0.0))
                worst = tl.maximum(worst, tl.where(good, tl.abs(x - stored) * 32768.0, 0.0))
                clips += ((x < -1.0) | (x > 32767.0 / 32768.0)).to(tl.int32)
        pos = (tick * streams + stream) * 4
        tl.store(path + pos, a, mask)
        tl.store(path + pos + 1, b, mask)
        tl.store(path + pos + 2, c, mask)
        tl.store(path + pos + 3, d, mask)
    tl.store(final + stream * 4, a, mask)
    tl.store(final + stream * 4 + 1, b, mask)
    tl.store(final + stream * 4 + 2, c, mask)
    tl.store(final + stream * 4 + 3, d, mask)
    if audit:
        tl.store(stats + stream * 6, peaks, mask)
        tl.store(stats + stream * 6 + 1, worst, mask)
        tl.store(stats + stream * 6 + 2, clips, mask)
        tl.store(stats + stream * 6 + 3, nonfinite, mask)
        tl.store(stats + stream * 6 + 4, stuck, mask)
        tl.store(stats + stream * 6 + 5, eligible, mask)

def _pcs_cuda(matrices, psi, mode, chunk_size, audit):
    batch, ticks, spins = matrices.shape[:3]
    streams = batch * spins
    matrices = matrices.transpose(0, 1).contiguous()
    path = psi.new_empty((ticks, batch, spins, 2, 2))
    final = torch.empty_like(psi, memory_format=torch.contiguous_format)
    stats = psi.new_empty((streams, 6)) if audit is not None else final
    _pcs_kernel[(triton.cdiv(streams, 32),)](
        matrices, psi.contiguous(), path, final, stats, streams, ticks, chunk_size,
        mode != TRUNCATE, mode == FEEDBACK, audit is not None, 32, num_warps=1, enable_fp_fusion=False)
    if audit is not None:
        audit.kernel("pcs_store", stats, path.numel())
    return path.transpose(0, 1), final

def _ewald_cuda(key, query, value, beta, bank, alpha_recip, mode, audit):
    batch, ticks, heads, dk = key.shape
    dv = value.shape[-1]
    key, query, value, beta = (x.transpose(0, 1).contiguous() for x in (key, query, value, beta))
    out = torch.empty_like(value)
    final = torch.empty_like(bank, memory_format=torch.contiguous_format)
    rows = batch * heads * dv
    stats = bank.new_empty((rows, 4)) if audit is not None else final
    _ewald_kernel[(rows,)](key, query, value, beta, bank.contiguous(), out, final, stats,
                          ticks, batch * heads, dk, dv, alpha_recip, getattr(audit, 'dynamic', False),
                          audit is not None, triton.next_power_of_2(dk), num_warps=1,
                          enable_fp_fusion=False)
    if audit is not None:
        audit.kernel("ewald_pow2" if audit.dynamic else "ewald_q411", stats, ticks * bank.numel())
    return out.transpose(0, 1), final

@triton.jit
def _audit_store(X, Out, Stats, Lo, Hi, size, kind: tl.constexpr, block: tl.constexpr):
    pid = tl.program_id(0)
    i = pid * block + tl.arange(0, block)
    mask = i < size
    x = tl.load(X+i, mask, 0.)
    if kind == 0:
        step = 1. / 16384.
        bound = 2.
        high = 2. - step
    else:
        lo = tl.load(Lo)
        hi = tl.load(Hi)
        peak = tl.maximum(-lo, hi)
        if kind == 1:
            bits = tl.maximum(peak, 1.e-30).to(tl.int32, bitcast=True)
            scale = ((bits + 0x007fffff) & 0x7f800000).to(tl.float32, bitcast=True)
            outside = (hi > scale - scale/32768.) | (-lo > scale)
            bound = tl.where(outside, 2.*scale, scale)
            step = bound / 32768.
            high = bound-step
        else:
            step = tl.where(peak > 0, (peak / 127.) * 1.000000238418579, 1.)
            bound = 127. * step
            high = bound
    y = tl.maximum(-bound, tl.minimum(high, libdevice.rint(x / step)*step))
    tl.store(Out+i, y, mask)
    good = (tl.abs(x) < float("inf")) & (tl.abs(y) < float("inf"))
    tl.store(Stats + 4*pid, tl.max(tl.where(good, tl.abs(x), 0.), 0))
    tl.store(Stats + 4*pid+1, tl.max(tl.where(good, tl.abs(x-y)/step, 0.), 0))
    tl.store(Stats + 4*pid+2, tl.sum((mask & ((x < -bound) | (x > high))).to(tl.int32), 0))
    tl.store(Stats + 4*pid+3, tl.sum((mask & ~good).to(tl.int32), 0))

def audited_store(x, kind, audit, name):
    x = x.contiguous()
    lo, hi = torch.aminmax(x) if kind else (x, x)
    count = triton.cdiv(x.numel(), 4096)
    stats = x.new_empty(count, 4)
    y = torch.empty_like(x)
    _audit_store[(count,)](x, y, stats, lo, hi, x.numel(), kind, 4096,
                           num_warps=4, enable_fp_fusion=False)
    audit.kernel(name, stats, x.numel())
    return y
