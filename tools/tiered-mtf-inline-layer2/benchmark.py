"""Matched fits using the controls and schedule from weft PR 524."""

import math
import sys
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn
from torch.utils.flop_counter import FlopCounterMode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data import CORPORA, V, data
from decisions import summarize
from guarded_runtime import check, execute, sha
from tiered import ARMS, BOS, SEEDS, bits_per_byte

T, D, HEADS, STEPS = 96, 64, 4, 320


def flops(batch, upper):
    lengths = [T, upper, upper, T]
    # Bias-free QKV+output and 2x FF, full QK and AV, final logits. Both adjoints.
    return 6 * batch * (sum(8 * D * D * n + 2 * n * n * D for n in lengths) + T * D * V)


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm = nn.LayerNorm(D)
        self.qkv = nn.Linear(D, 3 * D, bias=False)
        self.proj = nn.Linear(D, D, bias=False)
        self.ff = nn.Sequential(
            nn.LayerNorm(D),
            nn.Linear(D, 2 * D, bias=False),
            nn.GELU(),
            nn.Linear(2 * D, D, bias=False),
        )

    def forward(self, x, mask):
        b, t, d = x.shape
        q, k, v = (
            self.qkv(self.norm(x))
            .view(b, t, 3, HEADS, d // HEADS)
            .permute(2, 0, 3, 1, 4)
        )
        score = (q @ k.transpose(-2, -1)) * (d // HEADS) ** -0.5
        weights = score.masked_fill(mask[:t, :t], -torch.inf).softmax(-1)
        x = x + self.proj((weights @ v).transpose(1, 2).reshape(b, t, d))
        return x + self.ff(x)


class Model(nn.Module):
    def __init__(self, arm, surprise):
        super().__init__()
        self.arm, self.surprise = arm, surprise
        size = D // 2 if arm == ARMS[2] else D
        self.emb = nn.Embedding(V, size)
        self.pos = nn.Parameter(torch.randn(T, D) * 0.2)
        self.blocks = nn.ModuleList(Block() for _ in range(4))
        self.head = nn.Sequential(nn.LayerNorm(D), nn.Linear(size, V, bias=False))
        if arm == ARMS[2]:
            self.local_emb = nn.Embedding(V, D // 2)
            self.local_out = nn.Linear(D // 2, V, bias=False)
        self.register_buffer("mask", torch.ones(T, T, dtype=torch.bool).triu(1))
        self.register_buffer("read", torch.arange(T) // 3 * 2 + torch.arange(T) % 3)

    def forward(self, x):
        emb = self.emb(x)
        if self.arm == ARMS[2]:
            emb = torch.cat([emb, emb], -1)
        h = self.blocks[0](emb + self.pos, self.mask)
        compressed = self.arm == ARMS[1]
        if compressed:
            a, b, c = h.view(len(x), -1, 3, D).unbind(2)
            ai, bi = x[:, ::3], x[:, 1::3]
            # Cut after the more surprising of the triple's first two tokens.
            prev = F.pad(x[:, 2::3][:, :-1], (1, 0), value=BOS)
            sa = self.surprise[prev, ai]
            sa = torch.where(ai == BOS, torch.zeros_like(sa), sa)
            sb = self.surprise[ai, bi]
            left = sb > sa
            first = torch.where(left[..., None], (a + b) * 0.5, a)
            second = torch.where(left[..., None], c, (b + c) * 0.5)
            pooled = torch.stack([first, second], 2).flatten(1, 2)
            z = F.layer_norm(pooled, (D,))
            # Fixed scalar product VQ, nearest cells, identity straight-through Jacobian.
            with torch.no_grad():
                q = torch.where(z >= 0, 0.8, -0.8)
            u = q + (z - z.detach())
        else:
            u = h
        for block in self.blocks[1:3]:
            u = block(u, self.mask)
        if compressed:
            u = h + F.pad(u, (0, 0, 1, 0)).index_select(1, self.read)
        h = self.head[0](self.blocks[3](u, self.mask))
        if self.arm == ARMS[2]:
            a, b = h.chunk(2, -1)
            h = (a + b) * 0.5
        return self.head[1](h)

    def local(self, x):
        prev = self.local_emb(x)
        return self.local_out(prev + 0.5 * F.pad(prev[:, :-1], (0, 0, 1, 0)))


def context(y, start):
    return F.pad(y[:, :-1], (1, 0), value=start)


def tensor(a):
    return torch.tensor(a, device="cuda", dtype=torch.long)


def batches(a, sizes, seed):
    blocks = tensor(a[: len(a) // T * T]).view(-1, T, *a.shape[1:])
    gen = torch.Generator(device="cuda").manual_seed(seed)
    ids = torch.randint(len(blocks), (sum(sizes),), generator=gen, device="cuda")
    return blocks[ids].split(sizes)


def loss(model, y):
    scores = model(context(y, BOS))
    return F.cross_entropy(scores.flatten(0, 1), y.flatten())


def verify(model, y, f, upper):
    with FlopCounterMode(display=False) as counter:
        objective = loss(model, y)
        if f is not None:
            objective = objective + loss(model.local, f)
        objective.backward()
    observed = counter.get_total_flops()
    check(
        observed == flops(len(y), upper), f"budget {observed} vs {flops(len(y), upper)}"
    )
    model.zero_grad(set_to_none=True)
    with torch.no_grad():
        for target, fn in [(y, model), (f, model.local)]:
            if target is None:
                continue
            base = context(target[:1], BOS).expand(T, -1).contiguous()
            pos = torch.arange(T, device="cuda")
            suffix = pos[None, :] > pos[:, None]
            alt = torch.where(suffix, (base + 37) % BOS, base)
            err = (
                (fn(base) - fn(alt))
                .abs()
                .masked_fill(suffix[..., None], 0)
                .max()
                .item()
            )
            check(err == 0, "future leakage")
    return {"batch": len(y), "flops": observed, "prefix_error": 0}


@torch.no_grad()
def evaluate(model, test):
    seq = F.pad(tensor(test), (0, -len(test) % T), value=-100).view(-1, T)
    nats, scored, err = 0.0, 0, 0.0
    for y in seq.split(96):
        scores = model(context(y.clamp_min(0), BOS)).double()
        err = max(err, (scores.softmax(-1).sum(-1) - 1).abs().max().item())
        nats += F.cross_entropy(
            scores.flatten(0, 1), y.flatten(), reduction="sum"
        ).item()
        scored += int((y != -100).sum())
    check(scored == len(test) and err < 1e-9 and math.isfinite(nats), "score audit")
    return nats, scored, err


def train(meta, bundles, surprise, arm, seed, checks):
    (a, b), labels = bundles[arm]
    spatial = labels is not None
    route = arm == ARMS[1]
    upper = 64 if route else T
    if D == 64:
        sizes = [72 if route else 59] * STEPS
    else:
        sizes = [36] * STEPS if route else [30, 30, 30, 30, 29] * (STEPS // 5)
    torch.manual_seed(seed)
    model = Model(arm, torch.tensor(surprise, device="cuda")).cuda()
    n = sum(p.numel() for p in model.parameters())
    check(n == {64: 171136, 208: 1514656}[D], "parameter count")
    ys = batches(a, sizes, seed + 500)
    fs = batches(labels[0], sizes, seed + 1000) if spatial else [None] * STEPS
    if arm not in checks:
        checks[arm] = [
            verify(model, ys[i], fs[i], upper)
            for i in map(sizes.index, sorted(set(sizes)))
        ]
    opt = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.01, fused=True)
    torch.cuda.synchronize()
    start = time.perf_counter()
    curve = []
    for i, y in enumerate(ys):
        factor = min(1, (i + 1) / 16) * (0.55 + 0.45 * math.cos(math.pi * i / STEPS))
        opt.param_groups[0]["lr"] = 0.003 * factor
        opt.zero_grad(set_to_none=True)
        objective = loss(model, y)
        if spatial:
            objective = objective + loss(model.local, fs[i])
        objective.backward()
        opt.step()
        curve.append(objective.detach())
    torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    main, mc, err = evaluate(model, b)
    local, fc, fe = evaluate(model.local, labels[1]) if spatial else (0.0, 0, 0.0)
    size = meta["bytes"][1]
    escapes = meta["splits"][1]["escapes"]
    bpb = bits_per_byte(main, local, size, escapes)
    print(D, seed, arm, round(bpb, 7), round(elapsed, 2), flush=True)
    return {
        "seed": seed,
        "arm": arm,
        "params": n,
        "steps": STEPS,
        "flops": flops(sum(sizes), upper),
        "train_tokens": T * sum(sizes) * (1 + int(spatial)),
        "train_seconds": elapsed,
        "objective_by_40_steps": torch.stack(curve).reshape(8, -1).mean(1).tolist(),
        "header_bits": 64 + 8 * escapes,
        "main_nats": main,
        "fiber_nats": local,
        "scored_bytes": size,
        "main_scored": mc,
        "fiber_scored": fc,
        "normalization_error": max(err, fe),
        "bpb": bpb,
    }


def experiment(row, save):
    global D
    torch.backends.cuda.matmul.allow_tf32 = True
    row.update(
        seeds=SEEDS,
        corpora={},
        checks={},
        numpy=np.__version__,
        python=sys.version.split()[0],
        weights=0,
        sources={
            p: sha(Path(__file__).with_name(p))
            for p in ("tiered.py", "data.py", "decisions.py")
        },
    )
    prepared = {name: data(name) for name in CORPORA}
    row["corpora"] = {name: d[0] for name, d in prepared.items()}
    print("All byte round trips passed before training", flush=True)
    save()
    for D in (64, 208):
        for name, (meta, bundles, surprise) in prepared.items():
            print(D, name, flush=True)
            checks = row["checks"][f"{D}_{name}"] = {}
            for seed in SEEDS:
                for arm in ARMS:
                    result = train(meta, bundles, surprise, arm, seed, checks)
                    row["runs"].append(dict(corpus=name, width=D, **result))
                    save()
    row.update(summarize(row))
    save()


if __name__ == "__main__":
    execute("device", experiment)
