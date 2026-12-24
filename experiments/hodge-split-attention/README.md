# Hodge-Split Attention (HSA) and Kernel-Fused Reversible Attention (KF-RevAttn)

Can a model follow a directed signal and still work when we repeat its attention layer eight times as often as we did during training? At 48 steps, sharp HSA had lower error than both multi-head attention (MHA) controls on all five seeds in both tasks. On the directed cycles it identified the correct neighbour in 1,274 of 1,280 cases. **Both strict tests failed.**

| Test | Original checks on means | Strict checks by seed | Reason |
| :-- | :-- | :-- | :-- |
| A, undirected equilibrium | PASS | FAIL (4/5) | Seed 4 error rose by 2.025726 times, above the limit of 2. |
| B, directed tracking | FAIL | FAIL (0/5) | The reversible control scored 35% at 24 steps. Each seed fell below 38%. |

The stronger MHA control greatly reduced the growth in error. In A its average error at 48 steps was 0.2000, compared with 480,204 for the original MHA. KF-RevAttn had the lowest mean error at that depth. In B sharp HSA had the lowest mean error, while ungated HSA got three more direction calls right. There was no single winner on every measure.

## Five-seed results

T counts applications of the same layer. The tables give arithmetic means, with errors rounded to eight significant digits. The last column uses a separate test distribution without further training. [The run record](STAGE1_VERDICT.json) includes unrounded results, standard deviations, intervals, residuals and gate values for all 60 fits.

### A, mean squared error

| Arm | T6 | T12 | T24 | T48 | Shift T48 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 0.00042960772 | 0.19251949 | 26.141391 | 480203.62 | 502195.76 |
| `std_mha_prenorm` | 0.00053536011 | 0.046424957 | 0.21142582 | 0.20002082 | 0.20932009 |
| `kf_rev_attn` | 0.00048054598 | 0.00062211506 | 0.00065550065 | 0.00066250047 | 0.010700597 |
| `hsa_ungated` | 0.00044645939 | 0.00061716547 | 0.00068419334 | 0.00069090024 | 0.010716279 |
| `hsa_conservative` | 0.00041626575 | 0.00057516642 | 0.0006815016 | 0.00070092232 | 0.010928428 |
| `hsa_gated` | 0.00041642173 | 0.00057824829 | 0.00067935571 | 0.00069901097 | 0.010914484 |

The mean of the five sharp HSA error ratios was 1.6821. Individual ratios were 1.5875, 1.8284, 1.4450, 1.5238 and 2.0257. The reversible model also had the lowest average error after the shift.

### B, mean squared error

| Arm | T6 | T12 | T24 | T48 | Shift T48 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 0.00015925507 | 2.0252244 | 181808.03 | 1.0922627e+16 | 1.974084e+15 |
| `std_mha_prenorm` | 0.00090799411 | 0.020208887 | 0.070076502 | 0.10240683 | 0.088289665 |
| `kf_rev_attn` | 0.0042005857 | 0.0048161368 | 0.0053935237 | 0.0054847792 | 0.0052689608 |
| `hsa_ungated` | 9.0505368e-05 | 0.0012722032 | 0.0019354735 | 0.0029578903 | 0.0028959141 |
| `hsa_conservative` | 0.00020723655 | 0.0018893268 | 0.0021958593 | 0.0023887343 | 0.0026327701 |
| `hsa_gated` | 0.0001985358 | 0.0018565009 | 0.0021561876 | 0.0023496088 | 0.0026426452 |

### B, direction accuracy in percent

| Arm | T6 | T12 | T24 | T48 | Shift T48 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 100 | 90.703125 | 68.125 | 41.875 | 47.8125 |
| `std_mha_prenorm` | 98.984375 | 96.328125 | 84.21875 | 58.046875 | 55 |
| `kf_rev_attn` | 39.0625 | 37.109375 | 35 | 34.53125 | 50.9375 |
| `hsa_ungated` | 100 | 97.109375 | 97.34375 | 99.765625 | 99.0625 |
| `hsa_conservative` | 100 | 97.578125 | 99.375 | 99.609375 | 99.765625 |
| `hsa_gated` | 100 | 97.5 | 99.21875 | 99.53125 | 99.765625 |

