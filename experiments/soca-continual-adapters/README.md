# SOCA + Viterbi Continual Adapters: Controlled GPU Experiments

Two controlled continual-learning experiments on an RTX 3080 Laptop (8 GiB) testing whether Schur-orthogonal continual adapters (SOCA) reduce forgetting when a model learns tasks in sequence. Both tracks are reported with exact numbers. Track A (tiny random model) fails its gates. Track B (pretrained Qwen2.5-0.5B) passes the forgetting and interference gates by wide margins but fails the plasticity gate, so its preregistered verdict is also FAIL.

## What this is

When a model learns task B after task A, the new weights shift the activations task A depended on, and task A performance collapses. SOCA tries to prevent this without replaying old data: after each task, every layer stores a low-rank sketch of the activations that task used, and new LoRA adapters are projected, inside the forward pass, into the subspace orthogonal to those sketches. A Viterbi dynamic program then decides how to spread a fixed rank budget across layers. This repo contains the exact-rational certificate for the method (`verify_soca_exact_q.py`, 47/47 checks) and the two GPU benchmarks (`gpu_bench_soca_continual.py`).

## Track A: tiny randomly initialized transformer (negative result)

A 3-layer, width-48 transformer with random weights learns four synthetic tasks in sequence (mod-affine, xor-shift, Dyck-state, Cayley-walk), 220 steps per task, 5 seeds (17, 29, 43, 71, 101). All arms train the same number of adapter parameters (mean rank 8).

| Arm | Forgetting (mean pos) | Final avg loss | Final-task gain | Curvature cosine |
|---|---:|---:|---:|---:|
| seq_lora | 5.0006 +/- 0.2841 | 5.4296 +/- 0.2202 | 6.9818 +/- 0.2887 | 0.0393 +/- 0.0131 |
| rand_subspace_lora | 4.8944 +/- 0.3524 | 5.5109 +/- 0.1682 | 6.6554 +/- 0.1615 | 0.0384 +/- 0.0137 |
| soca_viterbi | 4.0635 +/- 0.6516 | 5.0987 +/- 0.3415 | 6.5626 +/- 0.0828 | 0.0001 +/- 0.0001 |
| soca_uniform | 4.4568 +/- 0.6217 | 5.3163 +/- 0.3591 | 6.5759 +/- 0.0890 | 0.0003 +/- 0.0001 |
| soca_tail_max | 4.1710 +/- 0.8498 | 5.2105 +/- 0.4866 | 6.4431 +/- 0.2347 | 0.0002 +/- 0.0001 |
| ewc_0.05 | 4.8419 +/- 0.2807 | 5.0051 +/- 0.2423 | 7.9033 +/- 0.4432 | 0.0679 +/- 0.0247 |
| ewc_0.5 | 4.7179 +/- 0.4587 | 4.7934 +/- 0.2635 | 8.2341 +/- 0.0803 | 0.0590 +/- 0.0093 |
| ewc_50 | 3.4436 +/- 0.4170 | 4.6577 +/- 0.2340 | 6.4606 +/- 0.0838 | 0.0394 +/- 0.0231 |
| ewc_5 (selected) | 4.3378 +/- 0.4379 | 4.6563 +/- 0.2457 | 7.9433 +/- 0.2740 | 0.0449 +/- 0.0143 |

Preregistered gates and outcomes:

| Gate | Requirement | Result | Verdict |
|---|---|---|---|
| Forgetting reduction vs seq_lora | >= 3x | 1.23x | FAIL |
| Paired wins vs selected EWC (final avg loss) | >= 4/5 | 0/5 | FAIL |
| Paired wins vs random subspace (final avg loss) | >= 4/5 | 5/5 | PASS |
| Plasticity retention | >= 60% of seq gain | 94.0% | PASS |

Overall verdict: FAIL. The projection did remove interference (curvature cosine fell from 0.0393 to 0.0001, about 260x), but forgetting fell only 1.23x, and the validation-selected diagonal EWC (lambda 5) beat SOCA on final average loss in all 5 paired seeds. In a tiny randomly initialized model the task activations overlap densely at high rank, so the orthogonal complement the projector preserves is small and carries little usable capacity; a plain quadratic penalty is better suited to that geometry. This is an interpretation of the measured numbers, not a proved mechanism.

## Track B: pretrained Qwen2.5-0.5B, BF16 (mixed result)

