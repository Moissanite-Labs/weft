"""Measure total code length after clustering tokens by their neighbours.

Baseline codecs, model, training schedule and runtime adapted from weft PR 518.
"""

import statistics
from scipy.cluster.hierarchy import linkage, cut_tree
from scipy.special import stdtr
import hashlib
import math
from pathlib import Path
import sys
import time

import numpy as np
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.flop_counter import FlopCounterMode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from guarded_runtime import check, execute

T, D, V, HEADS, BOS = 96, 64, 256, 4, 255
SEEDS = (17, 29, 43, 71, 101)
STEPS = 320
ARMS = (
    "l1_baseline",
    "l2_factored_supersymbol",
    "l2_entropy_spike",
    "lhsq_random_class_null",
    "lhsq_rev_only_ablation",
    "lhsq_bi_full",
)
SOURCE = Path("/usr/lib/python3.14")
CORPORA = ("grammar", "cpython")


def flops(batch, upper):
    lengths = [T, upper, upper, T]
    # Bias-free QKV+output and 2x FF, full QK and AV, final logits. Both adjoints.
    return 6 * batch * (sum(8 * D * D * n + 2 * n * n * D for n in lengths) + T * D * V)


def merge(raw, pairs):
    # A single simultaneous BPE round. Greedy leftmost match, deterministic inverse.
    buf = bytearray()
    i = 0
    while i < len(raw):
        code = pairs.get(raw[i : i + 2])
        if code is None:
            buf.append(raw[i])
            i += 1
        else:
            buf.append(code)
            i += 2
    return bytes(buf)


def surprise_matrix(freq):
    # Add-1 conditional surprise on the train L1 stream. Zero-count contexts
    # (BOS) back off to the add-1 unigram. Train-only, causal, deterministic.
    row, col, total = freq.sum(1), freq.sum(0), freq.sum()
    cond = (freq + 1) / (row[:, None] + V)
    cond[row == 0] = (col + 1) / (total + V)
    return -np.log2(cond)


