"""CPU reference for row-wise activation stores and bounded spin refinement."""

from dataclasses import dataclass
import math

import torch
from torch import nn
from torch.nn import functional as F

LSB = 2**-15
Q214 = 2**-14
Q411 = 2**-11
RADIUS = 1 - Q214


def q115(x):
    return (x * 32768).round().clamp(-32768, 32767) * LSB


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


def direct_linear(module, x):
    return module(x)


def identity_boundary(_name, x):
    return x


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


def bounded_llg_factors(field, alpha, gamma, dt=1., magnitude_field=None):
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


def bounded_spin(psi, renormalize):
    if renormalize:
        return RADIUS * unit_spinor(psi)
    # Even between chunk normalizations, cancel radial roundoff growth before
    # adding feedback. This positive scalar has no effect on the Hopf image.
    norm = psi.square().sum((-2, -1), keepdim=True).sqrt()
    return psi * (RADIUS / norm.clamp_min(RADIUS))


def symmetric_store(x, qmax, scope="row", *, archive_margin=False):
    """Nearest-even symmetric quantization, with a unit step for zero rows."""
    axis = -1 if scope == "row" else None
    peak = x.abs().amax(dim=axis, keepdim=True)
    step = peak / qmax
    if archive_margin:
        step = step * (1 + 2**-22)
    step = torch.where(step > 0, step, 1.)
    return (x / step).round().clamp(-qmax, qmax) * step


class CausalPrecision:
    """Evaluation codec. Global mode reproduces the archived CPU evaluator.

    Row Q1.15 uses a symmetric int16 activation codebook by default. The
    power_of_two option retains the archived signed Q1.15 endpoints and scale rounding.
    Recurrent and sphere stores retain their original fixed-point formats.
    """

    def __init__(self, name, scope="row", *, power_of_two=False, legacy_margin=False):
        if name not in ("w8a8", "q115") or scope not in ("global", "row"):
            raise ValueError("Unknown codec or scale scope")
        self.name = name
        self.scope = scope
        self.power_of_two = power_of_two or scope == "global"
        self.legacy_margin = legacy_margin or scope == "global"

    def activation(self, x):
        if self.name == "w8a8":
            return symmetric_store(x, 127, self.scope, archive_margin=self.legacy_margin)
        if self.power_of_two:
            return pow2_q115(x, -1 if self.scope == "row" else None)[0]
        return symmetric_store(x, 32767)

    def linear(self, module, x, *, weight=None):
        w = module.weight if weight is None else weight
        bias = module.bias
        if self.name == "w8a8":
            groups = F.pad(w, (0, (-w.size(-1)) % 128)).unflatten(-1, (-1, 128))
            quant = symmetric_store(groups, 127, archive_margin=True).flatten(1)[:, :w.size(-1)]
        else:
            quant = pow2_q115(w)[0]
            if bias is not None:
                bias = pow2_q115(bias)[0]
        result = F.linear(self.activation(x), quant, bias)
        return self.activation(result) if self.name == "q115" else result

    def boundary(self, name, x):
        return q214(x) if self.name == "q115" else x


class BlockExit(nn.Module):
    """Apply a separate orthogonal Cayley rotation to each sphere."""

    def __init__(self, n_spins):
        super().__init__()
        self.omega = nn.Parameter(torch.zeros(n_spins, 3))

    def rotation_matrix(self):
        w = self.omega
        x, y, z = w.unbind(-1)
        zero = torch.zeros_like(x)
        skew = torch.stack((zero, -z, y, z, zero, -x, -y, x, zero), -1).unflatten(-1, (3, 3))
        # (I + A)^-1 (I - A) = I + 2(A² - A)/(1 + ||omega||²).
        eye = torch.eye(3, dtype=w.dtype, device=w.device)
        return eye + 2 * (skew @ skew - skew) / (1 + w.square().sum(-1, keepdim=True).unsqueeze(-1))

    def forward(self, state):
        spin = state.reshape(*state.shape[:-1], -1, 3)
        return torch.einsum("...mi,mji->...mj", spin, self.rotation_matrix()).reshape_as(state)


