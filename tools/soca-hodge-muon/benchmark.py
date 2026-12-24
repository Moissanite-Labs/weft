"""Offline BF16 benchmarks. Start with run_guarded.sh on an idle device."""

import ctypes as ct
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys
import sysconfig
import threading
import time

if os.environ.get("ALETHEIA_RESOURCE_GUARD_ACTIVE") != "1" or not os.environ.get(
    "ALETHEIA_RESOURCE_GUARD_LOCK"
):
    raise SystemExit("Use run_guarded.sh with the resource guard")

import torch
import torch.nn as nn
import torch.nn.functional as F

SEEDS = [17, 29, 43]
CONTINUAL = [
    "muon_bare",
    "adamw_grad_proj",
    "muon_post_proj",
    "soca_muon_hard",
    "soca_muon_soft_one",
]
LOOP = ["adamw", "muon_bare", "hodge_muon_split", "hodge_muon_cayley"]
POLISH = {"5M": "MMMMM", "4M+1g5": "MMMMG", "4M+1H": "MMMMH", "3M+2H": "MMMHH"}
LIMIT = int(6.5 * 2**30)
D = "cuda"
BF = torch.bfloat16
mean = statistics.mean


def save(path, data):
    with path.open("w") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


class Monitor:
    """Read device power and used bytes via the NVML shared library."""

    def __init__(self):
        self.lib = ct.CDLL("libnvidia-ml.so.1")
        self.handle = ct.c_void_p()
        if self.lib.nvmlInit_v2() or self.lib.nvmlDeviceGetHandleByIndex_v2(
            0, ct.byref(self.handle)
        ):
            raise RuntimeError("NVML init")
        self.samples = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.poll, daemon=True)
        self.phase = "setup"
        self.start = time.perf_counter()
        self.sample()
        self.thread.start()

    def sample(self):
        power = ct.c_uint()
        memory = (ct.c_ulonglong * 3)()
        if self.lib.nvmlDeviceGetPowerUsage(self.handle, ct.byref(power)) or (
            self.lib.nvmlDeviceGetMemoryInfo(self.handle, ct.byref(memory))
        ):
            raise RuntimeError("NVML sample")
        self.samples.append(
            [time.perf_counter() - self.start, power.value, memory[2], self.phase]
        )
        if memory[2] >= LIMIT:
            print("NVML memory limit reached", file=sys.stderr, flush=True)
            os._exit(2)

    def poll(self):
        while not self.stop.wait(0.1):
            try:
                self.sample()
            except Exception:
                os._exit(3)

    def finish(self, out):
        self.stop.set()
        self.thread.join()
        self.sample()
        self.lib.nvmlShutdown()
        save(
            out / "nvml.json",
            {
                "columns": ["elapsed_s", "power_mW", "used_bytes", "phase"],
                "samples": self.samples,
            },
        )
        dt = self.samples[-1][0] - self.samples[0][0]
        joules = sum(
            (b[0] - a[0]) * (a[1] + b[1]) / 2000
            for a, b in zip(self.samples, self.samples[1:])
        )
        return dict(
            samples=len(self.samples),
            seconds=dt,
            nvml_avg_power_w=joules / dt,
            energy_j=joules,
            energy_wh_run=joules / 3600,
            peak_used_bytes=max(s[2] for s in self.samples),
        )


def rand(*shape):
    return torch.randn(*shape, device=D)


def eye(n):
    return torch.eye(n, device=D)


def polar(g, schedule="MMMMM"):
    flip = g.size(-2) > g.size(-1)
    x = g.mT if flip else g
    x = (x / x.norm(dim=(-2, -1), keepdim=True).clamp_min(1e-12)).to(BF)
    for op in schedule:
        gram = x @ x.mT
        if op == "H":
            # Halley requires a solve. Form its system and solve in FP32.
            a = gram.float()
            i = eye(a.size(-1))
            x = torch.linalg.solve(i + 3 * a, (3 * i + a) @ x.float()).to(BF)
        else:
            a, b, c = (3.4445, -4.775, 2.0315) if op == "M" else (1.875, -1.25, 0.375)
            x = a * x + (b * gram + c * (gram @ gram)) @ x
    return (x.mT if flip else x).float()