A correct direction call only compares two numbers. Their sizes can both be wrong. Sharp HSA error rose from 0.000199 to 0.002350 while T48 accuracy reached 99.53%. Its mean final relative step was 0.000751, compared with 0.151556 for ungated HSA. The mean sharp gate multiplier at T48 was 0.8291 in A and 0.9732 in B.

The sharp budget improved B error over the conservative budget in four seeds at T48. On the longer cycles the conservative budget won all five error comparisons and tied on accuracy. Five seeds on synthetic data give limited evidence about other tasks.

<details>
<summary>Results at 48 steps by seed</summary>

A error

| Arm | 0 | 1 | 2 | 3 | 4 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 2076436 | 281800 | 2527.29 | 39615.88 | 638.5415 |
| `std_mha_prenorm` | 0.3404445 | 0.148378 | 0.2634305 | 0.075122 | 0.1727291 |
| `kf_rev_attn` | 0.000696574 | 0.0006275028 | 0.0006395282 | 0.0006111476 | 0.0007377497 |
| `hsa_ungated` | 0.0006268485 | 0.0006644655 | 0.000645653 | 0.0006238427 | 0.0008936914 |
| `hsa_conservative` | 0.0006843781 | 0.0007479702 | 0.0006629635 | 0.0005763359 | 0.0008329639 |
| `hsa_gated` | 0.0006750526 | 0.0007503733 | 0.0006637988 | 0.0005725647 | 0.0008332655 |

B error

| Arm | 0 | 1 | 2 | 3 | 4 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 8.296117e+15 | 2.790119e+14 | 6.01552e+13 | 2.336066e+13 | 4.595449e+16 |
| `std_mha_prenorm` | 0.09794811 | 0.05657225 | 0.1253379 | 0.08354824 | 0.1486276 |
| `kf_rev_attn` | 0.006207316 | 0.005498616 | 0.005310053 | 0.005133458 | 0.005274452 |
| `hsa_ungated` | 0.007210257 | 0.002236752 | 0.002516388 | 0.001180875 | 0.001645181 |
| `hsa_conservative` | 0.001285576 | 0.001420028 | 0.005467468 | 0.002636004 | 0.001134595 |
| `hsa_gated` | 0.001224703 | 0.00135856 | 0.005547628 | 0.002546291 | 0.001070861 |

B correct direction calls out of 256

| Arm | 0 | 1 | 2 | 3 | 4 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 85 | 107 | 122 | 96 | 126 |
| `std_mha_prenorm` | 140 | 174 | 140 | 142 | 147 |
| `kf_rev_attn` | 94 | 86 | 79 | 92 | 91 |
| `hsa_ungated` | 254 | 256 | 256 | 256 | 255 |
| `hsa_conservative` | 256 | 256 | 251 | 256 | 256 |
| `hsa_gated` | 256 | 256 | 250 | 256 | 256 |

</details>

<details>
<summary>How many of the five paired seeds did sharp HSA win? Ties count as zero.</summary>

Lower error in A

| Compared with | T6 | T12 | T24 | T48 | Shift T48 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 3 | 5 | 5 | 5 | 5 |
| `std_mha_prenorm` | 5 | 5 | 5 | 5 | 5 |
| `kf_rev_attn` | 5 | 5 | 2 | 2 | 1 |
| `hsa_ungated` | 4 | 4 | 2 | 2 | 1 |
| `hsa_conservative` | 2 | 2 | 3 | 2 | 3 |

Lower error in B

| Compared with | T6 | T12 | T24 | T48 | Shift T48 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 3 | 5 | 5 | 5 | 5 |
| `std_mha_prenorm` | 5 | 5 | 5 | 5 | 5 |
| `kf_rev_attn` | 5 | 5 | 5 | 4 | 5 |
| `hsa_ungated` | 0 | 2 | 2 | 3 | 4 |
| `hsa_conservative` | 5 | 4 | 4 | 4 | 0 |

Higher direction accuracy in B