@dataclass
class SplitConfig:
    vocab_size: int = 256
    n_spins: int = 64
    n_layers: int = 2
    ewald_heads: int = 2
    ewald_dk: int = 32
    ffn_spins: int = 264
    chunk_size: int = 16
    dt: float = .5
    logit_scale: float = 8.

    @property
    def d_model(self):
        return 3 * self.n_spins

    @property
    def ewald_dv(self):
        return self.d_model // (2 * self.ewald_heads)


class SplitBlock(nn.Module):
    """Keep the delta bank in one half and the precession clock in the other."""

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        n = cfg.n_spins // 2
        d = 3 * n
        h = cfg.ewald_heads
        if n * 2 != cfg.n_spins or h * cfg.ewald_dv != d:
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
        self.clock_exit = BlockExit(n)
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

    def convolve(self, state):
        x = F.pad(state, (0, 0, 3, 0))
        y = F.conv1d(x.transpose(1, 2), self.taps(self.local), self.local.bias, groups=self.cfg.d_model)
        return y.transpose(1, 2).contiguous()

    @staticmethod
    def taps(conv):
        w = conv.weight
        norm = w.abs().sum(-1, keepdim=True)
        # Leave rounding headroom only on taps that actually need clipping.
        return w / torch.where(norm > 1., norm * (1. + 2**-21), 1.)

    def bank_inputs(self, state, linear, boundary):
        x = state.chunk(2, -1)[0]
        lag = F.pad(x[:, :-1], (0, 0, 1, 0))
        def filtered(conv):
            prev, now = self.taps(conv)[:, 0].unbind(-1)
            return prev * lag + now * x
        shifted = filtered(self.ewald_k_conv)
        qv = filtered(self.ewald_qv_conv)
        h = self.cfg.ewald_heads
        key = project_unit_sphere(linear(self.ewald_k, shifted).unflatten(-1, (h, -1)))
        query = project_unit_sphere(linear(self.ewald_q, qv).unflatten(-1, (h, -1)))
        v = boundary("sphere_ewald_value", stereographic_to_s2(linear(self.ewald_v, qv)))
        return key, query, v.unflatten(-1, (h, -1)), linear(self.ewald_beta, qv).sigmoid()

    def gamma(self, clock, linear):
        g = 2. * torch.tanh(linear(self.gamma_proj, clock) / 2.)
        return torch.cat((torch.zeros_like(g), g), -1)

    def factors(self, state, anchor, read, linear, boundary):
        a, b = state.chunk(2, -1)
        dyn_a = linear(self.fields[0], a)
        if read is not None:
            reciprocal = boundary("sphere_ewald_out", stereographic_to_s2(
                linear(self.ewald_out, read.flatten(-2))))
            dyn_a = dyn_a + 1.5 * linear(self.field_from_ewald, reciprocal)
        dynamic = torch.cat((dyn_a, linear(self.fields[1], b)), -1)
        fixed = linear(self.field_from_anchor, anchor)
        field = (fixed + dynamic).unflatten(-1, (-1, 3))
        raw = torch.cat((linear(self.alphas[0], a), linear(self.alphas[1], b)), -1)
        alpha = F.softplus(raw) + .05
        gamma = self.gamma(b, linear)
        return bounded_llg_factors(field, alpha, gamma, self.cfg.dt)

    def mix(self, spins, linear, boundary, read=None):
        pcs = boundary("sphere_pcs", spins.flatten(-2))
        outputs = []
        for i, x in enumerate(pcs.chunk(2, -1)):
            hidden = boundary("sphere_mixer", stereographic_to_s2(linear(self.mix_up[i], x)))
            delta = linear(self.mix_down[i], hidden).tanh().unflatten(-1, (-1, 3))
            gate = .35 * self.mix_gate.chunk(2)[i].sigmoid()
            outputs.append(project_product_s2(x + (gate * delta).flatten(-2)))
        a, b = outputs
        if read is not None:
            r = .8 * linear(self.ewald_res_proj, read).flatten(-2).unflatten(-1, (-1, 3))
            r = r * torch.rsqrt((r.square().sum(-1, keepdim=True) / .70**2).clamp_min(1.))
            a = project_product_s2(a + r.flatten(-2))
        # [a,0] + [0,Rb] without materializing either zero-padded tensor.
        return boundary("sphere_workspace", torch.cat((a, self.clock_exit(b)), -1))

    def forward(self, state, anchor, linear, boundary, fixed_point=False):
        cfg = self.cfg
        spin = lift(project_product_s2(self.psi0_bloch.flatten()).reshape(cfg.n_spins, 3))
        spin = spin.expand(state.size(0), -1, -1, -1)
        bank = spin.new_zeros(state.size(0), cfg.ewald_heads, cfg.ewald_dv, cfg.ewald_dk)
        key, query, value, gate = self.bank_inputs(state, linear, boundary)
        if fixed_point:
            reads = []
            for k, q, v, g in zip(*(x.unbind(1) for x in (key, query, value, gate))):
                error = v - (bank * k.unsqueeze(-2)).sum(-1)
                bank = q411(bank + (g.unsqueeze(-1) * error).unsqueeze(-1) * k.unsqueeze(-2))
                reads.append((bank * q.unsqueeze(-2)).sum(-1))
            read = torch.stack(reads, 1)
        else:
            read, _ = ewald_delta_chunked(key, query, value, gate, cfg.chunk_size, bank)
        u, beta, _ = self.factors(self.convolve(state), anchor, read, linear, boundary)
        if fixed_point:
            spin = q115(RADIUS * spin)
            path = []
            for i, matrix in enumerate(pcs_matrices(u, beta).unbind(1), 1):
                spin = q115(bounded_spin(capply(matrix, spin), i % cfg.chunk_size == 0))
                path.append(spin)
            spins = hopf(torch.stack(path, 1))
        else:
            spins, _ = pcs_wy_scan_chunked(u, beta, spin, cfg.chunk_size)
        return self.mix(spins, linear, boundary, read)


