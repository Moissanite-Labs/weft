"""Fit paired predictors under the host guard and score every test token."""

import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import ARMS, bpb
from check_codecs import isolation
from decisions import STEPS, budget, design, shape, summarize
from guarded_runtime import check, execute, sha
from prepare import CACHE, digest


class Block(nn.Module):
    def __init__(self, d, f):
        super().__init__()
        self.norm = nn.LayerNorm(d)
        self.qkv = nn.Linear(d, 3 * d, bias=False)
        self.proj = nn.Linear(d, d, bias=False)
        self.ff = nn.Sequential(
            nn.LayerNorm(d),
            nn.Linear(d, f, bias=False),
            nn.GELU(),
            nn.Linear(f, d, bias=False),
        )

    def forward(self, x):
        b, t, d = x.shape
        q, k, v = self.qkv(self.norm(x)).view(b, t, 3, 4, d // 4).permute(2, 0, 3, 1, 4)
        a = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        x = x + self.proj(a.transpose(1, 2).reshape(b, t, d))
        return x + self.ff(x)


class Model(nn.Module):
    def __init__(self, t, d, f, v):
        super().__init__()
        self.emb = nn.Embedding(v + 1, d)
        nn.init.normal_(self.emb.weight, std=0.08)
        self.pos = nn.Parameter(torch.randn(t, d) * 0.02)
        self.layers = nn.Sequential(*(Block(d, f) for _ in range(4)), nn.LayerNorm(d))

    def forward(self, y, valid=None):
        x = F.pad(y[:, :-1].clamp_min(0), (1, 0), value=self.emb.num_embeddings - 1)
        h = self.layers(self.emb(x) + self.pos[: x.size(1)])
        if valid is not None:
            h = h[valid]
        return F.linear(h, self.emb.weight[:-1])


def dataset(meta, case, i, split):
    info = meta["splits"][split]
    expected = info["arms"][ARMS[i]]
    with np.load(CACHE / f"{case}_{split}_{i}.npz", allow_pickle=False) as file:
        seq, sizes = file["seq"], file["sizes"]
    t, _, _, _, v = shape(case, i)
    w = meta["width"]
    counts = [(n + w - 1) // w for n in info["doc_bytes"]]
    check(
        digest(seq.tobytes()) == expected["sha256"]
        and seq.max() < v
        and len(seq) == expected["tokens"],
        "tokens",
    )
    check(
        len(sizes) == sum(counts) == info["blocks"]
        and sizes.min() > 0
        and sizes.max() <= t
        and sizes.sum() == len(seq)
        and digest(sizes.tobytes()) == expected["lengths_sha256"],
        "sizes",
    )
    x = np.full((len(sizes), t), -100, dtype=np.int32)
    x[np.arange(t) < sizes[:, None]] = seq
    if split == "train":
        return torch.as_tensor(x, device="cuda")
    # Group by length to avoid evaluating padding. Restore source order before summing.
    order = np.argsort(sizes, kind="stable")
    batches = []
    for ids in np.array_split(order, math.ceil(len(order) / 128)):
        a = torch.as_tensor(x[ids, : sizes[ids].max()], device="cuda", dtype=torch.long)
        batches.append((a, a != -100))
    return batches, np.argsort(order), counts


@torch.no_grad()
def evaluate(model, test):
    batches, inverse, counts = test
    results = []
    scored = 0
    for y, valid in batches:
        logits = model(y, valid).double()
        nll = F.cross_entropy(logits, y[valid], reduction="none")
        scored += nll.numel()
        results.append(nll.new_zeros(y.shape).masked_scatter_(valid, nll).sum(1))
        del logits
    block_nats = torch.cat(results).cpu().numpy()[inverse]
    return [
        math.fsum(part) for part in np.split(block_nats, np.cumsum(counts)[:-1])
    ], scored


@torch.no_grad()
def causal(model, y, v):
    t = y.size(1)
    cutoff = torch.tensor([0, t // 4, t // 2, t - 2], device="cuda")
    x = y[:4].clamp_min(0)
    prefix = torch.arange(t, device="cuda")[None, :] < cutoff[:, None]
    alt = torch.where(prefix, x, (x + 37) % v)
    err = (model(x) - model(alt)).abs()
    visible = torch.arange(t, device="cuda")[None, :] <= cutoff[:, None]
    check(err[visible].max().item() == 0, "future dependence")


def train(case, seed, i, meta, data, checks):
    train_data, test = data
    t, b, d, f, v = shape(case, i)
    torch.manual_seed(seed)
    model = Model(t, d, f, v).cuda()
    plan = budget(case, i)
    check(
        sum(p.numel() for p in model.parameters()) == plan["params"], "parameter count"
    )
    gen = torch.Generator(device="cuda").manual_seed(seed + 500)
    ids = torch.randint(len(train_data), (STEPS, b), device="cuda", generator=gen)
    batches = train_data[ids].long()
    sample = digest(ids.cpu().numpy().tobytes())
    key = f"{t}_{v}"
    if key not in checks:
        causal(model, batches[0], v)
        checks[key] = dict(prefix_error=0, shape=[t, b, d, f, v])
    opt = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.01, fused=True)
    torch.cuda.synchronize()
    start = time.perf_counter()
    for step, y in enumerate(batches):
        factor = min(1, (step + 1) / 16) * (
            0.55 + 0.45 * math.cos(math.pi * step / STEPS)
        )
        opt.param_groups[0]["lr"] = 0.003 * factor
        opt.zero_grad(set_to_none=True)
        with torch.autocast("cuda", dtype=torch.bfloat16):
            loss = F.cross_entropy(model(y).flatten(0, 1), y.flatten())
        loss.backward()
        opt.step()
    torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    doc_nats, scored = evaluate(model, test)
    info = meta["splits"]["test"]
    check(scored == info["arms"][ARMS[i]]["tokens"], "coverage")
    score = bpb(math.fsum(doc_nats), info["bytes"], len(doc_nats))
    print(
        case,
        seed,
        ARMS[i],
        round(score, 6),
        round(elapsed, 2),
        round(time.perf_counter() - start, 2),
        flush=True,
    )
    return dict(
        case=case,
        seed=seed,
        arm=ARMS[i],
        **plan,
        train_tokens=int((batches != -100).sum().item()),
        sample_sha256=sample,
        train_seconds=elapsed,
        header_bits=64 * (1 + len(doc_nats)),
        scored_bytes=info["bytes"],
        scored_tokens=scored,
        doc_nats=doc_nats,
        bpb=score,
    )


def experiment(row, save):
    check(os.getenv("HF_HUB_OFFLINE") == "1", "offline only")
    torch.backends.cuda.matmul.allow_tf32 = True
    row.update(
        corpora=json.loads((CACHE / "manifest.json").read_text()),
        checks={},
        numpy=np.__version__,
        python=sys.version.split()[0],
        weights=0,
        isolation=isolation(),
        sources={
            p: sha(ROOT / p)
            for p in ("codec.py", "prepare.py", "decisions.py", "check_codecs.py")
        },
    )
    cache = {}
    for case, seed, i in design():
        if case not in cache:
            cache = {case: {}}
        meta = row["corpora"][case]
        if i not in cache[case]:
            cache[case][i] = [dataset(meta, case, i, s) for s in ("train", "test")]
        row["runs"].append(train(case, seed, i, meta, cache[case][i], row["checks"]))
        save()
    row.update(summarize(row))
    save()


if __name__ == "__main__":
    execute("device", experiment)
