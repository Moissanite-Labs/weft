"""Secondary controls for contraction and comparisons at identical gradients."""

import gc
import hashlib
import math
import sys
from pathlib import Path
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark as bench
from benchmark import torch, F, BF


def control(seed, attention):
    # Independent replay of the bare trajectory with and without the cap.
    torch.manual_seed(seed)
    n = 32
    i = bench.eye(n)
    q = torch.linalg.qr(bench.rand(n, n)).Q
    s = (q * torch.linspace(0.14, 0.55, n, device="cuda")) @ q.T
    k = bench.skew(bench.rand(n, n))
    target = i - 0.5 * (s + 0.6 * k / torch.linalg.matrix_norm(k, 2))
    train, test = (
        bench.rand(6, 3, n) / math.sqrt(n),
        bench.rand(32, 3, n) / math.sqrt(n),
    )

    def predict(x, w, count):
        x, w = x.to(BF), w.to(BF)
        for _ in range(count):
            if attention:
                x = ((x @ x.mT) * 4).softmax(-1) @ x
            x = x @ w.T
            yield x.float()

    labels = [y + 0.05 * bench.rand(*y.shape) for y in predict(train, target, 4)]
    reference = list(predict(test, target, 48))

    def error(pred):
        return {
            f"mse{t}": F.mse_loss(pred[t - 1], reference[t - 1]).item() for t in (4, 48)
        }

    rows = {"zero": error([torch.zeros_like(test)] * 48)}
    for name in ["muon_bare", "muon_capped", "g5_capped"]:
        w = 0.825 * i
        m = torch.zeros_like(w)
        for _ in range(150):
            w.requires_grad_()
            loss = (
                sum(F.mse_loss(y, t) for y, t in zip(predict(train, w, 4), labels)) / 4
            )
            (g,) = torch.autograd.grad(loss, w)
            m.lerp_(g, 0.1)
            w = w.detach() - 0.025 * bench.polar(
                m, "MMMMG" if name == "g5_capped" else "MMMMM"
            )
            if name != "muon_bare":
                w = w / (torch.linalg.matrix_norm(w, 2) / 0.99).clamp_min(1)
        rows[name] = error(list(predict(test, w, 48)))
    return rows


def replay(seed, parts):
    baseline, groups = bench.decoder_run(seed, "5M", *parts)
    rows = {}
    for arm, schedule in bench.POLISH.items():
        sv = [
            torch.linalg.svdvals(bench.polar(m, schedule))
            for group in groups
            for m in group
        ]
        rows[arm] = dict(
            spread=mean(float(x.max() - x.min()) for x in sv),
            avg_min=mean(float(x.min()) for x in sv),
            avg_max=mean(float(x.max()) for x in sv),
        )
    return dict(val_bpb=baseline["val_bpb"], paired=rows)


def measure(mon):
    if (
        "RTX 3080" not in torch.cuda.get_device_name()
        or not torch.cuda.is_bf16_supported()
    ):
        raise RuntimeError("Expected a BF16-capable RTX 3080")
    torch.cuda.set_per_process_memory_fraction(
        5.25 * 2**30 / torch.cuda.get_device_properties(0).total_memory
    )
    torch.backends.cuda.matmul.allow_tf32 = False
    result = dict(
        seeds=bench.SEEDS,
        device=torch.cuda.get_device_name(),
        source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        benchmark_sha256=hashlib.sha256(Path(bench.__file__).read_bytes()).hexdigest(),
    )
    mon.phase = "K2"
    for name, attention in [("square", False), ("attention", True)]:
        result[name] = [control(seed, attention) for seed in bench.SEEDS]
    mon.phase = "K3"
    parts, _ = bench.corpus()
    result["decoder"] = [replay(seed, parts) for seed in bench.SEEDS]
    return result


def main():
    out = Path(sys.argv[1])
    mon = bench.Monitor()
    try:
        data = measure(mon)
        gc.collect()
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
        data["allocated_exit_bytes"] = torch.cuda.memory_allocated()
        data["peak_reserved_bytes"] = torch.cuda.max_memory_reserved()
        if data["allocated_exit_bytes"] or data["peak_reserved_bytes"] >= bench.LIMIT:
            raise RuntimeError("CUDA memory checks failed")
    finally:
        telemetry = mon.finish(out)
    data["nvml"] = telemetry
    bench.save(out / "controls.json", data)
    print("Exit allocation", data["allocated_exit_bytes"], telemetry)


if __name__ == "__main__":
    main()
