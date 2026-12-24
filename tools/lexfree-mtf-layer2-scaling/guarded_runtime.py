"""Shared guarded GPU runtime. All timestamps use one monotonic clock."""

import ctypes as ct
import gc
import hashlib
import itertools
import json
import os
import sys
import threading
import time
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parent
VERDICT = ROOT / "STAGE1_VERDICT.json"
REG = ROOT / "PROTOCOL.md"
PEAK_MIB_CAP = 6144


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write(data):
    tmp = VERDICT.with_suffix(".tmp")
    with tmp.open("w") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(VERDICT)
    os.chmod(VERDICT, 0o600)
    fd = os.open(ROOT, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Meter:
    """Direct NVML C API, milliwatts, trapezoids over measured sample intervals."""

    def __init__(self):
        self.lib = ct.CDLL("libnvidia-ml.so.1")
        self.dev = ct.c_void_p()
        check(self.lib.nvmlInit_v2() == 0, "NVML init")
        uuid = str(torch.cuda.get_device_properties(0).uuid)
        if not uuid.startswith("GPU-"):
            uuid = "GPU-" + uuid
        check(
            self.lib.nvmlDeviceGetHandleByUUID(uuid.encode(), ct.byref(self.dev)) == 0,
            "GPU UUID",
        )
        self.samples = []
        self.done = threading.Event()
        self.worker = threading.Thread(target=self.poll, daemon=True)

    def sample(self):
        mw = ct.c_uint()
        mem = (ct.c_ulonglong * 3)()
        check(
            self.lib.nvmlDeviceGetPowerUsage(self.dev, ct.byref(mw)) == 0, "NVML watts"
        )
        check(
            self.lib.nvmlDeviceGetMemoryInfo(self.dev, ct.byref(mem)) == 0,
            "NVML memory",
        )
        self.samples.append((time.perf_counter_ns(), mw.value, mem[2]))

    def poll(self):
        try:
            while not self.done.wait(0.05):
                self.sample()
                check(self.samples[-1][2] < 6656 * 2**20, "device cap")
        except Exception:  # noqa: BLE001 (fail closed on any meter error)
            os._exit(70)

    def start(self):
        torch.cuda.synchronize()
        self.sample()
        self.worker.start()

    def finish(self, key, tokens, steps):
        torch.cuda.synchronize()
        self.done.set()
        self.worker.join()
        self.sample()
        self.lib.nvmlShutdown()
        s = self.samples
        check(len(s) >= 3 and min(w for _, w, _ in s) > 0, "missing power")
        path = ROOT / (key + "_nvml.csv")
        path.write_text(
            "ns,mW,device_used_bytes\n"
            + "".join(f"{ns},{mw},{used}\n" for ns, mw, used in s)
        )
        os.chmod(path, 0o600)
        sec = (s[-1][0] - s[0][0]) * 1e-9
        j = sum((b[0] - a[0]) * (a[1] + b[1]) for a, b in itertools.pairwise(s)) * 5e-13
        peak = max(x[2] for x in s) / 2**20
        return {
            "wall_seconds": sec,
            "wall_ms_per_step": sec * 1000 / steps,
            "nvml_avg_power_w": j / sec,
            "energy_j_per_tok": j / tokens,
            "energy_tok_per_j": tokens / j,
            "energy_wh_run": j / 3600,
            "energy_j": j,
            "tokens": tokens,
            "steps": steps,
            "samples": len(s),
            "sampled_device_peak_mib": peak,
            "trace": str(path.relative_to(ROOT)),
            "sha256": sha(path),
        }


def execute(key, experiment):
    check(os.getenv("ALETHEIA_RESOURCE_GUARD_ACTIVE") == "1", "use run_guarded.sh")
    check(
        os.getenv("PYTORCH_CUDA_ALLOC_CONF") == "expandable_segments:True", "allocator"
    )
    torch.set_num_threads(2)
    check("3080" in torch.cuda.get_device_name(), "GPU identity")
    torch.cuda.set_per_process_memory_fraction(0.68)
    torch.cuda.reset_peak_memory_stats()
    prereg = sha(REG)
    check(
        prereg == "35aa1dbc93fbf8d0d48a4398c1e229eb6476bfacff77c33838497fe9b8568339",
        "registration changed",
    )
    row = doc = {
        "status": "running",
        "prereg_sha256": prereg,
        "runtime_sha256": sha(Path(__file__)),
        "script_sha256": sha(Path(sys.argv[0])),
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "device": torch.cuda.get_device_name(),
        "started_utc": time.strftime("%FT%TZ", time.gmtime()),
        "guard_active": True,
        "runs": [],
    }
    write(doc)
    meter = Meter()
    meter.start()
    experiment(row, lambda: write(doc))
    measured = [r for r in row["runs"] if "initial" not in row or r["corpus"] == "wiki"]
    row["telemetry"] = meter.finish(
        key,
        sum(r["train_tokens"] for r in measured),
        sum(r["steps"] for r in measured),
    )
    row["peak_allocated_mib"] = torch.cuda.max_memory_allocated() / 2**20
    row["peak_reserved_mib"] = torch.cuda.max_memory_reserved() / 2**20
    row["status"] = "flushed_before_teardown"
    write(doc)
    gc.collect()
    torch.cuda.empty_cache()
    torch.cuda.synchronize()
    row["exit_allocated_bytes"] = torch.cuda.memory_allocated()
    ok = (
        row["exit_allocated_bytes"] == 0
        and max(row["peak_reserved_mib"], row["telemetry"]["sampled_device_peak_mib"])
        < PEAK_MIB_CAP
    )
    row["status"] = "complete" if ok else "resource_failure"
    write(doc)
    print(key, row["verdict"], row["status"], row["telemetry"], flush=True)
    check(ok, "resource guard postcondition")
