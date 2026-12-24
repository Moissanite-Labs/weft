# What survives a Muon update?

This tool lets people training neural networks test how Muon changes a weight matrix.
It measures how much the model forgets, how errors grow with repeated use and how well a small decoder predicts unseen text.

All three performance tests failed on an RTX 3080 Laptop GPU. The 49 exact arithmetic checks passed. The difference matters because an identity in exact arithmetic can fail after conversion to BF16, a format that keeps only seven fraction bits.

[The verdict](STAGE1_VERDICT.json) gives means over seeds 17, 29 and 43. [The inputs](sample/measurements.json) keep each seed in that order. [Separate controls](sample/controls/controls.json) repeat the baseline and change one condition at a time. No weights or training text are included.

## Check the example offline

Run these commands in this directory with Python 3.12. The first three checks need no GPU or Python packages.

```sh
sha256sum -c SHA256SUMS
python3 -I -B verify_muon_hodge_exact_q.py
python3 -I -B check_sample.py
```

The last command recomputes the verdict and rejects five altered inputs. A passing check means the numbers support the recorded decisions, including failures. The rational verifier gave identical output with `-I -B`, `-I -O -B` and `-I -B -W error`. Its output SHA-256 is `ec9f50c55a2b4d9f58a782302c13d4b21856dcb2c67f0b6fa90afddcb9bda1ad`.

## K1. Can the model learn B without forgetting A?

A weight matrix stretches some directions more than others. Its polar factor resets each nonzero stretch to one. Muon approximates this operation on a running average of gradients. Two gradients can point in perpendicular directions because their components cancel. Changing the stretches can undo that cancellation.

SOCA-Muon protects directions used by A. The hard version removes them before Muon, while post-projection removes them afterwards. In exact arithmetic a polynomial step of the form `p(XXᵀ)X` still kills every vector that X kills. The soft version reduces the influence of large directions of A on both sides of the Muon calculation.

| Method | Qwen change in A perplexity | B loss | Linear change in A error | MLP change in A error |
|---|---:|---:|---:|---:|
| Bare Muon | 5.474760 | 1.992107 | 1.952082 | 0.818976 |
| AdamW on projected gradients | 0.501639 | 1.976880 | 0.276865 | 0.085490 |
| Muon with post-projection | 0.828172 | 2.040552 | 6.70e-7 | 0.054523 |
| Hard SOCA | 1.188492 | 2.021040 | 8.50e-5 | 0.072714 |
| Soft SOCA | -0.622108 | 2.043221 | -4.08e-5 | 0.009270 |

Lower is better. Negative changes mean improvement. Hard SOCA cut forgetting 4.61 times against bare Muon, yet forgot more than projected AdamW. Soft SOCA improved A on all three seeds and lost to post-projection on mean B loss. They retained 89.74% and 81.87% of bare Muon's B gain.

A single method must cut forgetting by factors of three against bare Muon and two against projected AdamW, beat post-projection on B and keep 90% of the bare B gain across workloads. Both methods fail on Qwen alone even without the 90% condition.

- A uses NuminaMath-LEAN statements and B uses GSM8K questions and answers. Each pool has 4,096 training targets and 1,024 held-out targets from separate records. Loss is full vocabulary cross entropy in nats per token. Forgetting is the change in its exponential per seed.

- Qwen2.5-0.5B stays frozen. Cache inputs to its last feedforward output projection and final normalisation. A fixed random projection reduces the former to 16 features. Train an 896 by 16 residual adapter before the final normalisation. Each method starts from the same trained A weights, clears momentum and replays the same B batches. Each task takes 64 steps.

- The other two tasks fit synthetic teachers for 96 steps per task. One uses a linear map, the other a network with a hidden layer (MLP). Error is mean squared error. A uses 16 input directions out of 64. B uses all 64.

