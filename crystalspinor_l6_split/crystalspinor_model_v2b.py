"""Bounded spinor updates and an aligned Ewald residual."""
import math

import torch

from torch import nn

from torch.nn import functional as F

from crystalspinor_model_v2 import (
    Config,
    CrystalSpinorBlockV2,
    CrystalSpinorV2,
    LinearExit,
    BlockExit,
    LayerState,
    exit_stats,
    direct_linear,
    mixed_linear,
    identity_boundary,
    project_product_s2,
    project_unit_sphere,
    stereographic_to_s2,
    build_pcs_factors,
    tangent_energy,
    lift,
    hopf,
    pcs_matrices,
    pcs_wy_scan_triton,
    pcs_wy_scan_chunked,
    ewald_delta_triton,
    ewald_delta_chunked,
    pcs_recurrent,
    ewald_recurrent,
    pcs_write,
    ewald_write,
    audited_store,
    RADIUS,
    LSB,
    Q214,
    Q411,
    NEAREST,
    TRUNCATE,
    FEEDBACK,
    q115,
    q411,
    pow2_q115,
)

class CrystalSpinorBlockV2B(CrystalSpinorBlockV2):
    def __init__(self, cfg):
        super().__init__(cfg)
        d = cfg.d_model
        # Deterministic overrides must not consume the baseline initialization stream.
        rng = torch.random.default_generator.get_state()
        self.ewald_k_conv = nn.Conv1d(d, d, 2, groups=d, bias=False)
        # Share the output map across heads to retain the matched parameter budget.
        self.ewald_res_proj = nn.Linear(cfg.ewald_dv, cfg.ewald_dv, bias=False)
        torch.random.default_generator.set_state(rng)
        with torch.no_grad():
            self.local.weight.copy_(torch.tensor([0., 0., 1/3, 2/3]))
            self.ewald_k_conv.weight.copy_(torch.tensor([1., 0.]))
            nn.init.eye_(self.ewald_res_proj.weight)
            self.ewald_beta.bias.fill_(-2.)

    @staticmethod
    def taps(conv):
        w = conv.weight
        return w / w.abs().sum(dim=-1, keepdim=True).clamp(min=1.)

    def convolve(self, state, history=None):
        x = F.pad(state, (0, 0, 3, 0)) if history is None else torch.cat((history, state), 1)
        y = F.conv1d(x.transpose(1, 2), self.taps(self.local), self.local.bias, groups=self.cfg.d_model)
        return y.transpose(1, 2).contiguous()

    def key_input(self, state, history=None):
        lag = F.pad(state[:, :-1], (0, 0, 1, 0)) if history is None else history[:, -1:]
        prev, now = self.taps(self.ewald_k_conv)[:, 0].unbind(-1)
        return prev * lag + now * state

    def bank_inputs(self, state, linear, boundary, history=None):
        b, t, _ = state.shape
        h, dk, dv = self.cfg.ewald_heads, self.cfg.ewald_dk, self.cfg.ewald_dv
        shifted = self.key_input(state, history)
        key = project_unit_sphere(linear(self.ewald_k, shifted).reshape(b, t, h, dk))
        query = project_unit_sphere(linear(self.ewald_q, state).reshape(b, t, h, dk))
        value = boundary("sphere_ewald_value", stereographic_to_s2(linear(self.ewald_v, state)))
        return key, query, value.reshape(b, t, h, dv), linear(self.ewald_beta, state).sigmoid()

    def factors(self, state, anchor, read, linear, boundary, dt, alpha_scale, state_gain=1.):
        dynamic = linear(self.field_from_state, state)
        base = linear(self.field_from_anchor, anchor)
        if read is not None:
            reciprocal = boundary("sphere_ewald_out", stereographic_to_s2(
                linear(self.ewald_out, read.flatten(-2))))
            dynamic = dynamic + 1.5 * linear(self.field_from_ewald, reciprocal)
        field = (base + dynamic).unflatten(-1, (-1, 3))
        direction = field if state_gain == 1. else (base + state_gain * dynamic).unflatten(-1, (-1, 3))
        alpha = (F.softplus(linear(self.alpha_proj, state)) + 0.05) * alpha_scale
        gamma = 2. * torch.tanh(linear(self.gamma_proj, state) / 2.) if self.enable_precession else torch.zeros_like(alpha)
        if self.tangent_log is not None:
            self.tangent_args = (project_unit_sphere(direction), alpha, gamma, dt)
        return build_pcs_factors(direction, alpha, gamma, dt, field)

    def mix(self, spins, linear, boundary, read=None):
        pcs = boundary("sphere_pcs", spins.flatten(-2))
        hidden = boundary("sphere_mixer", stereographic_to_s2(linear(self.mix_up, pcs)))
        delta = linear(self.mix_down, hidden).tanh().unflatten(-1, (-1, 3))
        gate = 0.35 * torch.sigmoid(self.mix_gate)
        out = project_product_s2((pcs.unflatten(-1, (-1, 3)) + gate * delta).flatten(-2))
        if read is not None:
            # Preserve the identity path for ordinary reads. Limit each residual
            # to radius 0.70 so the second projection also stays away from zero.
            r = 0.8 * linear(self.ewald_res_proj, read).flatten(-2).unflatten(-1, (-1, 3))
            r = r * torch.rsqrt((r.square().sum(-1, keepdim=True) / .70**2).clamp_min(1.))
            out = project_product_s2(out + r.flatten(-2))
        return boundary("sphere_workspace", out)

    def forward(self, state, anchor, linear, boundary, mode=None, audit=None,
                dt=None, alpha_scale=1.0, alpha_recip=1.0, zero_bank=False, state_gain=1.):
        dt = self.cfg.dt if dt is None else dt
        raw = state
        state = self.convolve(raw)
        initial = self.initial(state.shape[0])
        read = None
        if self.enable_ewald and not zero_bank:
            k, q, v, gate = self.bank_inputs(raw, linear, boundary)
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
        return self.mix(spins, linear, boundary, read)

    def event(self, state, anchor, carry, tick, mode, alpha_recip, zero_bank, read_before_write):
        history = torch.cat((carry.history[:, 1:], state), 1)
        raw = state
        state = self.convolve(raw, carry.history)
        bank = carry.bank
        read = None
        if self.enable_ewald and not zero_bank:
            k, q, v, gate = self.bank_inputs(raw, direct_linear, identity_boundary, carry.history)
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
        return self.mix(hopf(psi).unsqueeze(1), direct_linear, identity_boundary, read), LayerState(psi, bank, history)

class CrystalSpinorV2B(CrystalSpinorV2):
    def __init__(self, cfg):
        nn.Module.__init__(self)
        self.cfg = cfg
        self.token_embed = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.blocks = nn.ModuleList(CrystalSpinorBlockV2B(cfg) for _ in range(cfg.n_layers))
        self.exit_head = LinearExit() if cfg.exit_inside else BlockExit(cfg.n_spins)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        nn.init.normal_(self.lm_head.weight, std=1 / math.sqrt(cfg.d_model))
