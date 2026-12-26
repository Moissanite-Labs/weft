"""Verify the split-spin reference on CPU, with independent rational checks."""

import argparse
from fractions import Fraction as Q
from itertools import product
import json
import os
from pathlib import Path
import sys


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def exact_oracle():
    counts = {}

    def equal(group, actual, expected):
        require(actual == expected, f"{group}: {actual!r} != {expected!r}")
        counts[group] = counts.get(group, 0) + 1

    def quantize(rows, bits, *, whole=False, dyadic=False):
        limit = 2**(bits - 1)
        lower = -limit if dyadic else 1 - limit
        upper = limit - 1
        result = []
        for row in rows:
            values = sum(rows, ()) if whole else row
            if dyadic:
                scale = Q(1)
                if any(values):
                    while max(values) > scale * Q(upper, limit) or min(values) < -scale:
                        scale *= 2
                    while max(values) <= scale * Q(upper, 2 * limit) and min(values) >= -scale / 2:
                        scale /= 2
                step = scale / limit
            else:
                step = max(map(abs, values)) / upper or Q(1)
            result.append(tuple(step * max(lower, min(upper, round(x / step))) for x in row))
        return tuple(result)

    zero = (Q(0), Q(0))
    prefix = ((Q(1), Q(1, 3)), zero)
    suffixes = [(Q(x, 2), Q(y, 3)) for x, y in product(range(-3, 4), repeat=2)]
    for bits, dyadic in ((8, False), (16, False), (16, True)):
        baseline = quantize(prefix, bits, dyadic=dyadic)
        for suffix in suffixes:
            equal("row_prefix", quantize(prefix + (suffix,), bits, dyadic=dyadic)[:2], baseline)
        global_output = quantize(prefix, bits, whole=True, dyadic=dyadic)
        altered = quantize(prefix + ((Q(11), Q(0)),), bits, whole=True, dyadic=dyadic)
        equal("global_positive_control", global_output[0] != altered[0], True)
        equal("zero_row", baseline[1], zero)
    for high in (127, 32767):
        row = (Q(high), Q(1, 2), Q(3, 2), Q(-3, 2))
        equal("nearest_even", quantize((row,), high.bit_length() + 1)[0],
              (high, 0, 2, -2))
    endpoints = ((Q(-1), Q(32767, 32768)),)
    equal("signed_endpoints", quantize(endpoints, 16, dyadic=True), endpoints)
    equal("signed_endpoint_spill", quantize(((Q(1), Q(1, 32768)),), 16, dyadic=True),
          ((Q(1), Q(0)),))

    # In the frozen-field eigenbasis the stable chart coordinate is the
    # damped spinor component divided by its undamped component. A rational
    # complex multiplier supplies a unit phase and a separate damping radius.
    for radius, x, y in product((Q(1, 4), Q(1, 2), Q(3, 4), Q(1)), range(-2, 3), range(-2, 3)):
        real, imag = radius * Q(3, 5), radius * Q(4, 5)
        u, v = real * x - imag * y, imag * x + real * y
        equal("frozen_field_chart", u*u + v*v, radius**2 * (x*x + y*y))
    for radius in (Q(1, 4), Q(1, 2), Q(3, 4), Q(1)):
        # The relative phase and damping leave both eigenlines fixed. Over
        # four steps the squared stable-chart distance scales as radius**8.
        u, v = Q(1, 5), Q(2, 5)
        initial_sq = u*u + v*v
        for _ in range(4):
            u, v = radius * (3*u - 4*v) / 5, radius * (4*u + 3*v) / 5
        equal("frozen_field_four_steps", u*u + v*v, radius**8 * initial_sq)

    # First-address projections for two normalized writes. Apply the
    # right-side factor and, for a repeated value, the left-side factor.
    # This exclusion check has no balanced write in the CPU model.
    for s, rho in product((Q(0), Q(1, 2), Q(3, 4), Q(1)), (Q(0), Q(3, 5), Q(1))):
        g = 1 - s*s
        delta = g - g*g*rho*rho
        right = g - (1-s)*g*rho*rho
        injected = g*rho
        equal("distinct_value_projection", right - delta, g*s*(1-s)*rho*rho)
        equal("repeated_value_projection", (delta + injected) - (s*right + injected),
              g*(1-s)*(1-rho*rho))
        for m in (2, 3, 4, 8):
            # With orthogonal keys, right multiplication shrinks only
            # the addressed column. Left multiplication shrinks every
            # column along the shared value. Start from a zero bank row.
            row = [Q(0)] * m
            for addressed in range(m):
                row[addressed] *= s
                row = [s * entry for entry in row]
                row[addressed] += g
            equal("repeated_value_multiplicity", row[0], g*s**(m-1))
    return {"checks": sum(counts.values()), "groups": counts}