- Hard projection protects the top quarter of feature directions. This leaves a tail of unprotected Qwen features. For second moment C, soft projection uses `S = α(C + αI)⁻¹` with α equal to 5% of the mean eigenvalue. It applies `Muon(MS)S` to momentum M. Projected Muon methods decay the change since A through the same filter.

The base rates are 0.012 for Qwen and 0.035 for regression. AdamW divides the rate by the square root of the larger matrix dimension.

## K2. Does the learned step still work after 48 uses?

Every square gradient splits into a symmetric part and a skew part that describes rotation. Hodge-Muon processes the parts separately. The additive version caps the largest stretch of the transition at 0.99. The other multiplies a rotation by a symmetric matrix with the same cap. Both use four Muon steps and a final Taylor step.

The rotation uses the inversion-free Rodrigues formula with half step τ and skew update J. It equals the Cayley rotation when J squares to minus the projector on its range. A finite polynomial only approximates this condition. Training forms the product in FP32, then casts the transition to BF16 for each rollout. The rotation is also cast separately for the precision test.

| Method | Square MSE at 4 | Square MSE at 48 | Attention MSE at 4 | Attention MSE at 48 |
|---|---:|---:|---:|---:|
| AdamW | 0.024297 | 127.81 | 0.028358 | 9172.21 |
| Bare Muon | 0.047253 | 3129.30 | 0.076551 | 1465333.68 |
| Split | 0.008244 | 1.222e-7 | 0.003982 | 5.122e-8 |
| Rodrigues | 0.007499 | 2.015e-6 | 0.003944 | 1.767e-6 |
| Bare Muon with cap | 0.006483 | 3.351e-7 | 0.003296 | 1.024e-7 |
| Predict zero | 0.009046 | 1.222e-7 | 0.003886 | 5.122e-8 |

Each model fits four noisy steps for 150 updates on 18 vectors of width 32. Evaluation uses 96 fresh vectors and clean targets. Attention groups three vectors, computes attention from their inner products and learns the value map.

Both Hodge methods beat bare Muon by over tenfold at step 48 on every seed. The norm cap alone prevents most of the blowup. The targets decay so far that predicting zero nearly matches the split method.

In a separate probe, all input rotation lies in a 16 by 16 block. Outside it, the fraction of rotation measured by the Frobenius norm was 61.75% for bare Muon and 0.81% after splitting. Explicitly restoring symmetry and skew symmetry brought it to zero. Raw BF16 updates still leak.

The worst rotation error `‖UᵀU - I‖F` was 0.00001220 in FP32 and 0.017814 after casting U to BF16. This fails the 0.001 limit even with zero leakage after correction. Only the factored method has a separate rotation to test.

## K3. Do more equal stretches improve prediction?

Each schedule starts by dividing the momentum matrix by its Frobenius norm. M uses Muon's quintic polynomial with coefficients (3.4445, -4.7750, 2.0315). G uses Taylor coefficients (15/8, -10/8, 3/8) with the same three matrix multiplications.

H applies Halley's rational function `x(3+x²)/(1+3x²)`. It requires a linear solve in FP32 and casts the result back to BF16. Only the G substitution keeps the same matrix operation count.

| Schedule | Mean spread | Tightening | GPU time ratio | Bits per byte at 180 steps | Bits per byte at equal time budget |
|---|---:|---:|---:|---:|---:|
| 5M | 1.087559 | 1.000 | 1.000 | 3.490956 | 3.522667 |
| 4M+1g5 | 0.962150 | 1.130 | 0.986 | 3.487333 | 3.487333 |
| 4M+1H | 0.901541 | 1.206 | 1.947 | 3.494837 | 3.607568 |
| 3M+2H | 0.913785 | 1.190 | 2.838 | 3.493583 | 3.679509 |

G met the 1.03 time limit and missed the 2.5 spread target. H missed both 1.15 and 5. The weakest directions remain small. On identical 5M inputs the mean smallest singular value after one H was 0.1004 and the largest was 1.0021. The exact error bound for inputs between 0.68 and 1.14 leaves these small directions out.

