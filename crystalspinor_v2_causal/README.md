# CrystalSpinor v2

CrystalSpinor v2 refines token states on a product of spheres. This CPU reference uses per-row activation scales to preserve prefix causality. A training loss penalizes changes between the final two refinements.

## Run on CPU

Use a Python environment with the `torch` package and run from the repository root.

```bash
CUDA_VISIBLE_DEVICES="" python3 -I -B crystalspinor_v2_causal/verify_crystalspinor_v2.py
```

The same command with `--exact-only` needs only the standard library. The full verifier uses one CPU thread and emits sorted JSON. It constructs its own weights and inputs.

## A3 · Prefix causality

Each activation scale is reduced over features within a single token of a single batch item. W8A8 uses symmetric signed 8-bit codes. Row Q1.15 defaults to a symmetric signed 16-bit codebook. With `power_of_two=True`, it uses a dyadic row scale and the signed endpoints `[-32768, 32767]`. Recurrent stores use fixed scales.

All position-dependent paths use a left-padded convolution, a prefix scan, or a row-local operation. Induction over layers and refinements gives prefix causality in exact arithmetic. The rational oracle checks rounding, endpoint behavior and whole-array scale counterexamples. The CPU replay checks bit patterns in the full 813,700-parameter reference.

| Codec | Changed prefix logits with a global scale at cut 6 | Changed with a row scale at cut 6 | Maximum future VJP with a row scale |
| --- | ---: | ---: | ---: |
| W8A8 | 1,536 / 1,536 | 0 / 1,536 | 0.0 |
| Q1.15 | 892 / 1,536 | 0 / 1,536 | 0.0 |

The seed-101 fixture uses 24 byte tokens and four refinements. Row codecs and FP32 also pass cuts 1, 15, 16, 17 and 23 and the batch-companion swap.

A planted future read gives a future vector-Jacobian product (VJP) of 1.0. FP32 and W8A8 give 23 active current-token VJPs. Hard Q1.15 stores give zero. For a training variant, a straight-through estimator (STE) can keep the rounded forward values and pass the input gradient through each hard store. The CPU verifier covers the hard-store path.

## Bounded LLG and fixed-point loss

Bounded Landau–Lifshitz–Gilbert (LLG) updates damp one spinor component and preserve the other in the frozen-field eigenbasis. The ratio of these components near the stable pole shrinks in magnitude by `exp(-dt * alpha * |field|)`. The rational oracle checks that chart law and the CPU probe checks an actual frozen-field kick.

The opposite pole also stays fixed. The learned field changes with the state, so this local calculation gives no global convergence guarantee.

At training depth `K`, add `fp_loss(current, previous)` to the task loss. It averages the squared Euclidean change per sphere between refinements `K-1` and `K`. The CPU check confirms zero residual at a fixed state and a finite, nonzero gradient into the learned field on a moving state.

## Stage 1 measurements

These are prior RTX 3080 Laptop measurements. Both columns in the paired comparison used bounded LLG and the two-sided write. The intervention added fixed-point loss with weight 1. The CPU reference uses the one-sided delta write, so transfer of these trained results to that write is unverified.

| Seed | Delta baseline drift | Two-sided drift | Two-sided + fixed-point loss drift | Local log gain per refinement | Kick recovered |
| --- | ---: | ---: | ---: | ---: | ---: |
| 101 | 0.000377784588 | 0.000265990913 | 0.000192808593 | -1.138732028 | 98.948474% |
| 202 | 0.007717612066 | 0.003751894772 | 0.003250218665 | -0.902795690 | 97.298013% |
| 303 | 0.000635379909 | 0.000733680372 | 0.000559728402 | -1.030261856 | 98.377249% |

Drift is the absolute change in bits per byte from depth 6 to 8. The log gain is `log(RMS_8/RMS_4)/4` after a 0.01-radian kick at depth 4. The paired drift fell on all three seeds. Six trained checkpoints gave row W8A8 logit signal-to-noise ratios of 48.37–49.84 dB and mean byte-perplexity change of -0.002407 versus FP32. Row Q1.15 gave 66.42–73.93 dB and -0.000025.

Each arm had 39,346 parameters and 48 AdamW updates at depth 6, with 24-token sequences and eight examples per task per update. The tasks were byte prediction on official WikiText-2 raw train and test prefixes (131,072 and 65,536 bytes) and synthetic byte recall, weighted equally. Learning rate was 0.003, betas were (0.9, 0.99), and weight decay was 0.01.

Seeds matched the initialization and input batches. Controls used cyclically shuffled or independent uniform targets with the same inputs and update count. Evaluation included shuffled targets and a random prediction baseline.

NVML sampled gross board power every 100 ms. The measured run had 2,491 samples, 285.0 MiB peak device memory, 5,591.748390146537 J gross energy, 22.400159259143695 W mean power and 26.83 W peak power. It ended at 2 MiB and zero compute processes.

The separate 24-update timing pilot had 878 samples, 285.0 MiB peak memory, 2,032.6254288269126 J, 23.11630126853677 W mean and 28.87 W peak. It ended at 4 MiB and zero compute processes.

The Stage 1 measurements come from the run record with SHA-256 `fa1c3207fda9c0e06b2c4cc316178fe46d5392043ea641c4c8e5b91fedb7a442`.

## Law 4 scope

The CPU evidence certifies the stated causal checks and the frozen-field regime. The trained drift and kick measurements are finite, local evidence from the prior paired run.

The B1 two-sided write is excluded. With distinct orthogonal keys writing a shared value, its first-address read after `m` writes is `g s^(m-1)` for gate `g = 1-s²`. The delta write preserves `g`.

For two keys with overlap `rho`, the delta advantage in the first-address projection is `g(1-s)(1-rho²)` for the shared value. For distinct orthogonal values, the two-sided advantage is `g s(1-s)rho²`. The algebra gives a regime boundary. The observed 78 versus 80 correct of 768 repeated-label queries alone gives only a pooled `z² = 1536/54431`.
