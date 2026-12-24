"""Compare recency coding with the controls and schedule from weft PRs 518 and 523."""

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
from verify_alpha_lru_exact_q import encode, decode

T, D, V, HEADS, BOS = 96, 64, 256, 4, 255
SEEDS = (17, 29, 43, 71, 101)
STEPS = 320
ARMS = (
    "l1_baseline",
    "l2_supersymbol",
    "l2_entropy_spike",
    "lhsq_anon_spatial",
    "alpha_lru_only",
    "alpha_lru_l2",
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
    ranked = sorted(
        (t for t in range(128, V) if tokcount[t] > 0), key=lambda t: (-int(tokcount[t]), t)
    )[:96]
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


SYNTAX = (
    b"def pair(",
    b", ",
    b"):\n    if ",
    b" < ",
    b":\n        return ",
    b"\n    return ",
    b" + ",
    b" - ",
    b" * ",
    b"\n\n",
)
NAMES = tuple(f"v{i:02d}".encode() for i in range(64))


def grammar(n, seed):
    import random

    rng = random.Random(seed)
    ids = []
    for _ in range(n):
        x, y = rng.sample(range(len(SYNTAX), len(SYNTAX) + len(NAMES)), 2)
        ids.extend([0, x, 1, y, 2, x, 3, y])
        uses = [x] * rng.randint(2, 5) + [y] * rng.randint(2, 5)
        rng.shuffle(uses)
        split = rng.randint(2, len(uses) - 2)
        for start, expr in [(4, uses[:split]), (5, uses[split:])]:
            ids.extend([start, expr[0]])
            for v in expr[1:]:
                ids.extend([rng.randrange(6, 9), v])
        ids.append(9)
    return np.array(ids, dtype=np.int32)


def expand(ids, book):
    return b"".join(book[int(k)] for k in ids)


def corpus(name):
    if name == "grammar":
        import re

        book = dict(enumerate(SYNTAX + NAMES))
        streams = (grammar(30000, 2026), grammar(2048, 2027))
        raw = [expand(a, book) for a in streams]
        inv = {v: k for k, v in book.items()}
        lexer = re.compile(b"|".join(map(re.escape, inv)))
        for a, b in zip(raw, streams):
            check(np.array_equal([inv[x] for x in lexer.findall(a)], b), "grammar lexer")
        return streams, book, raw, raw, 8

    folders = (SOURCE, SOURCE / "email")
    files = [sorted(p.glob("*.py")) for p in folders]
    check(set(files[0]).isdisjoint(files[1]), "split leakage")
    raw = [b"\n".join(p.read_bytes() for p in group) for group in files]
    check(
        [hashlib.sha256(r).hexdigest() for r in raw]
        == [
            "377f643c8c1eed09591a6991ce0017b7e73a6accd5c33c3b6827bbbeeaf9ec1b",
            "f119becbb5de0f350bc964691bfc2e65f43a5ed0e78f4aa95e39bbb3a3360ad1",
        ],
        "raw CPython split drift",
    )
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

    return spectral(np.hstack((fwd, bwd)))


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


def closed_set(train, f, grammar):
    if grammar:
        return list(range(len(SYNTAX)))
    return np.argsort(-np.bincount(train, minlength=V), kind="stable")[:f].tolist()


def proxy(x, y, split, vocab):
    packed = x * V + y
    counts = np.bincount(packed[:split], minlength=V * V).reshape(V, V)
    denom = counts.sum(1) + vocab
    return float(np.log2(denom[x[split:]] / (counts[x[split:], y[split:]] + 1)).sum())


def calibrate(train, grammar, reset):
    split = len(train) * 9 // 10
    trials = []
    prev = np.r_[BOS, train[:-1]]
    raw = train.astype(np.uint8).tobytes()
    for f in [len(SYNTAX)] if grammar else [16, 32, 64]:
        closed = closed_set(train[:split], f, grammar)
        for k in (16, 32, 64):
            if f + k + 1 > 127:
                continue
            ids = np.array(encode(raw, closed, k, **reset)[0], dtype=np.int32)
            miss = np.flatnonzero(ids == f + k)
            macro = proxy(np.r_[BOS, ids[:-1]], ids, split, f + k + 1)
            literal = proxy(prev[miss], train[miss], np.searchsorted(miss, split), V - f)
            trials.append(dict(f=f, k=k, macro_bits=macro, miss_bits=literal, bits=macro + literal))
    best = min(trials, key=lambda t: (t["bits"], t["f"], t["k"]))
    return closed_set(train, best["f"], grammar), best["k"], trials


def bpe(streams, n):
    # Each rule consumes two earlier codes. Expansion is therefore acyclic.
    book = [bytes([i]) for i in range(n)]
    train, test = streams
    for code in range(n, 127):
        a = np.frombuffer(train, np.uint8).astype(np.int32)
        counts = np.bincount(a[:-1] * V + a[1:])
        best = int(counts.argmax())
        if counts[best] < 2:
            break
        u, v = divmod(best, V)
        book.append(book[u] + book[v])
        pair, new = bytes([u, v]), bytes([code])
        train, test = train.replace(pair, new), test.replace(pair, new)
    return [train, test], book


def pointers(streams, grammar, audit, book, add):
    reset = dict(marker=0) if grammar else dict(chunk=4096)
    closed, k, trials = calibrate(streams[0], grammar, reset)
    f = len(closed)
    events, tails = zip(
        *(encode(a.astype(np.uint8).tobytes(), closed, k, **reset) for a in streams)
    )
    plain = list(map(bytes, events))
    merged, pieces = bpe(plain, f + k + 1)
    features = []
    for i, a in enumerate(streams):
        decoded = expand(merged[i], pieces)
        check(decoded == plain[i], "pointer BPE inversion")
        # Only use cache contents known before the literal is read.
        rows = np.full((len(tails[i]), 3 + k), BOS, dtype=np.uint8)
        rows[:, 0] = tails[i]
        prior = np.pad(a, (2, 0), constant_values=BOS)
        positions = np.flatnonzero(np.frombuffer(decoded, np.uint8) == f + k)
        rows[:, 1], rows[:, 2] = prior[positions + 1], prior[positions]
        j = 0

        def observe(pos, cache):
            nonlocal j
            check(pos == positions[j], "miss positions")
            rows[j, 3 : 3 + len(cache)] = cache
            j += 1

        result = decode(decoded, tails[i], closed, k, on_miss=observe, **reset)
        check(j == len(rows) and np.array_equal(result, a), "pointer inversion")
        audit(expand(result, book), i)
        features.append(rows)
    misses = len(tails[1])
    hits = sum(f <= code < f + k for code in plain[1])
    info = dict(
        closed=closed,
        f=f,
        k=k,
        calibration=trials,
        reset=reset,
        hits=hits,
        misses=misses,
        hit_rate=hits / (hits + misses),
        miss_rate=misses / (hits + misses),
        train_misses=len(tails[0]),
    )
    for arm, seq in zip(ARMS[4:], [plain, merged]):
        ids = [np.frombuffer(a, np.uint8).astype(np.int32) for a in seq]
        add(
            arm,
            ids,
            (closed, features),
            **info,
            dictionary=[p.hex() for p in pieces] if arm == ARMS[5] else [],
        )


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

    def add(arm, seq, labels=None, **extra):
        details = dict(
            train_targets=len(seq[0]),
            test_targets=len(seq[1]),
            ratio=len(seq[1]) / len(test),
            **extra,
        )
        meta["arms"][arm] = details
        bundles[arm] = (seq, labels)

    add(ARMS[0], streams)
    add(ARMS[1], z)
    add(ARMS[2], streams, middle_ratio=2 / 3)
    freq[train[-1], train[0]] += 1
    labels = partitions(freq, m)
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
    add(ARMS[3], seq, labels, class_map=labels.tolist(), dictionary=[p.hex() for p in pieces])
    pointers(streams, name == "grammar", audit, book, add)
    return meta, bundles, surprise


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
    blocks = tensor(a[: len(a) // T * T]).view(-1, T, *a.shape[1:])
    gen = torch.Generator(device="cuda").manual_seed(seed)
    ids = torch.randint(len(blocks), (sum(sizes),), generator=gen, device="cuda")
    return blocks[ids].split(sizes)


def predict(model, y, mask, spatial):
    if mask is None:
        return model(context(y, 127 if spatial else BOS))
    if model.arm in ARMS[4:]:
        prev = model.local_emb(y[..., 1]) + 0.5 * model.local_emb(y[..., 2])
        scores = model.local_out(prev).masked_fill(mask, -torch.inf)
        return scores.scatter(-1, y[..., 3:], -torch.inf)
    # mask[y] depends only on the decoded class, never the rank.
    return model.local(context(y, BOS)).masked_fill(mask[y], -torch.inf)


def loss(model, y, mask, spatial):
    scores = predict(model, y, mask, spatial)
    if y.ndim == 3:
        y = y[..., 0]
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
            [(f, model.local, BOS)] if model.arm == ARMS[3] else []
        ):
            base = context(target[:1], start).expand(T, -1).contiguous()
            pos = torch.arange(T, device="cuda")
            suffix = pos[None, :] > pos[:, None]
            alt = torch.where(suffix, (base + 37) % start, base)
            err = (fn(base) - fn(alt)).abs().masked_fill(suffix[..., None], 0).max().item()
            check(err == 0, "future leakage")
        if model.arm in ARMS[4:]:
            # The label column and future rows must not affect a prediction.
            alt = f.clone()
            alt[..., 0] = (alt[..., 0] + 1) % BOS
            alt[:, T // 2 :] = BOS
            check(
                torch.equal(
                    predict(model, f, mask, True)[:, : T // 2],
                    predict(model, alt, mask, True)[:, : T // 2],
                ),
                "miss leakage",
            )
    return dict(batch=len(y), flops=observed, prefix_error=0)


@torch.no_grad()
def evaluate(model, test, mask, spatial):
    if test.ndim == 2:
        seq = F.pad(tensor(test), (0, 0, 0, -len(test) % T), value=BOS).view(-1, T, test.shape[1])
        seq.view(-1, test.shape[1])[len(test) :, 0] = -100
    else:
        seq = F.pad(tensor(test), (0, -len(test) % T), value=-100).view(-1, T)
    nats, scored, err = 0.0, 0, 0.0
    for y in seq.split(96):
        scores = predict(model, y.clamp_min(0), mask, spatial).double()
        if y.ndim == 3:
            y = y[..., 0]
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
    if arm in ARMS[4:]:
        closed, (local_train, local_test) = labels
        fs = batches(local_train, sizes, seed + 1000)
        mask = tensor(np.isin(np.arange(V), closed + [BOS])).bool()
    elif spatial:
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
        header_bits=meta["literal_bits"] + meta["framing_bits"],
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
    margin = 0.05 if name == "grammar" else 0
    required = ARMS[:4] if name == "grammar" else (ARMS[0], ARMS[1], ARMS[3])
    paired = {}
    for a in ARMS[:-1]:
        gains = [x["bpb"] - y["bpb"] for x, y in zip(groups[a], groups[ARMS[-1]])]
        d = stats(gains)
        sd, mu = d["sd"], d["mean"]
        p = float(2 * stdtr(4, -abs(mu) * math.sqrt(5) / sd)) if sd else float(mu == 0)
        paired[a] = dict(
            **d,
            p=p,
            gains=gains,
            required=a in required,
            passed=mu > 0 and mu >= margin and p < 0.01,
        )
    return dict(
        scores=means,
        control_minus_full=paired,
        margin=margin,
        gate_b=all(v["passed"] for v in paired.values() if v["required"]),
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
    row["codec_sha256"] = hashlib.sha256(
        Path(__file__).with_name("verify_alpha_lru_exact_q.py").read_bytes()
    ).hexdigest()
    prepared = {name: data(name) for name in CORPORA}
    print("All byte round trips passed before training", flush=True)
    for name in CORPORA:
        meta, bundles, surprise = prepared.pop(name)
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
    c = row["corpora"]["cpython"]["arms"][ARMS[-1]]
    ratio, hits = c["ratio"], c["hit_rate"]
    row["gate_a"] = dict(
        cpython_hit_rate=hits, cpython_ratio=ratio, passed=hits >= 0.5 and ratio <= 0.72
    )
    row["gate_b"] = all(v["gate_b"] for v in row["primary"].values())
    row["verdict"] = "PASS" if row["gate_a"]["passed"] and row["gate_b"] else "FALSIFIED"
    save()


if __name__ == "__main__":
    D = int(sys.argv[1])
    check(D in (64, 208), "expected width 64 or 208")
    execute("width_" + str(D), experiment)
