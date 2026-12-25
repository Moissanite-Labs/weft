"""Re-run the L6 experiment on an idle RTX 3080 Laptop GPU."""
import argparse
import gc
import json
import math
import os
from pathlib import Path
from statistics import mean
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import torch
from torch.nn import functional as F

import benchmark_protocol as stage
from benchmark_protocol import require
from crystalspinor_l6_split import CrystalSpinorL6, SplitBlock, track_e
from benchmark_metrics import summarize, stats

REFERENCE = HERE / "L6_SPLIT_VERDICT.json"
MODES = ("q115_nearest", "q115_truncate", "feedback", "w8a8")


def preflight(dataset_dir):
    reference = json.loads(REFERENCE.read_text())
    stream, calibration, held, dataset = stage.corpus(dataset_dir)
    require(dataset == reference["dataset"], "WikiText-2 bytes differ from the recorded corpus")
    require(tuple(reference["seeds"]) == stage.SEEDS and reference["batch"] == stage.BATCH == 32
            and reference["micro"] == stage.MICRO == 32
            and reference["train_steps"] == stage.TRAIN_STEPS == 1200, "schedule mismatch")
    return reference, stream, calibration, held, dataset


def lambda_init(device, calibration):
    results = {}
    for seed in stage.SEEDS:
        torch.random.default_generator.manual_seed(seed)
        net = CrystalSpinorL6().to(device).eval()
        ids = stage.probe_ids("T1", seed, calibration, device, True)
        value = stage.recovery(net, ids, {})
        require(value is not None and value < -.25, f"step-0 lambda {value} at {seed}")
        results[str(seed)] = value
    return results