def direction(g, m, v, t, adam):
    m.lerp_(g, 0.1)
    if adam:
        v.lerp_(g.square(), 0.001)
        return (m / (1 - 0.9**t)) / ((v / (1 - 0.999**t)).sqrt() + 1e-8)
    return polar(m)


def projectors(features):
    cov = features.float().T @ features.float() / len(features)
    ev, basis = torch.linalg.eigh(cov)
    old = basis[:, -(len(ev) // 4) :]
    alpha = 0.05 * ev.mean()
    soft = (basis * (alpha / (alpha + ev.clamp_min(0)))) @ basis.T
    return eye(len(ev)) - old @ old.T, soft


def continual(weights, tasks, loss, lr, steps, language=False):
    """Share the entire first task, then reset moments and replay identical B batches."""

    def fit(start, batches, arm, filters):
        w = [p.clone().requires_grad_() for p in start]
        m, v = [[torch.zeros_like(p) for p in w] for _ in range(2)]
        for t, batch in enumerate(batches, 1):
            error, _ = loss(w, batch)
            gradients = torch.autograd.grad(error, w)
            with torch.no_grad():
                for j, (p, g) in enumerate(zip(w, gradients)):
                    adam = arm == "adamw_grad_proj"
                    rate = lr / math.sqrt(max(p.shape)) if adam else lr
                    if filters:
                        hard, soft = filters[j]
                    if arm in ("adamw_grad_proj", "soca_muon_hard"):
                        g = g @ hard
                    elif arm == "soca_muon_soft_one":
                        g = g @ soft
                    u = direction(g, m[j], v[j], t, adam)
                    decay = p
                    if arm == "muon_post_proj":
                        u = u @ hard
                        decay = (p - start[j]) @ hard
                    if arm == "soca_muon_hard":
                        decay = (p - start[j]) @ hard
                    if arm == "soca_muon_soft_one":
                        u = u @ soft
                        decay = (p - start[j]) @ soft
                    p.add_(u + 0.01 * decay, alpha=-rate)
        return [p.detach() for p in w]

    train_a, test_a, train_b, test_b = tasks
    batches_a, batches_b = [
        [train[i] for i in torch.randint(len(train), (steps,)).tolist()]
        for train in (train_a, train_b)
    ]

    def evaluate(w, test):
        return torch.stack([loss(w, b)[0] for b in test]).mean().item()

    a0 = evaluate(weights, test_a)
    start = fit(weights, batches_a, "muon_bare", None)
    a, b = evaluate(start, test_a), evaluate(start, test_b)
    features = [loss(start, batch)[1] for batch in train_a]
    filters = [projectors(torch.cat(xs)) for xs in zip(*features)]
    rows = {}
    for arm in CONTINUAL:
        w = fit(start, batches_b, arm, filters)
        end_a, end_b = evaluate(w, test_a), evaluate(w, test_b)
        forget = math.exp(end_a) - math.exp(a) if language else end_a - a
        rows[arm] = dict(
            a_initial=a0,
            a_before=a,
            a_after=end_a,
            forget=forget,
            b_before=b,
            b_after=end_b,
            b_gain=b - end_b,
        )
    return rows


def synthetic(seed, hidden):
    torch.manual_seed(seed)
    n = 64
    q = torch.linalg.qr(rand(n, n)).Q
    shapes = [(n, n), (32, n)] if hidden else [(32, n)]

    def init():
        return [rand(*s) / 8 for s in shapes]

    def forward(w, x):
        features = [x]
        if hidden:
            x = F.gelu(F.linear(x.to(BF), w[0].to(BF)))
            features.append(x)
        return F.linear(x.to(BF), w[-1].to(BF)).float(), features

    def loss(w, batch):
        pred, features = forward(w, batch[0])
        return F.mse_loss(pred, batch[1]), features

    tasks = []
    for dim in [16, 64]:
        teacher = init()
        x = rand(40 * 128, dim) @ q[:dim] * math.sqrt(n / dim)
        y, _ = forward(teacher, x)
        blocks = list(zip(x.split(128), y.split(128)))
        tasks.extend([blocks[:32], blocks[32:]])
    return continual(init(), tasks, loss, 0.035, 96)


QWEN = "060db6499f32faf8b98477b0a26969ef7d8b9987"
LEAN = "51fa67f1f647ae1ecd81eef9f19306aa8a7b3a94"
GSM = "740312add88f781978c0658806c59bc2815b9866"


def language_tasks():
    import pyarrow.parquet as pq
    from huggingface_hub.constants import HF_HUB_CACHE
    from transformers import AutoModelForCausalLM, AutoTokenizer

    root = Path(HF_HUB_CACHE)
    model_path = root / "models--Qwen--Qwen2.5-0.5B" / "snapshots" / QWEN
    tok = AutoTokenizer.from_pretrained(model_path, local_files_only=True)
    net = (
        AutoModelForCausalLM.from_pretrained(
            model_path, local_files_only=True, dtype=BF
        )
        .eval()
        .requires_grad_(False)
        .to(D)
    )

    def read(name, rev, part, cols):
        path = root / name / "snapshots" / rev / (part + "-00000-of-00001.parquet")
        rows = next(pq.ParquetFile(path).iter_batches(512, columns=cols))
        return ["\n".join(str(row[k] or "") for k in cols) for row in rows.to_pylist()]

    lean = read(
        "datasets--project-numina--NuminaMath-LEAN",
        LEAN,
        "data/train",
        ["formal_statement"],
    )

    def gsm(part):
        return read(
            "datasets--openai--gsm8k", GSM, "main/" + part, ["question", "answer"]
        )

    # Cache frozen inputs to the last MLP output projection and final norm.
    buffers = {}

    def capture(key):
        def hook(module, args):
            buffers[key] = args[0].detach()

        return hook

    hooks = [
        module.register_forward_pre_hook(capture(key))
        for key, module in (
            ("x", net.model.layers[-1].mlp.down_proj),
            ("h", net.model.norm),
        )
    ]

    def cache(texts, count):
        ids = []
        for text in texts:
            ids.extend(tok.encode(text, add_special_tokens=False) + [tok.eos_token_id])
            if len(ids) >= count * 129:
                break
        chunks = torch.tensor(ids[: count * 129], device=D).view(count, 129)
        result = []
        for batch in chunks.split(4):
            net.model(input_ids=batch[:, :-1], use_cache=False)
            result.extend(
                zip(buffers["x"].unbind(), buffers["h"].unbind(), batch[:, 1:].unbind())
            )
        return result

    raw = [
        cache(texts, size)
        for texts, size in (
            (lean[:384], 32),
            (lean[384:], 8),
            (gsm("train"), 32),
            (gsm("test"), 8),
        )
    ]
    for hook in hooks:
        hook.remove()

    def run(seed):
        torch.manual_seed(seed)
        down = rand(4864, 16).to(BF)
        scale = torch.cat([h for _, h, _ in raw[0]]).float().square().mean().sqrt()
        tasks = [
            [
                (F.normalize((x @ down).float(), dim=-1) * math.sqrt(16), h, y)
                for x, h, y in split
            ]
            for split in raw
        ]

        def loss(w, batch):
            x, h, y = batch
            delta = (
                F.linear(x.to(BF), w[0].to(BF)).float() * scale * math.sqrt(896 / 16)
            )
            new_h = net.model.norm((h.float() + delta).to(BF))
            logits = net.lm_head(new_h)
            return F.cross_entropy(logits.float(), y), [x]

        return continual([torch.zeros(896, 16, device=D)], tasks, loss, 0.012, 64, True)

    return [run(seed) for seed in SEEDS]


def sym(x):
    return (x + x.T) / 2


def skew(x):
    return (x - x.T) / 2


def curl_probe(seed):
    torch.manual_seed(seed)
    s = sym(rand(32, 32)).to(BF).float()
    k = torch.zeros_like(s)
    k[:16, :16] = skew(rand(16, 16)).to(BF).float()
    mask = torch.ones_like(s)
    mask[:16, :16] = 0
    gs, gk = polar(s, "MMMMG"), polar(k, "MMMMG")

    def fraction(u):
        v = skew(u)
        return ((v * mask).norm() / v.norm()).item()

    return dict(
        bare=fraction(polar(s + k)),
        raw_split=fraction(gs + gk),
        split=fraction(sym(gs) + skew(gk)),
        sym_to_skew=skew(gs).norm().item(),
        skew_to_sym=sym(gk).norm().item(),
    )


def rollout(seed, attention):
    torch.manual_seed(seed)
    n = 32
    i = eye(n)
    q = torch.linalg.qr(rand(n, n)).Q
    s = (q * torch.linspace(0.14, 0.55, n, device=D)) @ q.T
    k = skew(rand(n, n))
    target = i - 0.5 * (s + 0.6 * k / torch.linalg.matrix_norm(k, 2))
    train, test = rand(6, 3, n) / math.sqrt(n), rand(32, 3, n) / math.sqrt(n)

    def trajectory(x, w, t):
        x, w = x.to(BF), w.to(BF)
        for _ in range(t):
            if attention:
                # Tied identity queries and keys. Learn the value projection.
                scores = (x @ x.mT) * 4
                x = scores.softmax(-1) @ x
            x = x @ w.T
            yield x.float()

    truth = [y + 0.05 * rand(*y.shape) for y in trajectory(train, target, 4)]
    held = list(trajectory(test, target, 48))

    def loss(w):
        return sum(F.mse_loss(y, t) for y, t in zip(trajectory(train, w, 4), truth)) / 4

    def fit(arm):
        cayley = arm == "hodge_muon_cayley"
        split = arm == "hodge_muon_split"
        # All four transitions start at the same matrix.
        w = 0.825 * i
        u, r = i, w
        m, v, ms, mk = [torch.zeros_like(w) for _ in range(4)]
        rate = 0.025
        max_leak = torch.zeros((), device=D)
        defects = []
        for step in range(1, 151):
            if cayley:
                u, r = u.detach().requires_grad_(), r.detach().requires_grad_()
                gu, gr = torch.autograd.grad(loss(u @ r), (u, r))
                u, r = u.detach(), r.detach()
                a, b = sym(gr), skew(gu @ u.T)
            else:
                w = w.detach().requires_grad_()
                (g,) = torch.autograd.grad(loss(w), w)
                w = w.detach()
                a, b = sym(g), skew(g)
            if split or cayley:
                ms.lerp_(a, 0.1)
                mk.lerp_(b, 0.1)
                ds, dk = polar(torch.stack([ms, mk]), "MMMMG").unbind()
                max_leak = torch.maximum(max_leak, skew(ds).norm() + sym(dk).norm())
                ds, j = sym(ds), skew(dk)
                if split:
                    w = w - rate * (ds + j)
                    # Guard the actual transition directly.
                    w = w / (torch.linalg.matrix_norm(w, 2) / 0.99).clamp_min(1)
                else:
                    tau = rate / 2
                    u = (i + (2 * tau / (1 + tau * tau)) * (tau * (j @ j) - j)) @ u
                    r = sym(r - rate * ds)
                    r = r / (torch.linalg.matrix_norm(r, 2) / 0.99).clamp_min(1)
                    ub = u.to(BF).float()
                    defects.append(
                        torch.stack([(u.T @ u - i).norm(), (ub.T @ ub - i).norm()])
                    )
            else:
                adam = arm == "adamw"
                update = direction(g, m, v, step, adam)
                if adam:
                    w = w * (
                        1 - 0.01 * rate / math.sqrt(n)
                    ) - rate * update / math.sqrt(n)
                else:
                    w = w - rate * update
        if cayley:
            w = u @ r
        pred = list(trajectory(test, w, 48))
        result = dict(
            mse4=F.mse_loss(pred[3], held[3]).item(),
            mse48=F.mse_loss(pred[47], held[47]).item(),
            norm=torch.linalg.matrix_norm(w.to(BF).float(), 2).item(),
        )
        if split or cayley:
            result.update(
                max_raw_channel_leak=max_leak.item(),
                applied_leak=(skew(ds).norm() + sym(j).norm()).item(),
            )
        if cayley:
            master, cast = torch.stack(defects).amax(0).tolist()
            result.update(
                max_master_defect=master,
                max_bf16_defect=cast,
                final_bf16_defect=defects[-1][1].item(),
                determinant=torch.det(ub).item(),
            )
        return result

    return {arm: fit(arm) for arm in LOOP}


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.qkv = nn.Linear(128, 384, bias=False)
        self.proj = nn.Linear(128, 128, bias=False)
        self.up = nn.Linear(128, 512, bias=False)
        self.down = nn.Linear(512, 128, bias=False)

    def forward(self, x):
        b, t, d = x.shape
        q, k, v = (
            self.qkv(F.layer_norm(x, (d,)))
            .view(b, t, 3, 4, 32)
            .permute(2, 0, 3, 1, 4)
            .unbind()
        )
        a = F.scaled_dot_product_attention(q, k, v, is_causal=True)
        x = x + self.proj(a.transpose(1, 2).reshape(b, t, d))
        return x + self.down(F.gelu(self.up(F.layer_norm(x, (d,)))))


class Decoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed = nn.Embedding(256, 128)
        self.pos = nn.Parameter(0.02 * torch.randn(128, 128))
        self.blocks = nn.Sequential(Block(), Block(), Block())
        self.head = nn.Linear(128, 256, bias=False)

    def forward(self, x):
        with torch.autocast("cuda", dtype=BF):
            h = self.blocks(self.embed(x[:, :-1]) + self.pos)
            logits = self.head(F.layer_norm(h, (128,)))
            return F.cross_entropy(logits.flatten(0, 1), x[:, 1:].flatten())


def corpus():
    root = Path(sysconfig.get_path("stdlib"))
    files = sorted(root.glob("*.py"))
    parts, info = [], []
    for part in ("train", "validation"):
        paths = [
            f for j, f in enumerate(files) if (j % 8 == 0) == (part == "validation")
        ]
        data = b"\n".join(f.read_bytes() for f in paths)
        info.append(
            dict(
                split=part,
                bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                files=[f.name for f in paths],
            )
        )
        parts.append(torch.frombuffer(bytearray(data), dtype=torch.uint8).to(D).long())
    return parts, info


def sync_clock():
    torch.cuda.synchronize()
    return time.perf_counter()


def decoder_run(seed, name, train, val):
    torch.manual_seed(seed)
    net = Decoder().to(D)
    aux = torch.optim.AdamW(
        [net.embed.weight, net.pos, net.head.weight], lr=0.003, fused=True
    )
    weights = list(net.blocks.parameters())
    moments = [torch.zeros_like(w) for w in weights]
    data = torch.randint(len(train) - 128, (180, 16, 1), device=D) + torch.arange(
        129, device=D
    )
    held = val[: 128 * 129].view(128, 129).split(16)

    @torch.no_grad()
    def evaluate():
        return torch.stack([net(batch) for batch in held]).mean().item() / math.log(2)

    traces, spectra, saved = [], [], []
    elapsed = 0.0
    initial = evaluate()
    start = sync_clock()
    for step, idx in enumerate(data.unbind(), 1):
        net.zero_grad(set_to_none=True)
        loss = net(train[idx])
        loss.backward()
        aux.step()
        with torch.no_grad():
            updates = []
            for p, m in zip(weights, moments):
                m.lerp_(p.grad, 0.1)
                u = polar(m, POLISH[name])
                p.add_(u, alpha=-0.012)
                updates.append(u)
        if step % 15 == 0:
            elapsed += sync_clock() - start
            traces.append(dict(step=step, train_s=elapsed, val_bpb=evaluate()))
            if step % 45 == 0:
                # Measure all singular values of all actual block updates.
                spectra.append(
                    [
                        float(s.max() - s.min())
                        for s in (torch.linalg.svdvals(u) for u in updates)
                    ]
                )
                if name == "5M":
                    saved.append([m.clone() for m in moments])
            start = sync_clock()
    return dict(
        initial_bpb=initial,
        val_bpb=traces[-1]["val_bpb"],
        train_s=elapsed,
        trace=traces,
        sv_ranges=spectra,
        spread=mean(sum(spectra, [])),
    ), saved


def timed_replay(samples):
    # Replay identical live moment matrices with each schedule in rotating order.
    times = {name: [] for name in POLISH}
    names = list(POLISH)
    for rep in range(9):
        for name in names[rep % 4 :] + names[: rep % 4]:
            start, end = (
                torch.cuda.Event(enable_timing=True),
                torch.cuda.Event(enable_timing=True),
            )
            start.record()
            for group in samples:
                for m in group:
                    polar(m, POLISH[name])
            end.record()
            end.synchronize()
            if rep:
                times[name].append(start.elapsed_time(end))
    return times


def pretrain(seed, parts):
    names = list(POLISH)
    offset = SEEDS.index(seed)
    rows = {}
    for name in names[offset:] + names[:offset]:
        data, samples = decoder_run(seed, name, *parts)
        if samples:
            replay = samples
        rows[name] = data
        print(seed, name, data["val_bpb"], data["train_s"], flush=True)
    times = timed_replay(replay)
    cap = min(d["train_s"] for d in rows.values())
    for name, d in rows.items():
        d["kernel_ms"] = times[name]
        d["median_ms"] = statistics.median(times[name])
        d["common_budget_s"] = cap
        d["at_budget"] = [t for t in d["trace"] if t["train_s"] <= cap][-1]
    return rows


def run(out, mon):
    import transformers
    import pyarrow

    if (
        "RTX 3080" not in torch.cuda.get_device_name()
        or not torch.cuda.is_bf16_supported()
    ):
        raise RuntimeError("Expected a BF16-capable RTX 3080")
    torch.cuda.set_per_process_memory_fraction(
        5.25 * 2**30 / torch.cuda.get_device_properties(0).total_memory
    )
    torch.backends.cuda.matmul.allow_tf32 = False
    results = dict(
        seeds=SEEDS,
        device=torch.cuda.get_device_name(),
        python=platform.python_version(),
        torch=torch.__version__,
        cuda=torch.version.cuda,
        transformers=transformers.__version__,
        pyarrow=pyarrow.__version__,
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    )
    mon.phase = "K1"
    results["qwen"] = language_tasks()
    print("Qwen complete", flush=True)
    gc.collect()
    torch.cuda.empty_cache()
    for name, hidden in [("linear", False), ("mlp", True)]:
        results[name] = [synthetic(seed, hidden) for seed in SEEDS]
    mon.phase = "K2"
    results["curl"] = [curl_probe(seed) for seed in SEEDS]
    for name, attention in [("square", False), ("attention", True)]:
        results[name] = [rollout(seed, attention) for seed in SEEDS]
    print("Rollout complete", flush=True)
    mon.phase = "K3"
    parts, results["corpus"] = corpus()
    results["decoder"] = [pretrain(seed, parts) for seed in SEEDS]
    return results


def main():
    out = Path(sys.argv[1])
    mon = Monitor()
    try:
        result = run(out, mon)
        gc.collect()
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        result["peak_allocated_bytes"] = torch.cuda.max_memory_allocated()
        result["peak_reserved_bytes"] = torch.cuda.max_memory_reserved()
        result["allocated_exit_bytes"] = torch.cuda.memory_allocated()
        if result["allocated_exit_bytes"] or result["peak_reserved_bytes"] >= LIMIT:
            raise RuntimeError("CUDA memory checks failed")
    finally:
        telemetry = mon.finish(out)
    result["nvml"] = telemetry
    save(out / "measurements.json", result)
    print("Exit allocation", result["allocated_exit_bytes"], telemetry)


if __name__ == "__main__":
    main()