| Compared with | T6 | T12 | T24 | T48 | Shift T48 |
| :-- | --: | --: | --: | --: | --: |
| `std_mha` | 0 | 4 | 5 | 5 | 5 |
| `std_mha_prenorm` | 4 | 4 | 5 | 5 | 5 |
| `kf_rev_attn` | 5 | 5 | 5 | 5 | 5 |
| `hsa_ungated` | 0 | 3 | 3 | 2 | 3 |
| `hsa_conservative` | 0 | 0 | 0 | 0 | 0 |

</details>

## What each model sees

Each site reads a vector and predicts two numbers. Each model reuses the same attention layer six times during training. We then run the same learned weights for up to 48 steps without retraining. The first task asks how a signal spreads across an undirected graph. The second asks which way it moves round a cycle.

[SimplexCurl in Lean 4](https://github.com/Foundation-0/quotient-lp-bounds/pull/21) explains how to detect circulation by comparing the two ways around a triangle. [HodgeParseval in Lean 4](https://github.com/Foundation-0/math0/pull/321) gives the sharp step condition for a class of linear maps. The [derivation and counterexamples](HODGE_ATTENTION_THEORY_AND_WHY_PEEL.md) explain where that condition applies.

All six models use the update $X + h[-m(X-X_{in})+\Delta]$ with $h=0.4$, $m=0.30$. LayerNorm rescales the features at each site. The first MHA control already includes damping and LayerNorm on the queries and keys.


* `std_mha` computes queries and keys from LayerNorm of the current state plus the input. Values come from the current state. Each head normalizes its own scores.

* `std_mha_prenorm` uses LayerNorm of the current state for queries, keys and values. This also changes the input to the query and key projections, so the comparison cannot isolate value normalization.

* `kf_rev_attn` combines positive symmetric tables before dividing each row by its sum. The resulting average obeys detailed balance. Each pair exchanges equal weight after scaling by its row totals.

* Hodge-Split Attention (HSA) uses two heads for that average and two for directed motion. `hsa_ungated` leaves the motion unrestricted. `hsa_conservative` and `hsa_gated` cap it using the sufficient and sharp bounds respectively.

For a **frozen linear operator** the sharp condition for the whole class is $h(m^2+m\rho+\beta^2)\le 2m$. Here $\rho=1.4$ bounds diffusion and $\beta$ bounds rotation. Both gates use 90% of their squared budgets. We estimate norms from above by matrix powers. The learned scores and row weights change on each loop. The theorem does not certify the full network.

### Design and decision rules

For each of seeds 0 through 4 we use the same datasets, initial parameter tensors and batch order across arms. Each run trains on 1,024 examples for 75 epochs with 64 examples per batch. AdamW starts at 0.004 with cosine decay to 0.0004, weight decay 0.0001 and gradient clipping at 2. Each evaluation uses 256 new examples. There is no checkpoint selection.


* A uses 12 sites and solves $(\lambda I+I-D_W^{-1}W)u=\lambda s$ with $\lambda=0.22$. The shift lowers it to 0.08 and raises the maximum hub weight from 3 to 9. The input includes a whole adjacency row, so changing the number of sites would change the encoder.

* B uses nine sites in one or more cycles, fresh orthogonal IDs and a successor ID at each site. The target is $0.25(I-0.75U)^{-1}s$, where $U$ reads the successor. A direction hit means the predecessor of the positive anchor impulse gets a larger prediction than its successor. Ties miss.

* B also places a second impulse halfway around the anchor cycle. This can leak direction on odd cycles. The shift uses one 18-site cycle, projects IDs down to nine coordinates and places the second impulse independently. It changes several factors together. A symmetric score alone does not guarantee blindness. The rule must also respect reflection.

The strict test requires lower T48 mean squared error (MSE) than **both** MHA controls on every seed. A also requires T48/T6 MSE below 2 for sharp HSA and a KF cycle gap below 0.000001. The gap averages the largest three-edge product difference over the first 16 examples. It describes the spatial average only.

B also requires KF accuracy within 12 percentage points of 50% at T24, a sharp HSA lead over KF above 20 points at T24 and higher T48 accuracy than both MHA controls. We report the original checks on means separately. The shifted tests and comparisons with the other HSA variants are descriptive.

## Parameter counts and compute

Every arm has four heads of width 16 and 16,388 attention parameters. The encoder, LayerNorm and readout bring the total to 17,862 in A and 17,990 in B. Equal counts still allow different constraints on the learned maps. The models share an optimizer schedule without a separate tuning search for each arm.

A multiply-accumulate (MAC) multiplies two numbers and adds the result to a running total. Estimates cover forward matrix products per example per loop at training size, including projections and norm powers. Channel maps are built once per batch and shared over six steps. Counts exclude elementwise work, reductions, softmax, encoder, readout and backward operations.

| Arm | A MACs | A seconds | B MACs | B seconds |
| :-- | --: | --: | --: | --: |
| `std_mha` | 215,040.0 | 1.879 | 157,824.0 | 1.706 |
| `std_mha_prenorm` | 215,040.0 | 1.801 | 157,824.0 | 1.678 |
| `kf_rev_attn` | 179,200.0 | 2.224 | 130,240.0 | 2.109 |
| `hsa_ungated` | 292,138.7 | 4.539 | 212,050.7 | 4.255 |
| `hsa_conservative` | 311,424.0 | 6.374 | 223,344.0 | 6.104 |
| `hsa_gated` | 311,424.0 | 6.368 | 223,344.0 | 6.103 |

Seconds are mean elapsed training times per seed, including CUDA graph capture and optimizer updates. The fixed run order can affect timing. Gated HSA used about 45% more matrix MACs than MHA in A and 42% more in B. These runs match training examples and updates, with different compute costs.

## GPU measurement

One NVIDIA GeForce RTX 3080 Laptop GPU completed 72,000 updates in 234.947 measured seconds. The [NVML trace](receipts/hodge_attn_all_gpu_nvml.csv) contains 4,673 samples. Trapezoidal integration gives 57.7816 W average, 13,575.605 J total, 0.188550 J per optimizer update and 3.771001 Wh for the run.

NVML samples the whole device about every 50 ms. The window includes dataset generation, training and evaluation. We did not subtract idle power or measure host electricity. Polling can miss brief peaks. The per-update number spreads the total over all arms and includes evaluation.

The sampled device peak was 651.1875 MiB. PyTorch peaked at 31.99 MiB allocated and 98 MiB reserved, below the 6.5 GiB limit. CUDA reported zero allocated bytes after cleanup. [The post-run check](receipts/post_run.txt) recorded 2 MiB.

## Reproduce the checks

Run from this directory on Linux with Bash, Python, NumPy and PyTorch. The exact checks and receipt verification use only Python's standard library and GNU coreutils.

```bash
sha256sum -c SHA256SUMS
./check_exact.sh
python3 -I -B verify_run.py
CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=1 python3 -B test_hodge.py -v
```

The rational suite must print 46 passes with empty stderr in each of three interpreter modes. Its stdout SHA-256 is `0a74742462fbbbf310c22c963ffcff2a2864765ccbc4e6daf7c4b5d573053189`. The separate tests exercise the sharp bound, switching example, weighted metric, initialization and frozen operator. A verified receipt can contain a failed scientific test.

### Train on a GPU

The recorded environment used Python 3.12.16, PyTorch 2.15.0+cu132, NumPy 2.5.5, CUDA 13.2 and driver 615.78.08. GPU training requires a visible NVIDIA device 0, NVML, `nvidia-smi` and the external `host_resource_guard.py` on PATH or supplied through `HOST_RESOURCE_GUARD`. The guard used here has SHA-256 `75524392f04a80e57df296c4daa33b43ccbc08f588f7f595fba0c6766f9a8f48`.

Run in a fresh directory to keep the recorded evidence intact.

```bash
set -euo pipefail
export BENCH_PYTHON="$(command -v python3)"
export HOST_RESOURCE_GUARD="${HOST_RESOURCE_GUARD:-$(command -v host_resource_guard.py)}"
work=$(mktemp -d)
cp gpu_bench_hodge_attention.py run_guarded.sh verify_run.py "$work/"
(
  cd "$work"
  ./run_guarded.sh --regime all --seeds 0,1,2,3,4
  python3 -I -B verify_run.py
)
```

The launcher requests the heavy pool, 10 GiB available host memory, an idle GPU, a 900 second wait and a 900 second execution limit. The program syncs the verdict file and its directory before CUDA cleanup, then records the final allocation and syncs again. Floating point runs and power traces can vary. No trained weights are saved.
