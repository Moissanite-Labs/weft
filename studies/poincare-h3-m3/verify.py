#!/usr/bin/env python3
"""Emit deterministic JSON for synthetic projections or two local BF16 shards."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    os.environ.update(OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from numpy.linalg import norm

import m3
from poincare_h3 import causal_run

D = 256
SEEDS = (101, 202, 303, 404, 505)
CUTS = (1, 6, 15, 16, 17, 23)
TAU = .15
DEPTHS = (1, 4, 8, 12, 14, 16)


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def crops(path, names, expected):
    """Read only the top left 256² BF16 entries, checking ordered crop hashes."""
    weights = []
    digest = hashlib.sha256()
    with path.open("rb") as f:
        size = int.from_bytes(f.read(8), "little")
        require(0 < size < 8 << 20, "invalid header length")
        header = json.loads(f.read(size))
        for name in names:
            desc = header[name]
            rows, cols = desc["shape"]
            start, stop = desc["data_offsets"]
            require(desc["dtype"] == "BF16" and min(rows, cols) >= D and
                    0 <= start < stop <= os.fstat(f.fileno()).st_size - size - 8 and
                    stop - start == 2 * rows * cols, "invalid crop source")
            raw = bytearray()
            for i in range(D):
                f.seek(8 + size + start + 2*i*cols)
                raw.extend(f.read(2*D))
            digest.update(hashlib.sha256(raw).digest())
            bits = np.frombuffer(raw, "<u2").reshape(D, D).astype("<u4")
            weights.append((bits << 16).view("<f4").astype(float))
    require(digest.hexdigest() == expected, "crop digest mismatch")
    return weights


def projections(shards):
    if not shards:
        rng = np.random.default_rng(123)
        return rng.normal(size=(4, D, D)), rng.normal(size=(16, D, D)) / math.sqrt(D)
    dory = [f"model.layers.{i}.mixer.{kind}_proj.weight"
            for i, kind in [(14, "out"), (15, "down"), (19, "o"), (20, "down")]]
    gemma = [f"model.language_model.layers.{i}.mlp.down_proj.weight" for i in range(4, 20)]
    return (crops(shards[0], dory, "6f358b838a84825596baa104ab7741e51b8d85bf973a11e6dfdd021e91287c5d"),
            crops(shards[1], gemma, "60bcb410a18140731000d14ab455a40fefc86211c7d3be49d023d9fbb8cdfbe4"))


def prefix_changes(states):
    changes = 0
    for other, cut in zip(states[1:], CUTS, strict=True):
        a, b = states[0], other
        changes += int(np.count_nonzero(a[:cut].view(np.uint64) != b[:cut].view(np.uint64)))
        require(np.max(abs(a[cut] - b[cut])) > 1e-8, "insensitive current token")
    return changes


def benchmark(weights):
    weights = [w[:255, :255] for w in weights]
    totals = {"w8a8": {}, "w4a8": {}}
    checks = changes = 0
    for seed in SEEDS:
        rng = np.random.default_rng(seed)
        tokens = rng.standard_t(4, size=(1 + len(CUTS), 24, 255)) / math.sqrt(2)
        for index, cut in enumerate(CUTS, start=1):
            tokens[index, :cut] = tokens[0, :cut]
        planted = tokens.copy()
        planted[:, :-1] += tokens[:, 1:]
        require(prefix_changes(planted) > 0, "missed planted future read")
        for arm in ("rms", "rms_llg", "ball"):
            for bits in (0, 8, 4):
                for states in causal_run(tokens, weights, arm, bits):
                    changes += prefix_changes(states)
                    checks += len(CUTS)
                x = states[0]
                if not bits:
                    clean = x
                    continue
                crest = np.mean(np.max(abs(x), axis=-1) / np.sqrt((x*x).mean(axis=-1)))
                drift = norm(x - clean) / norm(clean)
                totals[f"w{bits}a8"].setdefault(arm, []).append((crest, drift))
    require(checks == 2160 and changes == 0, "causal prefix failure")
    for group in totals.values():
        for arm, rows in group.items():
            crest, drift = np.mean(rows, axis=0)
            require(crest > 1 and 0 < drift < 1, "invalid quantisation metrics")
            group[arm] = dict(crest=float(crest), relative_l2=float(drift))
        for control in ("rms", "rms_llg"):
            group["ball"]["change_pct_vs_" + control] = {
                metric: 100*(group["ball"][metric]/value - 1)
                for metric, value in group[control].items()}
        ball = group["ball"]
        require(group["rms_llg"]["crest"] < ball["crest"] < group["rms"]["crest"],
                "unexpected crest ordering")
        require(ball["relative_l2"] < min(group[c]["relative_l2"] for c in ("rms", "rms_llg")),
                "unexpected drift ordering")
    return dict(a3_checks=checks, a3_bit_changes=changes, k8=totals)


def unit(x):
    return x / norm(x, axis=0, keepdims=True)


def haar(rng, n, rank):
    q, r = np.linalg.qr(rng.normal(size=(n, rank)))
    return q * np.sign(np.diag(r))


def lora(rng, q, k, target, rank, tau):
    """Projected gradient on both low-rank factors. Clamp their product after each step."""
    left = haar(rng, D, rank)
    right = np.linalg.qr(m3.perpendicular(q, rng.normal(size=(D, rank))))[0]
    left *= math.sqrt(tau / math.sqrt(rank))
    right *= math.sqrt(tau / math.sqrt(rank))
    kp = m3.perpendicular(q, k)
    for _ in range(32):
        residual = target - left @ (right.T @ k)
        dl = np.outer(residual, right.T @ k)
        dr = np.outer(kp, left.T @ residual)
        left += .5 * dl
        right += .5 * dr
        frob = math.sqrt(float(np.sum((left.T @ left) * (right.T @ right))))
        factor = math.sqrt(min(1., tau / frob))
        left *= factor
        right *= factor
    update = m3.capped(left @ right.T, tau)
    require(norm(update @ q) < 1e-11, "LoRA constraints")
    singular = np.linalg.svd(np.linalg.qr(left, mode="r") @ np.linalg.qr(right, mode="r").T,
                             compute_uv=False)
    require(np.sum(singular > 1e-12) == rank, "rank collapse")
    return update


def controls(layers, target, rng):
    methods = {"random16": [], "naive_capped": [], "lora16": []}
    for layer in layers:
        q, k = layer.anchors, layer.inputs[:, 0]
        sub = np.linalg.qr(m3.perpendicular(q, rng.normal(size=(D, 16))))[0]
        rand = sub @ (sub.T @ layer.free_key)
        methods["lora16"].append(lora(rng, q, k, target, 16, TAU))
        for name, key in (("random16", rand), ("naive_capped", k)):
            methods[name].append(m3.capped(TAU * np.outer(target, unit(key)), TAU))
    results = {}
    for name, edits in methods.items():
        cap = .01 if name == "naive_capped" else None
        _, stats = m3.fit(layers, edits, target, cap)
        require(stats["anchor"] <= (cap or 0) + 1e-12, "control drift")
        results[name] = stats["recall"]
    require(results["naive_capped"] < results["random16"] < results["lora16"] < 1,
            "unexpected depth control ordering")
    return results


def cell(weights, rotations, seed, count):
    rng = np.random.default_rng([seed, count])
    anchors = haar(rng, D, count)
    a = math.sqrt(.75) * anchors @ unit(rng.normal(size=count))
    u = unit(m3.perpendicular(anchors, rng.normal(size=D)))
    key = a + .5*u
    target = unit(rng.normal(size=D))
    inputs = np.column_stack((key, anchors))
    extra = np.random.default_rng([seed, count, 5]).normal(size=(D, 3))
    extra = np.linalg.qr(m3.perpendicular(np.column_stack((anchors, u)), extra))[0]
    frame = np.column_stack((key, extra, -.5*unit(a) + math.sqrt(.75)*u))
    fixed, shared, local = [], [], []
    projector_gap = 0.
    cycle_block = m3.wy_cycle()
    for i, (w, r) in enumerate(zip(weights, rotations, strict=True)):
        fixed.append(m3.Layer.prepare(w, inputs[:, 0], inputs[:, 1:]))
        if i < 8:
            block = np.linalg.matrix_power(cycle_block, i+1)
            require(norm(frame.T @ frame - np.eye(5)) < 1e-12, "invalid WY frame")
            moved = m3.rotate(frame, block, inputs)
            shared.append(m3.Layer.prepare(w, moved[:, 0], moved[:, 1:]))
            local.append(m3.Layer.prepare(w, moved[:, 0], inputs[:, 1:]))
            # Check P' Qk = Q Pk, independently projecting the moved key.
            expected = m3.rotate(frame, block, fixed[-1].free_key)
            projector_gap = max(projector_gap, float(norm(shared[-1].free_key - expected)))
        inputs = r @ inputs
        frame = r @ frame

    depths = {n: m3.inject(fixed[:n], target, TAU)[1] for n in DEPTHS}
    rigid = m3.inject(shared, target, TAU)[1]
    cycle = m3.inject(local, target, TAU)[1]
    lengths = [norm(layer.free_key) for layer in local]
    capacity = float(TAU * sum(lengths))
    expected = [1, 1, 1, math.sqrt(.75), .5, 1, 1, 1]
    require(np.allclose(lengths, expected, rtol=0, atol=1e-13), "wrong WY orbit")
    require(projector_gap < 1e-13 and abs(rigid["recall"] - .6) < 1e-13, "shared rotation")
    require(capacity > 1 and abs(cycle["recall"] - 1) < 1e-13, "local rotation")
    gap = max(abs(row["recall"] - min(1, n*TAU*.5)) for n, row in depths.items())
    stats = [*depths.values(), rigid, cycle]
    drift = max(max(row["anchor"], row["layer_anchor"]) for row in stats)
    require(gap < 1e-14 and drift <= 1e-14, "depth law or anchor violation")
    return dict(depths=depths, gap=gap, drift=drift, projector_gap=projector_gap,
                shared=rigid, local=cycle, capacity=capacity,
                controls=controls(fixed[:14], target, rng))


def memory(weights):
    rotations = []
    for w in weights:
        u, _, vh = np.linalg.svd(w, full_matrices=False)
        rotations.append(u @ vh)
    rows = [cell(weights, rotations, seed, count) for seed in SEEDS for count in (16, 64, 128)]
    return dict(
        cells=len(rows), threshold=math.ceil(1/(TAU*.5)),
        max_depth_gap=max(r["gap"] for r in rows),
        recall={n: float(np.mean([r["depths"][n]["recall"] for r in rows])) for n in DEPTHS},
        max_anchor_14=max(r["depths"][14]["anchor"] for r in rows),
        controls_14={k: float(np.mean([r["controls"][k] for r in rows])) for k in rows[0]["controls"]},
        max_projector_gap=max(r["projector_gap"] for r in rows),
        shared_recall_8=float(np.mean([r["shared"]["recall"] for r in rows])),
        local_full_8=sum(r["local"]["recall"] > 1-1e-13 for r in rows),
        local_capacity_8=min(r["capacity"] for r in rows),
        max_local_anchor_8=max(r["local"]["anchor"] for r in rows),
        max_anchor=max(r["drift"] for r in rows))


def check_frozen_tables(result, readme):
    """Compare the shard replay to the precision of each reported table cell."""
    k8 = result["poincare_h3"]["k8"]
    rows = {
        name: tuple(k8[precision][arm][metric]
                    for precision in ("w8a8", "w4a8")
                    for metric in ("crest", "relative_l2"))
        for name, arm in (("RMSNorm", "rms"), ("RMSNorm + BoundedLLG", "rms_llg"),
                          ("`poincare_h3`", "ball"))
    }
    for name, control in (("RMSNorm", "rms"), ("RMSNorm + BoundedLLG", "rms_llg")):
        change = "change_pct_vs_" + control
        for precision in ("w8a8", "w4a8"):
            rows[f"{precision.upper()} drift reduction against {name}"] = (
                -k8[precision]["ball"][change]["relative_l2"],)
    rows["W8A8 crest reduction against RMSNorm"] = (-k8["w8a8"]["ball"]["change_pct_vs_rms"]["crest"],)

    measured = result["m3"]
    rows["Mean recall"] = tuple(100 * measured["recall"][depth] for depth in DEPTHS)
    for name, method in (("Naive capped LoRA", "naive_capped"),
                         ("Random 16-dimensional subspace", "random16"),
                         ("Optimised rank-16 LoRA", "lora16")):
        rows[name] = (100 * measured["controls_14"][method],)

    table_rows = {}
    for line in readme.splitlines():
        if line.startswith("| ") and line.endswith(" |"):
            name, *values = (cell.strip() for cell in line[1:-1].split("|"))
            if name in rows:
                require(name not in table_rows, f"duplicate README row: {name}")
                table_rows[name] = values

    for name, measured_values in rows.items():
        reported = table_rows.get(name, ())
        require(len(reported) == len(measured_values), f"missing README values: {name}")
        for column, (actual, expected) in enumerate(zip(measured_values, reported, strict=True), 1):
            digits = len(expected.removesuffix("%").partition(".")[2])
            rounded = f"{actual:.{digits}f}"
            if expected.endswith("%"):
                rounded += "%"
            require(rounded == expected, f"README {name}, column {column}: {rounded} != {expected}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", nargs=2, type=Path, metavar=("DORY", "GEMMA"))
    args = parser.parse_args()
    spin, edits = projections(args.shards)
    result = dict(projections="frozen" if args.shards else "synthetic",
                  poincare_h3=benchmark(spin), m3=memory(edits))
    if args.shards:
        readme = Path(__file__).resolve().with_name("README.md").read_text(encoding="utf-8")
        check_frozen_tables(result, readme)
    print(json.dumps(result, sort_keys=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