@torch.inference_mode()
def channel_rates(net, ids):
    # Same full-workspace kick as Stage 2B. Restrict the two norms to the
    # corresponding halves. There are no inter-channel recurrent projections.
    gains = []
    for x in ids.split(16384//ids.shape[1]):
        state = anchor = net.embed(x)
        for _ in range(4):
            state = net.refine(state, anchor)
        spin = state.unflatten(-1, (-1, 3))
        v = torch.arange(spin.numel(), device=spin.device, dtype=spin.dtype).reshape_as(spin)
        v = (.732*v).sin()
        tangent = F.normalize(v - (v*spin).sum(-1, keepdim=True)*spin, dim=-1)
        kicked = (math.cos(.01)*spin + math.sin(.01)*tangent).flatten(-2)
        def norms(diff):
            return torch.stack([torch.linalg.vector_norm(z) for z in (diff, *diff.chunk(2, -1))])
        start = norms(state-kicked)
        for _ in range(4):
            state, kicked = net.refine(torch.cat((state, kicked)), torch.cat((anchor, anchor))).chunk(2)
        gains.append((norms(state-kicked)/start).double().clamp_min(1e-30).square())
    result = torch.stack(gains).mean(0).log()/8
    require(result.isfinite().all(), "nonfinite kick")
    return dict(zip(("total", "A", "B"), result.tolist()))


@torch.inference_mode()
def evaluate(weights, row, held, device):
    net = CrystalSpinorL6()
    net.load_state_dict(weights)
    net.to(device).eval()
    row["max_tap_l1"] = max(b.taps(c).abs().sum(-1).max().item() for b in net.blocks
                            for c in (b.local, b.ewald_k_conv, b.ewald_qv_conv))
    row["max_gate"] = max((.35*b.mix_gate.sigmoid()).max().item() for b in net.blocks)
    require(row["max_tap_l1"] <= 1 and row["max_gate"] <= .35, "invalid learned gate or taps")
    row["clock_exit_error"] = max((r.mT@r-torch.eye(3, device=device)).abs().max().item()
                                  for b in net.blocks for r in [b.clock_exit.rotation_matrix()])
    require(row["clock_exit_error"] < 1e-5, "clock exit lost isometry")
    # L6 follows the L2/L4 precision matrix (FP32 controls, single-needle precision).
    stage.evaluate(net, row, held, device)
    row["channel_lambda_L"] = {}
    for task in stage.TASKS:
        ids = stage.probe_ids(task, row["seed"], held, device, False)
        rates = channel_rates(net, ids)
        require(abs(rates["total"]-row["lambda_L"][task]) < 1e-5, "kick reduction mismatch")
        row["channel_lambda_L"][task] = rates
    summarize(row)
    for channel in ("A", "B"):
        row["metrics"]["lambda_"+channel] = mean(r[channel] for r in row["channel_lambda_L"].values())


def release_compiler():
    """After the last use of compiled code, drop its constant tensor references."""
    from torch._inductor.codecache import PyCodeCache
    from torch._inductor.utils import clear_caches
    torch.cuda.synchronize()
    gc.collect()
    before = torch.cuda.memory_allocated()
    torch.compiler.reset()
    gc.collect()
    after_reset = torch.cuda.memory_allocated()
    released = []
    # cache_clear alone leaves generated modules registered in sys.modules.
    for module in tuple(PyCodeCache.modules):
        for key, value in tuple(vars(module).items()):
            if isinstance(value, torch.Tensor) and value.is_cuda:
                released.append(dict(module=module.__name__, name=key, shape=list(value.shape),
                                     bytes=value.numel()*value.element_size()))
                delattr(module, key)
        if sys.modules.get(module.__name__) is module:
            sys.modules.pop(module.__name__)
    PyCodeCache.cache_clear()
    clear_caches()
    torch.clear_autocast_cache()
    stage.clear()
    return dict(before_reset=before, after_reset=after_reset, constants=released)


def campaign(device, data, sampler, inputs, output):
    ref, stream, calibration, held, dataset = inputs
    recorded_cpu = ref["cpu"]["-I -B"]["lambda_init"]
    data.update(dataset=dataset, parameters={"L6": ref["parameters"]["L6"]},
                seeds=stage.SEEDS, arms=["L6"], batch=stage.BATCH, micro=stage.MICRO, train_length=256,
                train_steps=stage.TRAIN_STEPS, runs=[], lambda_init=lambda_init(device, calibration),
                track_e=track_e(device))
    data["lambda_cpu_max_gap"] = max(abs(v-recorded_cpu[k]) for k,v in data["lambda_init"].items())
    require(data["lambda_cpu_max_gap"] < 1e-3, "step-0 kick mismatch")
    print("GPU step 0", data["lambda_init"], "E0 through E5 passed", flush=True)
    stage.save(data, output)
    weights = {}
    glue = {k: torch.compile(getattr(SplitBlock,k), dynamic=False, fullgraph=True)
            for k in ("factors", "bank_inputs", "mix")}
    glue["convolve"] = torch.compile(stage.local_training, dynamic=False, fullgraph=True)
    for seed in stage.SEEDS:
        batches, digest = stage.training_batches(seed, stream)
        reference_hashes = {r["training_sha256"] for r in ref["runs"] if r["seed"] == seed}
        require(reference_hashes == {digest}, f"batch mismatch {seed}")
        print("matched batch digest", seed, digest, flush=True)
        weights[seed], row = stage.train(CrystalSpinorL6, "L6", seed, batches, digest, device, glue, sampler)
        del batches
        data["runs"].append(row)
        stage.save(data, output)
        print("trained", seed, row["steps"], round(row["tokens_per_s"]), "tok/s", flush=True)
    del glue
    stage.clear()
    # Scope the arithmetic fusions so no compiled wrapper outlives evaluation.
    torch._dynamo.config.recompile_limit = 32
    with patch.object(SplitBlock, "convolve", torch.compile(stage.local_training, dynamic=True, fullgraph=True)):
        for row in data["runs"]:
            evaluate(weights.pop(row["seed"]), row, held, device)
            stage.save(data, output)
            print("evaluated", row["seed"], row["metrics"], row["saturations"], row["nonfinite"], flush=True)
    data["compiler_cleanup"] = release_compiler()
    print("compiler cleanup", data["compiler_cleanup"], flush=True)


def finalize(d, ref, output):
    rows = d["runs"]
    require([r["seed"] for r in rows] == list(stage.SEEDS) and d["worker_complete"], "incomplete")
    for row in rows:
        require(row["updates"] == len(row["gradient_norms"]) == 1200 and row["tokens"] == 9830400 and
                all(len(row["losses"][t]) == row["steps"][t] == 400 for t in stage.TASKS), "training counts")
        require(set(row["eval"]) == {"fp32", *MODES}, "incomplete precision audit")
        for mode, e in row["eval"].items():
            cases = {"T1":{"256","1024"}, "T2":{"recall_1"}, "T3":{"id","ood"}}
            if mode == "fp32":
                cases["T2"].update(("permutation", "decoy_1", "recall_4", "recall_8"))
            if mode in MODES[:3]:
                require({"ewald_q411", "pcs_store", "pcs_initial", "linear_input", "linear_weight",
                         "linear_output", "sphere_workspace","live_stick","r_stick"} <= e["audit"].keys(),
                        "incomplete stores")
            for task, names in cases.items():
                require(set(e[task]) == names, "missing case")
                for case, depths in e[task].items():
                    require(set(depths) == ({"1","4","8","12"} if task=="T3" else {"4"}), "wrong depths")
                    require(all(v["n"] == (256*int(case) if task=="T1" else 256)
                                for v in depths.values()), "wrong sample count")
    d["campaign_tokens"] = sum(r["tokens"] for r in rows)
    d["total_updates"] = sum(r["updates"] for r in rows)
    d["campaign_wh"] = d["telemetry"]["joules"]/3600
    d["train_wh"] = sum(r["energy_wh_run"] for r in rows)
    d["track_gates"] = {name:"PASS" if val["passed"] else "FAIL" for name,val in d["track_e"].items()}
    d["total_stores"] = {k:sum(s[k] for r in rows for s in r["stores"].values())
                         for k in ("values","saturation","nonfinite")}
    d["live_stick"] = {}
    for mode in MODES[:3]:
        counts = {k:sum(r["eval"][mode]["audit"]["live_stick"][k] for r in rows)
                  for k in ("stuck","eligible")}
        d["live_stick"][mode] = dict(**counts, fraction=counts["stuck"]/counts["eligible"])
    scalar = [r["eval"]["q115_nearest"]["audit"]["r_stick"] for r in rows]
    d["scalar_null"] = {k:sum(x[k] for x in scalar) for k in scalar[0]}
    summary = d["summary"] = {arm: values for arm, values in ref["summary"].items() if arm != "L6"}
    result = summary["L6"] = {key: stats([row["metrics"][key] for row in rows])
                              for key in rows[0]["metrics"]}
    result.update(max_grad_norm=max(max(row["gradient_norms"]) for row in rows),
                  nonfinite=sum(row["nonfinite"] for row in rows),
                  oor=sum(row["saturations"] for row in rows))
    for mode, metrics in rows[0]["degradation"].items():
        result[mode] = {key: stats([row["degradation"][mode][key] for row in rows])
                        for key in metrics}
    tests = d["target_differences_pp"] = {}
    for arm, key in (("L4","recall_minus_perm"), ("L2","ood_4")):
        tests[key] = 100*(summary["L6"][key]["mean"]-summary[arm][key]["mean"])
    d["joint_recovery"] = min(tests.values()) >= 0.
    d["nvml_delta_mib"] = d["post_exit_gpu"]["used_mib"] - d["initial_gpu"]["used_mib"]
    require(d["teardown_verified"] and d["telemetry"]["samples"] > 1, "cleanup or power failure")
    d["verdict"] = "BOTH TARGETS MET" if d["joint_recovery"] else "JOINT TARGET MISSED"
    if summary["L6"]["nonfinite"] or summary["L6"]["oor"]:
        d["status"] = "AUDIT FAILED"
    stage.save(d, output)
    print(d["status"], d["verdict"], tests, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="New JSON result file")
    parser.add_argument("--check-data", action="store_true", help="Check corpus and batches on CPU")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.check_data and (not args.output or args.output.suffix != ".json"):
        parser.error("training requires --output with a .json suffix")
    inputs = preflight(args.dataset_dir)
    ref, stream, _, _, _ = inputs
    if args.check_data:
        for row in ref["runs"]:
            batches, digest = stage.training_batches(row["seed"], stream)
            del batches
            require(digest == row["training_sha256"], f"batch mismatch {row['seed']}")
            print(f"Seed {row['seed']}: 1,200 updates match the archived training digest")
        return
    output = args.output.resolve()
    require(output != REFERENCE, "The archived verdict is read-only")
    require(args.worker or not output.exists(), "Choose a new result file")

    def run(device, data, sampler):
        campaign(device, data, sampler, inputs, output)

    payload = stage.guarded(__file__, output, run, 875, args.worker)
    if not args.worker:
        finalize(payload, ref, output)


if __name__ == "__main__":
    main()