def level2_codes(ids):
    # 31 super-symbol codes: Layer-1 bigrams and trigrams ranked by MDL gain
    # count*(length-1), ties by pattern tuple.
    cand = []
    for width in (2, 3):
        if width == 2:
            keys = ids[:-1] * 256 + ids[1:]
        else:
            keys = ids[:-2] * 65536 + ids[1:-1] * 256 + ids[2:]
        cnt = np.bincount(keys, minlength=256**width)
        for k in np.flatnonzero(cnt):
            k = int(k)
            pat = tuple((k // 256 ** (width - 1 - j)) % 256 for j in range(width))
            cand.append((int(cnt[k]) * (width - 1), pat))
    cand.sort(key=lambda cp: (-cp[0], cp[1]))
    codes = {pat: 224 + i for i, (_, pat) in enumerate(cand[:31])}
    # Keep the 96 most common merge codes.
    tokcount = np.bincount(ids, minlength=V)
    ranked = sorted((t for t in range(128, V) if tokcount[t] > 0), key=lambda t: (-int(tokcount[t]), t))[
        :96
    ]
    pt = {t: 128 + j for j, t in enumerate(ranked)}
    return codes, pt


def encode_l2(ids, codes, pt, l1_decode):
    # Leftmost greedy longest match (trigram before bigram). Unmatched byte
    # singles and passthrough merge codes emit one symbol; any other unmatched
    # merge code falls back to its two constituent byte singles.
    out = []
    i, n = 0, len(ids)
    while i < n:
        t = int(ids[i])
        c = codes.get((t, int(ids[i + 1]), int(ids[i + 2]))) if i + 2 < n else None
        if c is not None:
            out.append(c)
            i += 3
            continue
        c = codes.get((t, int(ids[i + 1]))) if i + 1 < n else None
        if c is not None:
            out.append(c)
            i += 2
            continue
        if t < 128:
            out.append(t)
        elif t in pt:
            out.append(pt[t])
        else:
            piece = tuple(l1_decode[t])
            out.extend(piece)
        i += 1
    return np.array(out, dtype=np.int32)


def decode_l2(z, codes, pt, l1_decode):
    inv_codes = {c: pat for pat, c in codes.items()}
    inv_pt = {v: t for t, v in pt.items()}
    buf = bytearray()
    for v in z:
        v = int(v)
        if v < 128:
            buf.extend(l1_decode[v])
        elif v in inv_pt:
            buf.extend(l1_decode[inv_pt[v]])
        else:
            for t in inv_codes[v]:
                buf.extend(l1_decode[t])
    return bytes(buf)


def grammar(n, seed):
    rng = np.random.default_rng(seed)
    ids = []

    def node(t, depth):
        ids.extend([t, 6 + 32 * t + int(rng.integers(32)), 4 + t])
        if depth < 5:
            roll = rng.random()
            if roll < 0.30:
                node(t, depth + 1)
            if roll < 0.10:
                node(1 - t, depth + 1)
        ids.append(2 + t)

    for t in rng.integers(2, size=n).tolist():
        node(t, 0)
    return np.asarray(ids, dtype=np.int32)


def expand(ids, book):
    return b"".join(book[int(k)] for k in ids)


def corpus(name):
    if name == "grammar":
        # Prefix-free names end with a space. Delimiters and operators stand alone.
        book = dict(
            enumerate(
                [b"(", b"[", b")", b"]", b"+", b"*"]
                + [f"{c}{k} ".encode() for c in "ab" for k in range(32)]
            )
        )
        streams = (grammar(120000, 2026), grammar(8192, 2027))
        raw = [expand(a, book) for a in streams]
        import re

        inv = {v: k for k, v in book.items()}
        for a, b in zip(raw, streams):
            check(np.array_equal([inv[x] for x in re.findall(rb"[ab][0-9]+ |.", a)], b), "grammar lexer")
        return streams, book, raw, raw, 8

    folders = (SOURCE, SOURCE / "email")
    files = [sorted(p.glob("*.py")) for p in folders]
    check(set(files[0]).isdisjoint(files[1]), "split leakage")
    raw = [b"\n".join(p.read_bytes() for p in group) for group in files]
    projected = [r.translate(bytes(min(127, i) for i in range(V))) for r in raw]
    check(
        [hashlib.sha256(r).hexdigest() for r in projected]
        == [
            "a44f429993746efbc806344a2a686a7f927c92b073eea299972cc294c9d64b23",
            "0f8f3c28f95662992f362a0bb72346650461eaee75a6ff3606dc2d55fdf4a8af",
        ],
        "CPython split drift",
    )
    ids = np.frombuffer(projected[0], np.uint8).astype(np.int32)
    counts = np.bincount(ids[:-1] * V + ids[1:], minlength=V * V)
    pairs = {
        int(k).to_bytes(2, "big"): 128 + i
        for i, k in enumerate(np.argsort(-counts, kind="stable")[:127])
    }
    book = {k: bytes([k]) for k in range(128)} | {v: k for k, v in pairs.items()}
    streams = [np.frombuffer(merge(r, pairs), np.uint8).astype(np.int32) for r in projected]
    return streams, book, raw, projected, 16


def partitions(freq, m):
    # Close the training path into a cycle so row and column masses agree.
    mass = freq.sum(1)
    active = mass > 0
    fwd = freq[active] / mass[active, None]
    bwd = freq.T[active] / mass[active, None]

    def spectral(x):
        u, s, _ = np.linalg.svd(x, full_matrices=False)
        labels = np.zeros(V, dtype=np.int32)
        labels[active] = cut_tree(linkage(u * s, method="ward"), n_clusters=m).ravel()
        labels[BOS] = -1
        return labels

    bi = spectral(np.hstack((fwd, bwd)))
    rev = spectral((fwd + bwd) / 2)
    null = bi.copy()
    rng = np.random.default_rng(2028)
    for k in range(int(mass.max()).bit_length()):
        band = np.flatnonzero((mass >= 2**k) & (mass < 2 ** (k + 1)))
        null[band] = rng.permutation(bi[band])
        check(sorted(null[band]) == sorted(bi[band]), "null frequencies")
    return null, rev, bi


def class_book(ids, m):
    # Count packed base-m n-grams with stable lexicographic tie breaks.
    candidates = []
    keys = ids
    for width in (2, 3, 4):
        keys = keys[:-1] * m + ids[width - 1 :]
        counts = np.bincount(keys)
        for i in np.flatnonzero(counts):
            pat = bytes(int(i) // (m**j) % m for j in reversed(range(width)))
            candidates.append((-int(counts[i]) * (width - 1), pat))
    return [bytes([i]) for i in range(m)] + [p for _, p in sorted(candidates)[: 127 - m]]


def contract(classes, book):
    inv = {p: i for i, p in enumerate(book)}
    stream = classes.astype(np.uint8).tobytes()
    out = bytearray()
    i = 0
    while i < len(stream):
        for width in (4, 3, 2, 1):
            piece = stream[i : i + width]
            if piece in inv:
                out.append(inv[piece])
                i += len(piece)
                break
    z = np.frombuffer(out, np.uint8).astype(np.int32)
    check(expand(z, book) == stream, "class inversion")
    return z


def routing_cuts(ids, surprise):
    # The model pools shifted inputs, hence a start symbol at each reset.
    targets = np.pad(ids, (0, -len(ids) % T)).reshape(-1, T)
    x = np.column_stack((np.full(len(targets), BOS), targets[:, :-1]))
    a, b = x[:, ::3], x[:, 1::3]
    prev = np.column_stack((np.full(len(x), BOS), x[:, 2:-1:3]))
    left = surprise[a, b] > np.where(a == BOS, 0, surprise[prev, a])
    cuts = np.stack((~left, left, np.ones_like(left)), axis=-1).reshape(-1, T)
    return np.column_stack((cuts[:, 1:], np.ones(len(x), bool))).ravel()[: len(ids)]


def data(name):
    streams, book, raw, projected, m = corpus(name)
    train, test = streams
    escape = [bytes(x for x in r if x >= 127) for r in raw]

    def audit(decoded, i):
        check(decoded == projected[i], "codec mismatch")
        it = iter(escape[i])
        restored = bytes(next(it) if b == 127 else b for b in decoded)
        check(restored == raw[i] and next(it, None) is None, "original bytes")

    for i, a in enumerate(streams):
        audit(expand(a, book), i)
    freq = np.bincount(train[:-1] * V + train[1:], minlength=V * V).reshape(V, V)
    surprise = surprise_matrix(freq)
    codes, pt = level2_codes(train)
    z = [encode_l2(a, codes, pt, book) for a in streams]
    for i, a in enumerate(z):
        audit(decode_l2(a, codes, pt, book), i)
    meta = dict(
        raw_sha256=[hashlib.sha256(r).hexdigest() for r in raw],
        bytes=list(map(len, raw)),
        l1=list(map(len, streams)),
        test_escapes=len(escape[1]),
        framing_bits=64,
        literal_bits=8 * len(escape[1]),
        arms={},
    )
    bundles = {}

    def add(arm, seq, labels=None, cuts=None, **extra):
        details = dict(
            train_targets=len(seq[0]), test_targets=len(seq[1]), ratio=len(seq[1]) / len(test), **extra
        )
        if cuts is not None and name == "grammar":
            opened = test < 2
            details.update(
                openers=int(opened.sum()),
                cuts=int(cuts[opened].sum()),
                cut_rate=float(cuts[opened].mean()),
            )
        meta["arms"][arm] = details
        bundles[arm] = (seq, labels)

    add(ARMS[0], streams)
    add(ARMS[1], z)
    add(ARMS[2], streams, cuts=routing_cuts(test, surprise), middle_ratio=2 / 3)
    freq[train[-1], train[0]] += 1
    for arm, labels in zip(ARMS[3:], partitions(freq, m)):
        pieces = class_book(labels[train], m)
        seq = [contract(labels[a], pieces) for a in streams]
        # Decode the macro stream and recover each token by its within-class rank.
        members = [np.flatnonzero(labels == j) for j in range(m)]
        ranks = np.zeros(V, dtype=int)
        for group in members:
            ranks[group] = np.arange(len(group))
        for i, a in enumerate(streams):
            cl = np.frombuffer(expand(seq[i], pieces), np.uint8)
            recovered = np.empty_like(a)
            for j, group in enumerate(members):
                idx = np.flatnonzero(cl == j)
                recovered[idx] = group[ranks[a[idx]]]
            check(np.array_equal(recovered, a), "fiber inversion")
            audit(expand(recovered, book), i)
        cuts = np.zeros(len(test), bool)
        ends = np.cumsum(np.array(list(map(len, pieces)))[seq[1]]) - 1
        cuts[ends] = True
        add(
            arm,
            seq,
            labels,
            cuts,
            class_map=labels.tolist(),
            dictionary=[p.hex() for p in pieces],
            train_mass=np.bincount(labels[train]).tolist(),
        )
    return meta, bundles, surprise


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm = nn.LayerNorm(D)
        self.qkv = nn.Linear(D, 3 * D, bias=False)
        self.proj = nn.Linear(D, D, bias=False)
        self.ff = nn.Sequential(
            nn.LayerNorm(D), nn.Linear(D, 2 * D, bias=False), nn.GELU(), nn.Linear(2 * D, D, bias=False)
        )

    def forward(self, x, mask):
        b, t, d = x.shape
        q, k, v = self.qkv(self.norm(x)).view(b, t, 3, HEADS, d // HEADS).permute(2, 0, 3, 1, 4)
        score = (q @ k.transpose(-2, -1)) * (d // HEADS) ** -0.5
        weights = score.masked_fill(mask[:t, :t], -torch.inf).softmax(-1)
        x = x + self.proj((weights @ v).transpose(1, 2).reshape(b, t, d))
        return x + self.ff(x)


class Model(nn.Module):
    def __init__(self, arm, surprise):
        super().__init__()
        self.arm, self.surprise = arm, surprise
        size = 128 if arm in ARMS[3:] else V
        self.emb = nn.Embedding(size, D)
        self.pos = nn.Parameter(torch.randn(T, D) * 0.2)
        self.blocks = nn.ModuleList(Block() for _ in range(4))
        self.head = nn.Sequential(nn.LayerNorm(D), nn.Linear(D, size, bias=False))
        if arm in ARMS[3:]:
            self.local_emb = nn.Embedding(V, D // 2)
            self.local_out = nn.Linear(D // 2, V, bias=False)
        self.register_buffer("mask", torch.ones(T, T, dtype=torch.bool).triu(1))
        self.register_buffer("read", torch.arange(T) // 3 * 2 + torch.arange(T) % 3)

    def forward(self, x):
        h = self.blocks[0](self.emb(x) + self.pos, self.mask)
        compressed = self.arm == ARMS[2]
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
        return self.head(self.blocks[3](u, self.mask))

    def local(self, x):
        prev = self.local_emb(x)
        return self.local_out(prev + 0.5 * F.pad(prev[:, :-1], (0, 0, 1, 0)))


def context(y, start):
    return F.pad(y[:, :-1], (1, 0), value=start)


def tensor(a):
    return torch.as_tensor(a, device="cuda", dtype=torch.long)


def batches(a, sizes, seed):
    blocks = tensor(a[: len(a) // T * T]).view(-1, T)
    gen = torch.Generator(device="cuda").manual_seed(seed)
    ids = torch.randint(len(blocks), (sum(sizes),), generator=gen, device="cuda")
    return blocks[ids].split(sizes)


def predict(model, y, mask, spatial):
    if mask is None:
        return model(context(y, 127 if spatial else BOS))
    # mask[y] depends only on the decoded class, never the rank.
    return model.local(context(y, BOS)).masked_fill(mask[y], -torch.inf)


def loss(model, y, mask, spatial):
    scores = predict(model, y, mask, spatial)
    return F.cross_entropy(scores.flatten(0, 1), y.flatten())


def verify(model, y, f, mask, upper):
    spatial = mask is not None
    with FlopCounterMode(display=False) as counter:
        objective = loss(model, y, None, spatial)
        if spatial:
            objective = objective + loss(model, f, mask, True)
        objective.backward()
    observed = counter.get_total_flops()
    check(observed == flops(len(y), upper), f"budget {observed} vs {flops(len(y), upper)}")
    model.zero_grad(set_to_none=True)
    with torch.no_grad():
        for target, fn, start in [(y, model, 127 if spatial else BOS)] + (
            [(f, model.local, BOS)] if spatial else []
        ):
            base = context(target[:1], start).expand(T, -1).contiguous()
            pos = torch.arange(T, device="cuda")
            suffix = pos[None, :] > pos[:, None]
            alt = torch.where(suffix, (base + 37) % start, base)
            err = (fn(base) - fn(alt)).abs().masked_fill(suffix[..., None], 0).max().item()
            check(err == 0, "future leakage")
    return dict(batch=len(y), flops=observed, prefix_error=0)


@torch.no_grad()
def evaluate(model, test, mask, spatial):
    seq = F.pad(tensor(test), (0, -len(test) % T), value=-100).view(-1, T)
    nats, scored, err = 0.0, 0, 0.0
    for y in seq.split(96):
        scores = predict(model, y.clamp_min(0), mask, spatial).double()
        err = max(err, (scores.softmax(-1).sum(-1) - 1).abs().max().item())
        nats += F.cross_entropy(scores.flatten(0, 1), y.flatten(), reduction="sum").item()
        scored += int((y != -100).sum())
    check(scored == len(test) and err < 1e-9 and math.isfinite(nats), "score audit")
    return nats / math.log(2), scored, err


def train(meta, bundles, surprise, arm, seed, checks):
    (a, b), labels = bundles[arm]
    spatial = labels is not None
    route = arm == ARMS[2]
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
    fs, mask = [None] * STEPS, None
    if spatial:
        local_train, local_test = bundles[ARMS[0]][0]
        fs = batches(local_train, sizes, seed + 1000)
        mask = tensor(labels[:, None] != labels[None, :]).bool()
    if arm not in checks:
        checks[arm] = [
            verify(model, ys[i], fs[i], mask, upper) for i in map(sizes.index, sorted(set(sizes)))
        ]
    opt = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.01, fused=True)
    torch.cuda.synchronize()
    start = time.perf_counter()
    curve = []
    for i, y in enumerate(ys):
        factor = min(1, (i + 1) / 16) * (0.55 + 0.45 * math.cos(math.pi * i / STEPS))
        opt.param_groups[0]["lr"] = 0.003 * factor
        opt.zero_grad(set_to_none=True)
        objective = loss(model, y, None, spatial)
        if spatial:
            objective = objective + loss(model, fs[i], mask, True)
        objective.backward()
        opt.step()
        curve.append(objective.detach())
    torch.cuda.synchronize()
    elapsed = time.perf_counter() - start
    macro, mc, err = evaluate(model, b, None, spatial)
    local, fc, fe = evaluate(model, local_test, mask, True) if spatial else (0.0, 0, 0.0)
    size = meta["bytes"][1]
    fiber = local + meta["literal_bits"] + meta["framing_bits"]
    bpb = macro / size + fiber / size
    print(D, seed, arm, round(bpb, 7), round(elapsed, 2), flush=True)
    return dict(
        seed=seed,
        arm=arm,
        params=n,
        steps=STEPS,
        flops=flops(sum(sizes), upper),
        train_tokens=T * sum(sizes) * (1 + int(spatial)),
        train_seconds=elapsed,
        objective_by_40_steps=torch.stack(curve).reshape(8, -1).mean(1).tolist(),
        macro_bits=macro,
        local_bits=local,
        scored_bytes=size,
        macro_scored=mc,
        local_scored=fc,
        normalization_error=max(err, fe),
        macro_bpb=macro / size,
        fiber_bpb=fiber / size,
        bpb=bpb,
    )


def stats(x):
    return dict(mean=statistics.mean(x), sd=statistics.stdev(x))


def summarize(rows, name):
    check(
        len(rows) == 30 and len({(r["params"], r["flops"], r["scored_bytes"]) for r in rows}) == 1,
        "fit budget",
    )
    groups = {a: [r for r in rows if r["arm"] == a] for a in ARMS}
    for group in groups.values():
        check(tuple(r["seed"] for r in group) == SEEDS, "seed order")
    means = {
        a: {k: stats([r[k] for r in group]) for k in ("macro_bpb", "fiber_bpb", "bpb")}
        for a, group in groups.items()
    }
    margin = 0.03 if name == "grammar" else 0.015
    paired = {}
    for a in ARMS[:-1]:
        gains = [x["bpb"] - y["bpb"] for x, y in zip(groups[a], groups[ARMS[-1]])]
        d = stats(gains)
        sd, mu = d["sd"], d["mean"]
        p = float(2 * stdtr(4, -abs(mu) * math.sqrt(5) / sd)) if sd else float(mu == 0)
        paired[a] = dict(**d, p=p, gains=gains, passed=mu >= margin and p < 0.01)
    return dict(
        scores=means,
        control_minus_full=paired,
        margin=margin,
        gate_b=all(v["passed"] for v in paired.values()),
    )


def experiment(row, save):
    torch.backends.cuda.matmul.allow_tf32 = True
    import scipy

    row.update(
        width=D,
        seeds=SEEDS,
        corpora={},
        checks={},
        primary={},
        numpy=np.__version__,
        scipy=scipy.__version__,
    )
    for name in CORPORA:
        print("preparing", name, flush=True)
        meta, bundles, surprise = data(name)
        row["corpora"][name] = meta
        checks = row["checks"][name] = {}
        save()
        for seed in SEEDS:
            for arm in ARMS:
                result = train(meta, bundles, surprise, arm, seed, checks)
                row["runs"].append(dict(corpus=name, **result))
                save()
        row["primary"][name] = summarize([r for r in row["runs"] if r["corpus"] == name], name)
        del bundles
    g = row["corpora"]["grammar"]["arms"]
    drop = 1 - g[ARMS[-1]]["cut_rate"] / g[ARMS[2]]["cut_rate"]
    ratio = row["corpora"]["cpython"]["arms"][ARMS[-1]]["ratio"]
    row["gate_a"] = dict(grammar_drop=drop, cpython_ratio=ratio, passed=drop >= 0.90 and ratio <= 0.65)
    row["gate_b"] = all(v["gate_b"] for v in row["primary"].values())
    row["verdict"] = "PASS" if row["gate_a"]["passed"] and row["gate_b"] else "FALSIFIED"
    save()


if __name__ == "__main__":
    D = int(sys.argv[1])
    check(D in (64, 208), "expected width 64 or 208")
    execute("width_" + str(D), experiment)