`Qwen/Qwen2.5-0.5B` (24 layers, width 896, snapshot 060db6499f32faf8b98477b0a26969ef7d8b9987) learns three real domains in sequence: NuminaMath-LEAN (Lean 4 proofs), then GSM8K math, then CPython 3.12 stdlib. 75 steps per task, batch 4 with gradient accumulation 2, lr 3e-4, 3 completed seeds (17, 29, 43). All arms train 3,096,576 adapter parameters (mean rank 8 over q, v, o, gate, up projections). EWC strength was selected by validation loss; lambda 5000 won.

| Arm | Forgetting (mean pos) | Forgetting on Lean | GSM8K backward transfer | Final Python loss | Final avg loss | Curvature cosine |
|---|---:|---:|---:|---:|---:|---:|
| seq_lora | 0.2630 +/- 0.0481 | 0.5048 +/- 0.1245 | -0.0166 +/- 0.0342 | 2.4250 +/- 0.0106 | 1.8476 +/- 0.0404 | 0.0215 +/- 0.0062 |
| rand_subspace_lora | 0.2690 +/- 0.0424 | 0.5209 +/- 0.1123 | -0.0111 +/- 0.0352 | 2.4430 +/- 0.0247 | 1.8586 +/- 0.0372 | 0.0257 +/- 0.0074 |
| soca_viterbi | 0.0061 +/- 0.0012 | 0.0122 +/- 0.0025 | +0.0210 +/- 0.0035 | 2.3862 +/- 0.0143 | 1.6591 +/- 0.0124 | 0.0003 +/- 0.0001 |
| soca_uniform | 0.0056 +/- 0.0013 | 0.0111 +/- 0.0027 | +0.0257 +/- 0.0033 | 2.3929 +/- 0.0118 | 1.6610 +/- 0.0108 | 0.0002 +/- 0.0001 |
| soca_tail_max | 0.0057 +/- 0.0013 | 0.0115 +/- 0.0026 | +0.0245 +/- 0.0064 | 2.3943 +/- 0.0148 | 1.6631 +/- 0.0114 | 0.0002 +/- 0.0001 |
| ewc_5 | 0.2628 +/- 0.0484 | 0.5016 +/- 0.1271 | -0.0149 +/- 0.0428 | 2.4235 +/- 0.0110 | 1.8461 +/- 0.0405 | 0.0214 +/- 0.0062 |
| ewc_50 | 0.2379 +/- 0.0445 | 0.4541 +/- 0.1174 | -0.0160 +/- 0.0356 | 2.4190 +/- 0.0126 | 1.8296 +/- 0.0389 | 0.0201 +/- 0.0060 |
| ewc_500 | 0.1730 +/- 0.0186 | 0.3151 +/- 0.0761 | -0.0288 +/- 0.0417 | 2.3872 +/- 0.0109 | 1.7786 +/- 0.0240 | 0.0173 +/- 0.0054 |
| ewc_5000 (selected) | 0.0782 +/- 0.0179 | 0.1563 +/- 0.0358 | +0.0228 +/- 0.0138 | 2.3300 +/- 0.0086 | 1.6916 +/- 0.0146 | 0.0168 +/- 0.0032 |

Forgetting reduction ratios vs seq_lora (mean positive forgetting): soca_viterbi 43.12x, soca_uniform 47.28x, soca_tail_max 45.82x, ewc_5 1.00x, ewc_50 1.11x, ewc_500 1.52x, ewc_5000 3.37x, rand_subspace 0.98x. soca_viterbi vs the selected ewc_5000: 12.81x. Positive GSM8K backward transfer means the GSM8K loss improved after training moved on to Python; seq_lora and all weak EWC arms show negative backward transfer (further forgetting) there.

Preregistered gates and outcomes:

| Gate | Requirement | Result | Verdict |
|---|---|---|---|
| Forgetting reduction vs seq_lora | >= 3x | 43.12x | PASS |
| Paired wins vs selected EWC (final avg loss) | 3/3 | 3/3 | PASS |
| Paired wins vs random subspace (final avg loss) | 3/3 | 3/3 | PASS |
| Plasticity retention | >= 60% of seq gain, positive denominator | undefined (seq gain -0.0776) | FAIL |