Less validation loss means fewer bits per byte. At equal steps G saved 0.003623 bits per byte on average. Both Halley schedules lost to 5M on average, although each beat it on two seeds. Seed 17 reversed both means. These three short runs cannot establish whether variation in the stretches itself helps generalisation.

- The decoder has three blocks, width 128, four heads and a context of 128 bytes. Each schedule starts from identical weights per seed and trains on the same 368,640 next-byte targets. AdamW handles embeddings, position and output weights. Muon handles all 12 block matrices.

- Every eighth sorted top-level CPython library file goes to validation. The score covers the first 128 disjoint 129-byte windows there, with 16,384 predicted bytes. The example stores file lists and split hashes.

- Spread is largest minus smallest singular value after BF16 conversion, measured in FP32 on every block update at steps 45, 90, 135 and 180. Tightening divides mean baseline spread by mean candidate spread.

- CUDA events time the polar routine on the same 48 live 5M momentum matrices. Discard one warmup, rotate order, take the median of eight repeats per seed and divide the means. Timings include launch gaps. The time budget for each seed is the fastest 180-step training time. Take the last completed 15-step checkpoint within it. Synchronised training time excludes validation and diagnostics.

## Exact checks and limits

[The Lean 4 proofs](https://github.com/Foundation-0/math0/pull/322) at `78cce91dc189` contain 269 stated theorems. The audit counts 273 including four structure fields. The Python verifier checks rational examples and polynomial bounds. Neither establishes GPU accuracy or a training advantage.

1. Take two perpendicular gradients and replace one by its polar factor. Their new squared cosine is strictly below `1 - 1/r` when the replaced gradient has rank r of at least two. At rank one both sides are zero.

2. The fixed point inside the band of the Muon quintic is irrational and lies in (868/1000, 869/1000). The band check does not prove an attracting cycle.

3. In the three-dimensional example, the skew part of the polar factor has entry -9/50 at (2,3), counting from one. The mixed cubic term there is 252/25.

4. Splitting leaves that skew entry zero. The symmetric cube has entry -54522/3125 there.

5. For a scaled polar skew matrix with scale σ and range projector P, the Rodrigues product is `RᵀR = I - c P`, where `c = 4τ⁴σ²(1-σ²)/(1+τ²)²`. The scalar form applies on the range of P.

## Run on an idle GPU

The sample used Linux, Python 3.12.16, PyTorch 2.15.0+cu132, Transformers 5.24.0 and PyArrow 26.0.1. Supply an RTX 3080, the NVIDIA management library (NVML), nvidia-smi and an external `host_resource_guard.py` supporting the flags in [the wrapper](run_guarded.sh). The guard must set `ALETHEIA_RESOURCE_GUARD_ACTIVE=1` and its lock path in `ALETHEIA_RESOURCE_GUARD_LOCK`.

The runner reads these Hugging Face snapshots from the local cache in offline mode.

| Repository | Revision |
|---|---|
| Qwen/Qwen2.5-0.5B | 060db6499f32faf8b98477b0a26969ef7d8b9987 |
| project-numina/NuminaMath-LEAN | 51fa67f1f647ae1ecd81eef9f19306aa8a7b3a94 |
| openai/gsm8k | 740312add88f781978c0658806c59bc2815b9866 |

```sh
export HOST_RESOURCE_GUARD=/path/to/host_resource_guard.py
export GPU_PYTHON=/path/to/environment/bin/python3
work=$(mktemp -d)
bash run_guarded.sh "$work/main"
bash run_guarded.sh "$work/controls" --controls
python3 -I -B score.py "$work/main" "$work/controls"
```

NVML sampled total device power about every 100 ms. Trapezoidal integration estimates 2,152.47 J over 48.96 s at 43.96 W for the main run and 454.66 J over 13.69 s at 33.22 W for the controls. This includes idle intervals. Peak sampled device use was 1.8215 GiB. Both runs ended with zero allocated PyTorch bytes and 2 MiB in nvidia-smi.
