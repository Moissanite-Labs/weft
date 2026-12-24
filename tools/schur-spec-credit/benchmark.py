"""Offline Qwen experiment. Use run_guarded.sh, in an empty output directory."""

import ctypes as ct
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import sysconfig
import threading
import time

import pyarrow.parquet as pq
import torch
import transformers

HUB = Path(os.getenv("HF_HUB_CACHE", Path.home() / ".cache/huggingface/hub"))
REV = "060db6499f32faf8b98477b0a26969ef7d8b9987"
MODEL = HUB / "models--Qwen--Qwen2.5-0.5B/snapshots" / REV
LIMIT = 6656


def save(path, data):
    tmp = Path(str(path) + ".tmp")
    with tmp.open("w") as f:
        json.dump(data, f, sort_keys=True, allow_nan=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


class Meter(threading.Thread):
    """Physical board 0, gross energy over the complete job including setup."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.rows = []
        self.lib = ct.CDLL("libnvidia-ml.so.1")
        self.dev = ct.c_void_p()
        self.call("nvmlInit_v2")
        self.call("nvmlDeviceGetHandleByIndex_v2", 0, ct.byref(self.dev))
        self.error = None

    def call(self, name, *args):
        rc = getattr(self.lib, name)(*args)
        if rc:
            raise RuntimeError((name, rc))

    def sample(self):
        power = ct.c_uint()
        memory = (ct.c_ulonglong * 3)()
        self.call("nvmlDeviceGetPowerUsage", self.dev, ct.byref(power))
        self.call("nvmlDeviceGetMemoryInfo", self.dev, ct.byref(memory))
        self.rows.append((time.monotonic(), power.value / 1000, memory[2] / 2**20))
        if memory[2] >= LIMIT * 2**20:
            os._exit(70)

    def run(self):
        try:
            while not self.stop.wait(0.05):
                self.sample()
        except Exception as exc:
            self.error = exc

    def finish(self, tokens):
        self.stop.set()
        self.join()
        if self.error:
            raise self.error
        self.sample()
        self.call("nvmlShutdown")
        seconds = self.rows[-1][0] - self.rows[0][0]
        energy = sum(
            (b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in zip(self.rows, self.rows[1:])
        )
        return dict(
            samples=len(self.rows),
            wall_seconds=seconds,
            nvml_avg_power_w=energy / seconds,
            energy_j=energy,
            energy_j_per_tok=energy / tokens,
            energy_wh_run=energy / 3600,
            evaluated_tokens=tokens,
            sampled_peak_mib=max(x[2] for x in self.rows),
            peak_allocated_mib=torch.cuda.max_memory_allocated() / 2**20,
            peak_reserved_mib=torch.cuda.max_memory_reserved() / 2**20,
            exit_allocated_bytes=torch.cuda.memory_allocated(),
        )


def prompts(tokenizer):
    gsm = (
        HUB
        / "datasets--openai--gsm8k/snapshots/740312add88f781978c0658806c59bc2815b9866/main"
    )
    lean = (
        HUB
        / "datasets--project-numina--NuminaMath-LEAN/snapshots/51fa67f1f647ae1ecd81eef9f19306aa8a7b3a94/data"
    )

    def column(path, key):
        return (
            next(pq.ParquetFile(path).iter_batches(1024, columns=[key]))
            .column(0)
            .to_pylist()
        )

    def get(texts, n):
        rows = []
        for s in texts:
            if not s:
                continue
            ids = tokenizer.encode(s, add_special_tokens=False)
            if len(ids) >= 64 and ids[-64:] not in rows:
                rows.append(ids[-64:])
            if len(rows) == n:
                return torch.tensor(rows)
        raise ValueError("too few distinct prompts")

    def code():
        for f in sorted(Path(sysconfig.get_path("stdlib")).glob("*.py")):
            for line in f.read_text(encoding="utf8", errors="replace").split("\ndef ")[
                1:2
            ]:
                yield "def " + line[:500]

    math_rows = get(column(gsm / "test-00000-of-00001.parquet", "question"), 128)
    python_rows = get(code(), 64)
    lean_rows = get(
        column(lean / "train-00000-of-00001.parquet", "formal_statement"), 64
    )
    cal = torch.cat([math_rows[:64], python_rows[:32], lean_rows[:32]])
    test = torch.cat([math_rows[64:], python_rows[32:], lean_rows[32:]])
    if len(torch.cat([cal, test]).unique(dim=0)) != 256:
        raise ValueError("overlapping prompts")
    return cal, test


def decode(model, cal, test):
    def logits(x):
        return model.lm_head(
            model.model(x, use_cache=False).last_hidden_state[:, -1]
        ).double()

    def scalar(x):
        return torch.cat([logits(row) for row in x.split(1)])

    def append(x, ids):
        return torch.cat((x, ids[:, None]), 1)

    x = cal[:8]
    eps = 0.0
    for _ in range(64):
        s = scalar(x)
        eps = max(eps, (logits(x) - s).abs().max().item())
        x = append(x, s.argmax(1))
    print("calibrated", eps)
    rows, groups = [], []
    for block in test[:64].split(8):
        reference = raw = guarded = block
        for _ in range(256):
            s = scalar(reference)
            z = logits(guarded)
            u = z if torch.equal(raw, guarded) else logits(raw)
            matched = s if torch.equal(reference, guarded) else scalar(guarded)
            diff = z - matched
            delta = diff.abs().amax(1)
            spread = diff.amax(1) - diff.amin(1)
            tv = (z.softmax(1) - matched.softmax(1)).abs().sum(1) / 2
            first, second = z.topk(2, dim=1).values.unbind(1)
            replay = first - second <= 2 * eps
            choice = z.argmax(1)
            missed = (~replay) & (choice != matched.argmax(1))
            # The instrumented scalar oracle already computed these exact rows.
            choice[replay] = matched[replay].argmax(1)
            rows.append(torch.stack([delta, tv, spread, replay, missed], 1).cpu())
            reference = append(reference, s.argmax(1))
            guarded = append(guarded, choice)
            raw = append(raw, u.argmax(1))
        groups.append(
            dict(
                raw=int((raw == reference).all(1).sum()),
                guarded=int((guarded == reference).all(1).sum()),
            )
        )
        print(len(groups), groups[-1])
    d, t, span, r, m = torch.cat(rows).unbind(1)
    if not torch.isfinite(torch.cat(rows)).all():
        raise ValueError("nonfinite logits")
    passed = int((t <= torch.tanh(d / 2) + 1e-12).sum())
    tight = int(((1 + t) ** 2 <= span.exp() * (1 - t) ** 2 + 1e-12).sum())
    identity = sum(b["guarded"] for b in groups)
    return dict(
        groups=groups,
        tokens=len(t),
        calibrated_eps=eps,
        max_eps=float(d.max()),
        exceeded=int((d > eps).sum()),
        raw_identity=sum(b["raw"] for b in groups),
        guarded_identity=identity,
        replay_count=int(r.sum()),
        replay_rate=float(r.mean()),
        misses=int(m.sum()),
        max_tv=float(t.max()),
        tv_pass=passed,
        max_tv_excess=float((t - torch.tanh(d / 2)).max()),
        spread_pass=tight,
        calibrated_tv_pass=int((t <= math.tanh(eps / 2) + 1e-12).sum()),
        K4=identity == 64 and float(r.mean()) < 0.03 and not m.any().item(),
        K5=passed == tight == len(t),
    )


@torch.inference_mode()
def run(part):
    tokenizer = transformers.AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    cal, test = prompts(tokenizer)
    model = (
        transformers.AutoModelForCausalLM.from_pretrained(
            MODEL,
            dtype=torch.float16 if part == "fp16" else torch.bfloat16,
            local_files_only=True,
            attn_implementation="sdpa",
        )
        .eval()
        .cuda()
    )
    if part == "splice":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from splice import evaluate

        result = evaluate(model, cal.cuda(), test.cuda())
    else:
        result = decode(model, cal.cuda(), test.cuda())
    result.update(
        revision=REV,
        torch=torch.__version__,
        transformers=transformers.__version__,
        python=sys.version.split()[0],
        gpu=torch.cuda.get_device_name(),
        prompt_sha256=hashlib.sha256(
            torch.cat([cal, test]).numpy().tobytes()
        ).hexdigest(),
    )
    return result


if __name__ == "__main__":
    (part,) = sys.argv[1:]
    if (
        part not in ("bf16", "fp16", "splice")
        or os.getenv("HF_HUB_OFFLINE") != "1"
        or os.getenv("ALETHEIA_RESOURCE_GUARD_ACTIVE") != "1"
        or os.getenv("CUDA_VISIBLE_DEVICES") != "0"
    ):
        raise SystemExit("use run_guarded.sh with bf16, fp16 or splice")
    meter = Meter()
    meter.sample()
    meter.start()
    torch.cuda.set_per_process_memory_fraction(
        5.5 * 2**30 / torch.cuda.get_device_properties(0).total_memory
    )
    torch.manual_seed(2026)
    result = run(part)
    save(part + ".json", result)
    gc.collect()
    torch.cuda.synchronize()
    torch.cuda.empty_cache()
    receipt = meter.finish(result["tokens"])
    print(receipt)
    save(part + ".nvml.json", receipt)
    if receipt["exit_allocated_bytes"] or receipt["peak_reserved_mib"] >= LIMIT:
        raise SystemExit("memory audit failed")