class CrystalSpinorV2(nn.Module):
    """Refine a fixed token anchor and optionally return the final state pair."""

    def __init__(self, cfg=None):
        super().__init__()
        self.cfg = cfg = cfg if cfg is not None else SplitConfig()
        self.token_embed = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.blocks = nn.ModuleList(SplitBlock(cfg) for _ in range(cfg.n_layers))
        self.exit_head = BlockExit(cfg.n_spins)
        self.lm_head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)
        nn.init.normal_(self.lm_head.weight, std=1 / math.sqrt(cfg.d_model))
        with torch.no_grad():
            for block in self.blocks:
                block.fields[1].bias.normal_(std=.5)

    def embed(self, ids, boundary=identity_boundary):
        return boundary("sphere_anchor", project_product_s2(self.token_embed(ids)))

    def refine(self, state, anchor, linear=direct_linear, boundary=identity_boundary, fixed_point=False):
        for block in self.blocks:
            state = block(state, anchor, linear, boundary, fixed_point)
        return state

    def readout(self, state, linear=direct_linear, boundary=identity_boundary):
        state = boundary("sphere_exit", self.exit_head(state))
        weight = project_unit_sphere(self.lm_head.weight)
        out = F.linear(state, weight) if linear is direct_linear else linear(self.lm_head, state, weight=weight)
        return out * (self.cfg.logit_scale / math.sqrt(self.cfg.n_spins))

    def forward(self, ids, depth=6, *, precision=None, return_states=False):
        if depth < 1:
            raise ValueError("Depth must be positive")
        if ids.device.type != "cpu":
            raise ValueError("Expected CPU token IDs")
        linear = precision.linear if precision else direct_linear
        boundary = precision.boundary if precision else identity_boundary
        fixed_point = precision is not None and precision.name == "q115"
        state = anchor = self.embed(ids, boundary)
        for _ in range(depth):
            previous = state
            state = self.refine(state, anchor, linear, boundary, fixed_point)
        logits = self.readout(state, linear, boundary)
        return (logits, previous, state) if return_states else logits


def fp_loss(current, previous):
    """Mean squared Euclidean residual per Bloch triple."""
    return (current - previous).unflatten(-1, (-1, 3)).square().sum(-1).mean()
