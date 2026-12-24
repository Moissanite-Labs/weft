"""Guarded causal fits and lossless per-document evaluation."""

import json
import math
import os
import sys
import time
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F
from torch import nn
from torch.utils.flop_counter import FlopCounterMode

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from codec import ARMS, BASE, bpb
from decisions import T, STEPS, blocks, cost, design, shape, summarize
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

    def forward(self, x, mask):
        b, t, d = x.shape
        q, k, v = self.qkv(self.norm(x)).view(b, t, 3, 4, d // 4).permute(2, 0, 3, 1, 4)
        scores = (q @ k.transpose(-2, -1)) * (d // 4) ** -0.5
        weights = scores.masked_fill(mask[:t, :t], -torch.inf).softmax(-1)
        x = x + self.proj((weights @ v).transpose(1, 2).reshape(b, t, d))
        return x + self.ff(x)


class Model(nn.Module):
    def __init__(self, d, f, v, surprise):
        super().__init__()
        self.surprise = surprise
        self.v = v
        self.emb = nn.Embedding(v + 1, d)
        nn.init.normal_(self.emb.weight, std=0.08)
        self.pos = nn.Parameter(torch.randn(T, d) * 0.02)
        self.blocks = nn.ModuleList(Block(d, f) for _ in range(4))
        self.norm = nn.LayerNorm(d)
        self.register_buffer("mask", torch.ones(T, T, dtype=torch.bool).triu(1))
        self.register_buffer("read", torch.arange(T) // 3 * 2 + torch.arange(T) % 3)

    def forward(self, x):
        h = self.blocks[0](self.emb(x) + self.pos, self.mask)
        if self.surprise is None:
            u = h
        else:
            # The first pooled state depends on a,b and the second on a,b,c.
            # Delay readout until the respective last input is visible.
            a, b, c = h.unflatten(1, (-1, 3)).unbind(2)
            ai, bi = x[:, ::3], x[:, 1::3]
            prev = F.pad(x[:, 2::3][:, :-1], (1, 0), value=self.v)
            left = self.surprise[ai, bi] > self.surprise[prev, ai]
            pooled = torch.stack(
                [
                    torch.where(left[..., None], (a + b) * 0.5, a),
                    torch.where(left[..., None], c, (b + c) * 0.5),
                ],
                2,
            ).flatten(1, 2)
            z = F.layer_norm(pooled, (h.size(-1),))
            u = torch.where(z >= 0, 0.8, -0.8) + (z - z.detach())
        for block in self.blocks[1:3]:
            u = block(u, self.mask)
        if self.surprise is not None:
            u = h + F.pad(u, (0, 0, 1, 0)).index_select(1, self.read)
        return F.linear(self.norm(self.blocks[3](u, self.mask)), self.emb.weight[:-1])


def inputs(y, v):
    return F.pad(y[:, :-1].clamp_min(0), (1, 0), value=v)


def loss(model, y):
    scores = model(inputs(y, model.v))
    return F.cross_entropy(scores.flatten(0, 1), y.flatten())


def verify(model, y, expected):
    with FlopCounterMode(display=False) as counter:
        loss(model, y).backward()
    observed = counter.get_total_flops()
    check(observed == expected, f"dense operations {observed} vs {expected}")
    model.zero_grad(set_to_none=True)
    with torch.no_grad():
        base = inputs(y[:1], model.v).expand(T, -1).contiguous()
        pos = torch.arange(T, device="cuda")
        suffix = pos[None, :] > pos[:, None]
        alt = torch.where(suffix, (base + 37) % model.v, base)
        err = (
            (model(base) - model(alt))
            .abs()
            .masked_fill(suffix[..., None], 0)
            .max()
            .item()
        )
        check(err == 0, "future leakage")
    return {"batch": len(y), "flops": observed, "prefix_error": err}


def dataset(meta, name, i, split):
    info = meta["splits"][split]
    expected = info["arms"][ARMS[i]]
    with np.load(
        CACHE / f"{name}_{split}_{0 if i == 2 else i}.npz", allow_pickle=False
    ) as file:
        x, sizes = file["seq"], file["sizes"]
    check(
        digest(x.tobytes()) == expected["sha256"] and len(x) == expected["tokens"],
        "tokens",
    )
    check(
        len(sizes) == info["documents"]
        and sizes.sum() == len(x)
        and digest(json.dumps(sizes.tolist()).encode()) == expected["lengths_sha256"],
        "lengths",
    )
    docs = np.split(x.astype(np.int32), sizes.cumsum()[:-1])
    surprise = None
    if split == "train":
        if i == 2:
            freq = np.ones((BASE, BASE))
            for doc in docs:
                np.add.at(freq, (doc[:-1], doc[1:]), 1)
            s = np.zeros((BASE + 1, BASE + 1))
            s[:BASE, :BASE] = -np.log2(freq / freq.sum(1, keepdims=True))
            s[BASE, :BASE] = -np.log2(freq.sum(0) / freq.sum())
            surprise = torch.tensor(s, device="cuda")
        arrays = [d[: len(d) // T * T].reshape(-1, T) for d in docs]
    else:
        arrays = [
            np.pad(d, (0, -len(d) % T), constant_values=-100).reshape(-1, T)
            for d in docs
        ]
    seq = torch.tensor(np.concatenate(arrays), device="cuda", dtype=torch.long)
    return seq, list(map(len, arrays)), surprise


@torch.no_grad()
def evaluate(model, test):
    seq, sizes, _ = test
    losses = []
    # Float64 log normalizers and sums. Mask only tail padding per document.
    for y in seq.split(64):
        logits = model(inputs(y, model.v)).double()
        nll = F.cross_entropy(logits.flatten(0, 1), y.flatten(), reduction="none")
        losses.append(nll.view_as(y).sum(1))
    per_doc = [
        float(part.sum())
        for part in np.split(torch.cat(losses).cpu().numpy(), np.cumsum(sizes)[:-1])
    ]
    return per_doc, int((seq != -100).sum().item())


def train(scale, name, seed, i, meta, data, checks):
    (a, _, surprise), test = data
    d, f, v = shape(scale, i)
    torch.manual_seed(seed)
    model = Model(d, f, v, surprise).cuda()
    params = sum(p.numel() for p in model.parameters())
    count = blocks(scale, i)
    sizes = [(j + 1) * count // STEPS - j * count // STEPS for j in range(STEPS)]
    gen = torch.Generator(device="cuda").manual_seed(seed + 500)
    ids = torch.randint(len(a), (count,), generator=gen, device="cuda")
    ys = a[ids].split(sizes)
    key = f"{scale}_{i}"
    if key not in checks:
        checks[key] = [
            verify(model, ys[sizes.index(b)], cost(scale, i) * b)
            for b in sorted(set(sizes))
        ]
    opt = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.01, fused=True)
    curve = []
    torch.cuda.synchronize()
    start = time.perf_counter()
    for step, y in enumerate(ys):
        factor = min(1, (step + 1) / 16) * (
            0.55 + 0.45 * math.cos(math.pi * step / STEPS)
        )
        opt.param_groups[0]["lr"] = 0.003 * factor
        opt.zero_grad(set_to_none=True)
        objective = loss(model, y)
        objective.backward()
        opt.step()
        curve.append(objective.detach())
    torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    doc_nats, scored = evaluate(model, test)
    info = meta["splits"]["test"]
    check(scored == info["arms"][ARMS[i]]["tokens"], "score coverage")
    score = bpb(math.fsum(doc_nats), info["bytes"], len(doc_nats))
    print(
        scale,
        name,
        seed,
        ARMS[i],
        round(score, 6),
        round(elapsed, 2),
        round(time.perf_counter() - start, 2),
        flush=True,
    )
    return dict(
        corpus=name,
        seed=seed,
        arm=ARMS[i],
        scale=scale,
        params=params,
        steps=STEPS,
        flops=cost(scale, i) * count,
        train_tokens=T * count,
        train_seconds=elapsed,
        objective_by_40_steps=torch.stack(curve).reshape(8, -1).mean(1).tolist(),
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
        sources={p: sha(ROOT / p) for p in ("codec.py", "prepare.py", "decisions.py")},
    )
    # Optional recovery after an article-boundary correction. Only reuse the
    # unaffected corpus, and only after matching its complete rebuilt manifest.
    reuse = {}
    if source := os.getenv("REUSE_CPYTHON"):
        root = Path(source)
        prior = json.loads((root / "STAGE1_VERDICT.json").read_text())
        check(
            prior["status"] == "complete"
            and prior["exit_allocated_bytes"] == 0
            and prior["guard_active"]
            and prior["weights"] == 0,
            "prior status",
        )
        check(
            prior["corpora"]["cpython"] == row["corpora"]["cpython"], "CPython changed"
        )
        for k in ("torch", "cuda", "device", "prereg_sha256"):
            check(row[k] == prior[k], "prior environment")
        for k in ("codec.py", "decisions.py"):
            check(prior["sources"][k] == row["sources"][k], "prior design")
        check(
            sha(root / "device_nvml.csv") == prior["telemetry"]["sha256"], "prior meter"
        )
        import shutil

        shutil.copyfile(root / "device_nvml.csv", ROOT / "initial_nvml.csv")
        used = int((root / "post_mib.txt").read_text())
        check(0 <= used < 50, "prior exit")
        row["initial"] = {
            k: prior[k]
            for k in (
                "started_utc",
                "runtime_sha256",
                "script_sha256",
                "sources",
                "telemetry",
                "peak_allocated_mib",
                "peak_reserved_mib",
                "exit_allocated_bytes",
                "checks",
            )
        }
        row["initial"].update(post_smi_mib=used, retained="cpython", discarded="wiki")
        row["initial"]["telemetry"]["trace"] = "initial_nvml.csv"
        reuse = {
            (r["scale"], r["seed"], ARMS.index(r["arm"])): r
            for r in prior["runs"]
            if r["corpus"] == "cpython"
        }
        check(len(reuse) == 48, "CPython fit count")
    save()
    cache = {}
    for scale, name, seed, i in design():
        if reuse and name == "cpython":
            row["runs"].append(reuse[scale, seed, i])
            continue
        meta = row["corpora"][name]
        if (name, i) not in cache:
            cache[name, i] = [dataset(meta, name, i, s) for s in ("train", "test")]
        row["runs"].append(
            train(scale, name, seed, i, meta, cache[name, i], row["checks"])
        )
        save()
    row.update(summarize(row))
    save()


if __name__ == "__main__":
    execute("device", experiment)