def difference(torch, a, b):
    require(bool(torch.isfinite(a).all() and torch.isfinite(b).all()), "Non-finite logits")
    return {
        "changed_logits": int((a.contiguous().view(torch.int32) != b.contiguous().view(torch.int32)).sum()),
        "max_abs_diff": (a - b).abs().max().item(),
    }


def gradient_probe(torch, model, net, ids, precision=None):
    linear = precision.linear if precision else model.direct_linear
    boundary = precision.boundary if precision else model.identity_boundary
    fixed = precision is not None and precision.name == "q115"
    anchor = net.embed(ids, boundary).detach().requires_grad_(True)
    state = anchor
    for _ in range(4):
        state = net.refine(state, anchor, linear, boundary, fixed)
    logits = net.readout(state, linear, boundary)
    maximum = planted = 0.
    active = 0
    for t in range(ids.size(1) - 1):
        probe = (logits[:, t] * torch.sin(torch.arange(net.cfg.vocab_size) + t)).sum()
        (grad,) = torch.autograd.grad(probe, anchor, retain_graph=True)
        (mutant,) = torch.autograd.grad(probe + anchor[:, t + 1, 0].sum(), anchor,
                                        retain_graph=t < ids.size(1) - 2)
        require(bool(torch.isfinite(grad).all()), "Non-finite gradient")
        maximum = max(maximum, grad[:, t + 1:].abs().max().item())
        planted = max(planted, mutant[:, t + 1:].abs().max().item())
        active += int(grad[:, t].abs().max().item() > 0)
    require(maximum == 0 and planted == 1, "Future-gradient negative/positive controls")
    require(active == (0 if fixed else ids.size(1) - 1), "Current-token gradient control")
    return {"max_future_grad": maximum, "planted_future_grad": planted, "active_vjps": active}


def mutation_probe(torch, net, ids, precision):
    cuts = {}
    reference = net(ids, 4, precision=precision)
    for cut in (1, 6, 15, 16, 17, 23):
        changed = ids.clone()
        changed[:, cut:] = (changed[:, cut:] + 73) % net.cfg.vocab_size
        altered = net(changed, 4, precision=precision)
        cuts[cut] = difference(torch, reference[:, :cut], altered[:, :cut])
        require(cuts[cut] == {"changed_logits": 0, "max_abs_diff": 0.0}, "Suffix leaked into prefix")
        require(not torch.equal(reference[:, cut:], altered[:, cut:]), "Inactive suffix mutant")
    duo = torch.cat((ids, ids))
    edited = duo.clone()
    edited[1, :] += 73
    a, b = (net(x, 4, precision=precision) for x in (duo, edited))
    companion = difference(torch, a[0], b[0])
    require(companion == {"changed_logits": 0, "max_abs_diff": 0.0}, "Batch companion leaked")
    require(not torch.equal(a[1], b[1]), "Inactive companion mutant")
    return {"cuts": cuts, "companion": companion}