Overall verdict: FAIL. The forgetting, interference, and backward-transfer results strongly favor SOCA on this pretrained model, but the plasticity gate failed. At 75 steps per task, even seq_lora ends with a negative final-task gain (-0.0776, final Python loss above the untrained base), so the retention ratio has no positive denominator. SOCA's own final-task gain is also negative (-0.0388), and the selected ewc_5000 arm achieved the best final Python loss (2.3300 vs 2.3862) with positive gain (+0.0174). The preregistered bar was not met at this step budget; a longer per-task budget is the obvious next test, and no claim is made here beyond these runs.

## Why the two tracks disagree

On both tracks the projection collapsed curvature cosine to near zero, so the orthogonalization itself works as designed in both geometries. The difference is what that buys. In the tiny random model, forgetting barely moved (1.23x) because dense high-rank activation overlap leaves little free subspace to learn in. In the pretrained model, forgetting fell 43.1x vs seq_lora and 12.8x vs the strongest EWC, with positive backward transfer on GSM8K, consistent with pretrained activations occupying a structured low-rank tangent space where an orthogonal adapter can learn without touching prior-task directions. This contrast is an interpretation of two small-scale benchmarks, not an established law; both tracks fail their overall preregistered verdict.

## Exact-rational certificate

`verify_soca_exact_q.py` checks the method's core identities in exact rational arithmetic (stdlib only, zero floats): zero-drift projection, the Woodbury-Schur duality, the AM-GM drift ceiling with tightness witness, the AdamW gradient-projection leakage counterwitness vs forward reparameterization, the three-term multi-layer cascade decomposition, global optimality of the Viterbi rank allocator over all 4^6 = 4,096 schedules, and 5 planted-fault negative controls. Result: 47/47 checks PASS. All three invocation modes (`-I -B`, `-I -O -B`, `-I -B -W error`) exit 0 with zero stderr bytes and bit-identical stdout, SHA-256 `74fcc8ec56202923e1c73254e0a264837d57162a59834f773e3b683256793678` (receipts in `receipts/r4_mode*.out`).

## NVML telemetry

Sensor estimates from NVML, sampled about every 50 ms and integrated by trapezoids without idle subtraction. They exclude CPU and system energy.

| Track | Samples | Wall time | Avg power | Energy | Peak allocated | Exit allocated |
|---|---:|---:|---:|---:|---:|---:|
| A | 14,953 | 755.2 s | 64.22 W | 48,499.9 J (13.47 Wh) | 198.0 MiB | 0 bytes |
| B | 60,000 | 3,049.6 s | 77.89 W | 237,542.1 J (65.98 Wh) | 4,110.2 MiB | 0 bytes |

Full traces: `receipts/soca_A_gpu_nvml.csv`, `receipts/soca_B_gpu_nvml.csv`. Their SHA-256 values are recorded inside `RESULTS.json` under `telemetry.sha256` and match the shipped files.

## Reproduction

Requirements: Python 3.12+, PyTorch with CUDA, an NVIDIA GPU, NVML. Track B additionally needs the `Qwen/Qwen2.5-0.5B` snapshot and the three datasets available offline.

```bash
cd experiments/soca-continual-adapters
python3 -I -B verify_soca_exact_q.py        # exact-rational certificate, CPU only
python3 gpu_bench_soca_continual.py --track A
python3 gpu_bench_soca_continual.py --track B --include-ablations
```

Verify file integrity:

```bash
sha256sum -c SHA256SUMS
```

## Files

| File | What it is |
|---|---|
| `verify_soca_exact_q.py` | Exact-rational certificate, 47/47 checks, CPU only |
| `gpu_bench_soca_continual.py` | Two-track GPU benchmark (its SHA-256 matches `script_sha256` in `RESULTS.json`) |
| `SOCA_THEORY.md` | First-principles and exact-operator theory document |
| `RESULTS.json` | Full per-seed verdict output from the recorded runs |
| `SUMMARY.json` | Parsed multi-seed mean +/- sd tables, gates, and telemetry |
| `receipts/` | NVML power traces and the three exact-Q receipt outputs |
| `SHA256SUMS` | SHA-256 checksums for all files |

## Scope and limitations

Track A used a randomly initialized 3-layer width-48 transformer on four synthetic tasks, 5 seeds. Track B used Qwen2.5-0.5B on three domains, 3 completed seeds, 75 steps per task. Both tracks fail their overall preregistered verdicts: Track A on forgetting reduction and the EWC comparison, Track B on plasticity retention. The Track B forgetting and interference numbers are large but come from a short budget on one 0.5B model; they do not establish the method at larger scale or longer schedules. The mechanism explanations offered above are interpretations of these runs, not proved claims.
