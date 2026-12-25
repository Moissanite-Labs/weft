"""CrystalSpinor-1. The workspace is the orthogonal direct sum A ⊕ B."""
import math

import torch
from torch import nn
from torch.nn import functional as F

import crystalspinor_model_v2b as base


class SplitBlock(base.CrystalSpinorBlockV2B):
    """Use the sequence and streaming scans with split projections.

    Both fields see the original token anchor. All recurrent inputs, including
    convolution history, are private to one half. One batched WY scan processes
    both sets of spheres independently.
    """
    def __init__(self, cfg):
        nn.Module.__init__(self)
        self.cfg = cfg
        self.enable_ewald = True
        self.tangent_log = None
        n = cfg.n_spins // 2
        d = 3 * n
        h = cfg.ewald_heads
        if n * 2 != cfg.n_spins or h * cfg.ewald_dv != d or cfg.local_bank:
            raise RuntimeError("Expected two equal sphere groups and one persistent half-width bank")
        self.local = nn.Conv1d(2*d, 2*d, 4, groups=2*d)
        self.ewald_k_conv = nn.Conv1d(d, d, 2, groups=d, bias=False)
        self.ewald_qv_conv = nn.Conv1d(d, d, 2, groups=d, bias=False)
        self.ewald_k = nn.Linear(d, h * cfg.ewald_dk, bias=False)
        self.ewald_q = nn.Linear(d, h * cfg.ewald_dk, bias=False)
        self.ewald_v = nn.Linear(d, 2*n)
        self.ewald_beta = nn.Linear(d, h)
        self.ewald_out = nn.Linear(d, 2*n)
        self.field_from_ewald = nn.Linear(d, d, bias=False)
        self.ewald_res_proj = nn.Linear(cfg.ewald_dv, cfg.ewald_dv, bias=False)
        self.field_from_anchor = nn.Linear(2*d, 2*d, bias=False)
        self.fields = nn.ModuleList(nn.Linear(d, d) for _ in range(2))
        self.alphas = nn.ModuleList(nn.Linear(d, n) for _ in range(2))
        self.gamma_proj = nn.Linear(d, n)
        self.psi0_bloch = nn.Parameter(torch.tensor([[0., 0., 1.]]).repeat(2*n, 1))
        self.mix_up = nn.ModuleList(nn.Linear(d, 2*cfg.ffn_spins) for _ in range(2))
        self.mix_down = nn.ModuleList(nn.Linear(3*cfg.ffn_spins, d) for _ in range(2))
        self.mix_gate = nn.Parameter(torch.zeros(2*n, 1))
        self.clock_exit = base.BlockExit(n)
        with torch.no_grad():
            self.local.weight.copy_(torch.tensor([0., 0., 1/3, 2/3]))
            self.local.bias.zero_()
            self.ewald_k_conv.weight.copy_(torch.tensor([1., 0.]))
            self.ewald_qv_conv.weight.copy_(torch.tensor([0., 1.]))
            self.ewald_beta.bias.fill_(-2.)
            nn.init.eye_(self.ewald_res_proj.weight)
            for alpha in self.alphas:
                alpha.bias.fill_(-.5)
            nn.init.normal_(self.gamma_proj.bias, std=.5)

    @staticmethod
    def taps(conv):
        w = conv.weight
        norm = w.abs().sum(-1, keepdim=True)
        # Leave rounding headroom only on taps that actually need clipping.
        return w / torch.where(norm > 1., norm * (1. + 2**-21), 1.)

    def bank_inputs(self, state, linear, boundary, history=None):
        x = state.chunk(2, -1)[0]
        lag = F.pad(x[:, :-1], (0, 0, 1, 0)) if history is None else history[:, -1:, :x.size(-1)]
        def filtered(conv):
            prev, now = self.taps(conv)[:, 0].unbind(-1)
            return prev * lag + now * x
        shifted = filtered(self.ewald_k_conv)
        qv = filtered(self.ewald_qv_conv)
        h = self.cfg.ewald_heads
        key = base.project_unit_sphere(linear(self.ewald_k, shifted).unflatten(-1, (h, -1)))
        query = base.project_unit_sphere(linear(self.ewald_q, qv).unflatten(-1, (h, -1)))
        v = boundary("sphere_ewald_value", base.stereographic_to_s2(linear(self.ewald_v, qv)))
        return key, query, v.unflatten(-1, (h, -1)), linear(self.ewald_beta, qv).sigmoid()

    def gamma(self, clock, linear):
        g = 2. * torch.tanh(linear(self.gamma_proj, clock) / 2.)
        return torch.cat((torch.zeros_like(g), g), -1)

    def factors(self, state, anchor, read, linear, boundary, dt, alpha_scale, state_gain=1.):
        a, b = state.chunk(2, -1)
        dyn_a = linear(self.fields[0], a)
        if read is not None:
            reciprocal = boundary("sphere_ewald_out", base.stereographic_to_s2(
                linear(self.ewald_out, read.flatten(-2))))
            dyn_a = dyn_a + 1.5 * linear(self.field_from_ewald, reciprocal)
        dynamic = torch.cat((dyn_a, linear(self.fields[1], b)), -1)
        fixed = linear(self.field_from_anchor, anchor)
        field = (fixed + dynamic).unflatten(-1, (-1, 3))
        direction = field if state_gain == 1. else (fixed + state_gain*dynamic).unflatten(-1, (-1, 3))
        raw = torch.cat((linear(self.alphas[0], a), linear(self.alphas[1], b)), -1)
        alpha = (F.softplus(raw) + .05) * alpha_scale
        gamma = self.gamma(b, linear)
        if self.tangent_log is not None:
            self.tangent_args = (base.project_unit_sphere(direction), alpha, gamma, dt)
        return base.build_pcs_factors(direction, alpha, gamma, dt, field)

    def mix(self, spins, linear, boundary, read=None):
        pcs = boundary("sphere_pcs", spins.flatten(-2))
        outputs = []
        for i, x in enumerate(pcs.chunk(2, -1)):
            hidden = boundary("sphere_mixer", base.stereographic_to_s2(linear(self.mix_up[i], x)))
            delta = linear(self.mix_down[i], hidden).tanh().unflatten(-1, (-1, 3))
            gate = .35 * self.mix_gate.chunk(2)[i].sigmoid()
            outputs.append(base.project_product_s2(x + (gate * delta).flatten(-2)))
        a, b = outputs
        if read is not None:
            r = .8 * linear(self.ewald_res_proj, read).flatten(-2).unflatten(-1, (-1, 3))
            r = r * torch.rsqrt((r.square().sum(-1, keepdim=True) / .70**2).clamp_min(1.))
            a = base.project_product_s2(a + r.flatten(-2))
        # [a,0] + [0,Rb] without materializing either zero-padded tensor.
        return boundary("sphere_workspace", torch.cat((a, self.clock_exit(b)), -1))


class SplitConfig(base.Config):
    @property
    def ewald_dv(self):
        return self.d_model // (2 * self.ewald_heads)


class CrystalSpinorL6(base.CrystalSpinorV2B):
    def __init__(self):
        nn.Module.__init__(self)
        cfg = self.cfg = SplitConfig(ewald_heads=2, ffn_spins=264)
        self.token_embed = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.blocks = nn.ModuleList(SplitBlock(cfg) for _ in range(cfg.n_layers))
        self.exit_head = base.BlockExit(cfg.n_spins)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        nn.init.normal_(self.lm_head.weight, std=1 / math.sqrt(cfg.d_model))
        # Without a local reciprocal field B loses the initial north-pole
        # offset. Match its per-coordinate RMS (1.5 / 3) with a private bias.
        with torch.no_grad():
            for block in self.blocks:
                block.fields[1].bias.normal_(std=.5)


def track_e(device):
    """Run the six streaming and arithmetic controls."""
    import benchmark_protocol as protocol

    out = {}
    protocol.track_e(CrystalSpinorL6, device, out)
    if set(out) != {f"E{i}" for i in range(6)} or not all(x["passed"] for x in out.values()):
        raise RuntimeError("Missing or failed control")
    return out