def stabilizer_probe(torch, model, ids):
    cfg = model.SplitConfig(n_spins=16, n_layers=1, ewald_dk=8, ffn_spins=32)
    small = model.CrystalSpinorV2(cfg)
    logits, previous, current = small(ids, 6, return_states=True)
    residual = model.fp_loss(current, previous)
    require(model.fp_loss(current, current).item() == 0, "Nonzero loss at fixed state")
    require(residual.item() > 0 and bool(torch.isfinite(logits).all()), "Inactive residual fixture")
    (gradient,) = torch.autograd.grad(residual, small.blocks[0].fields[0].weight)
    require(bool(torch.isfinite(gradient).all() and gradient.abs().max() > 0),
            "Fixed-point loss does not reach the learned field")

    # An actual bounded update on a fixed field, with a tangent kick around
    # the stable pole and an antipodal control for the scope of contraction.
    field = torch.tensor([0., 0., 3.], dtype=torch.float64)
    u, beta, damping = model.bounded_llg_factors(field, field.new_tensor(.8), field.new_tensor(.7))
    matrix = model.pcs_matrices(u, beta)
    north = model.lift(field / 3)
    south = model.lift(-field / 3)
    require(torch.equal(model.hopf(model.capply(matrix, north)), field / 3), "Stable pole drift")
    require(torch.equal(model.hopf(model.capply(matrix, south)), -field / 3), "Opposite pole drift")
    kick = field.new_tensor(.01)
    state = model.lift(torch.stack((kick.sin(), kick * 0, kick.cos())))
    norms = [(model.hopf(state) - field / 3).norm().item()]
    for _ in range(4):
        state = model.capply(matrix, state)
        norms.append((model.hopf(state) - field / 3).norm().item())
    require(all(0 < after < before for before, after in zip(norms, norms[1:])), "Frozen-field kick grew")
    return {"fp_loss": residual.item(), "fixed_field_damping": damping.item(),
            "fixed_field_kick_recovery": 1 - norms[-1] / norms[0]}


def verify_cpu():
    for key in ("CUDA_VISIBLE_DEVICES", "HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES"):
        os.environ[key] = ""
    # Isolated mode omits the script directory from the import path.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import crystalspinor_v2 as model
    import torch

    torch.set_default_device("cpu")
    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.random.default_generator.manual_seed(101)
    net = model.CrystalSpinorV2().eval()
    require(sum(p.numel() for p in net.parameters()) == 813700, "Split reference parameter count")
    ids = torch.arange(24).reshape(1, 24)
    changed = ids.clone()
    changed[:, 6:] += 73
    codecs = {"fp32": None, "w8a8": model.CausalPrecision("w8a8"), "q115": model.CausalPrecision("q115")}
    gradients = {name: gradient_probe(torch, model, net, ids, codec)
                 for name, codec in codecs.items()}
    with torch.no_grad():
        results = {name: mutation_probe(torch, net, ids, codec) for name, codec in codecs.items()}
        for name, count in (("w8a8", 1536), ("q115", 892)):
            control = model.CausalPrecision(name, "global")
            a, b = (net(x, 4, precision=control)[:, :6] for x in (ids, changed))
            measured = difference(torch, a, b)
            require(measured["changed_logits"] == count and measured["max_abs_diff"] > 0,
                    "Global scale positive control")
            results[name]["global_at_cut_6"] = measured
        for name, codec in (("w8a8_margin", model.CausalPrecision("w8a8", legacy_margin=True)),
                            ("q115_dyadic", model.CausalPrecision("q115", power_of_two=True))):
            results[name] = mutation_probe(torch, net, ids, codec)
    return {"causality": results, "gradients": gradients, "stabilizer": stabilizer_probe(torch, model, ids)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exact-only", action="store_true", help="run the standard-library rational oracle")
    args = parser.parse_args()
    report = {"exact_q": exact_oracle()}
    if not args.exact_only:
        report["cpu"] = verify_cpu()
    print(json.dumps(report, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
