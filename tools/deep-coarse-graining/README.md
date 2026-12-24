# Does grouping tokens before merging them save bits?

This tool measures how many bits a language model needs to recover every byte of a program. It tests a simple idea for people building tokenisers. If several names appear in the same places, predict the pattern first and then specify which name filled each slot.

**Both gates failed.** Grouping shortened the stream that the main model saw. On held-out CPython, the extra bits needed to recover the individual tokens cost more than the main model saved.

## What the decoder needs

Consider `(a12 +)` and `(a7 +)`. A model could learn one pattern for both. The decoder still needs to know which name appeared. We call the pattern a macro symbol and the set of tokens in each class its fiber. The full method (LHSQ) groups tokens by the distributions of their left and right neighbours, then merges common sequences of classes.

The Layer 1 baseline predicts tokens directly. The second arm merges frequent pairs and triples of those tokens, with 31 codes and a fixed decoder.

The entropy arm cuts triples after the more surprising of the first two inputs and pools the other pair in the middle layers. It predicts all original tokens. This is the surprise rule used in [the earlier study](https://github.com/Moissanite-Labs/weft/pull/518), which differs from ranking openers by the entropy of their successors.

The three spatial arms use the same merger and local model. One shuffles labels within frequency bands, preserving class counts in each band. Another averages incoming and outgoing transition probabilities before clustering. The full version keeps them separate. See [the fixed protocol](PROTOCOL.md) for the grammar, split and training choices.

## Gate A

* **CPython passed.** The full method used 63,270 macro symbols for 233,462 tokens, a ratio of 0.271008 against a maximum of 0.65. Merging raw tokens reproduced 216,155 symbols (0.925868).
* **Grammar failed.** Among 13,570 matched openers, entropy routing cut immediately after 8,358 (61.59%). The full method cut after 1,362 (10.04%). The relative reduction was 83.70%, below 90%.

## Gate B

Both corpora failed at both sizes. Entries are total test bits per original byte (BPB), mean ± sample standard deviation over the same five seeds. Lower is better.

| Arm | Grammar 171k | CPython 171k | Grammar 1.51M | CPython 1.51M |
|:--|--:|--:|--:|--:|
| `l1_baseline` | 1.050090 ± 0.002676 | 2.732781 ± 0.006889 | 1.066875 ± 0.002705 | 2.439258 ± 0.009667 |
| `l2_factored_supersymbol` | 1.069794 ± 0.005459 | 2.755543 ± 0.007143 | 1.075164 ± 0.011212 | 2.474685 ± 0.008927 |
| `l2_entropy_spike` | 1.048745 ± 0.001776 | 2.684021 ± 0.007273 | 1.050958 ± 0.004177 | 2.367807 ± 0.004189 |
| `lhsq_random_class_null` | 1.050814 ± 0.000885 | 3.417501 ± 0.008409 | 1.038344 ± 0.001368 | 3.093442 ± 0.002977 |
| `lhsq_rev_only_ablation` | 1.043516 ± 0.001355 | 3.297664 ± 0.003823 | 1.041572 ± 0.001093 | 2.996741 ± 0.003655 |
| `lhsq_bi_full` | 1.043631 ± 0.001059 | 3.302055 ± 0.004259 | 1.041572 ± 0.001093 | 3.000093 ± 0.004388 |

The full model must save at least 0.030 BPB on grammar and 0.015 on CPython against each alternative. Each cell below gives the other arm's BPB minus the full model's BPB, with the two-sided paired p value in parentheses. Positive values favour the full model. Both the margin and p < 0.01 must hold.

| Arm | Grammar 171k | CPython 171k | Grammar 1.51M | CPython 1.51M |
|:--|--:|--:|--:|--:|
| `l1_baseline` | +0.006459 (0.001277) | -0.569274 (1.668e-08) | +0.025302 (3.602e-05) | -0.560835 (7.085e-09) |
| `l2_factored_supersymbol` | +0.026163 (0.0003176) | -0.546512 (1.032e-08) | +0.033591 (0.00301) | -0.525408 (6.803e-09) |
| `l2_entropy_spike` | +0.005114 (0.001406) | -0.618034 (9.732e-09) | +0.009386 (0.005076) | -0.632285 (7.837e-10) |
| `lhsq_random_class_null` | +0.007183 (0.0005034) | +0.115446 (5.634e-07) | -0.003228 (0.009572) | +0.093349 (2.326e-08) |
| `lhsq_rev_only_ablation` | -0.000115 (0.6046) | -0.004391 (0.008665) | 0.000000 (tie) | -0.003352 (0.07866) |

At the larger size, all five grammar differences against the reversible model are zero. A paired t statistic is undefined with zero variance. The report uses p = 1 as a conservative convention for that exact tie. The gain also misses the margin.

## Where the bits went

| Corpus | 171,136 parameters, macro + fiber = total | 1,514,656 parameters, macro + fiber = total |
|:--|--:|--:|
| Grammar | 0.2927016 + 0.7509294 = 1.0436310 | 0.2921734 + 0.7493988 = 1.0415722 |
| CPython | 0.6361436 + 2.6659113 = 3.3020549 | 0.6278091 + 2.3722836 = 3.0000927 |

At the smaller budget on CPython, separating directions saved 0.130853 macro BPB relative to the reversible average. The fiber cost rose by 0.135244 BPB. That left the full method 0.004391 BPB worse. One class absorbed 1,882,096 of 2,987,207 training tokens. Its local predictor has only the last two tokens to help decide which member to emit.

On the grammar the two clustering rules produced identical maps and dictionaries. This comparison cannot tell us whether direction helps. Small differences between repeated fits of that same representation reflect training variability. The frequency control uses one fixed shuffle, so variation across seeds covers training only.

## Accounting and scope

The training files are the top-level Python modules under `/usr/lib/python3.14`. Test files come from its `email` directory. The code checks the earlier study's split hashes before fitting. It learns the byte pairs, classes and longer patterns only from the training files. The grammar uses a fixed lexer for variable-length names and punctuation.

The decoder starts with a 64-bit original length. For each macro symbol it expands the dictionary entry, then reads the token choices in order. Each choice uses a softmax restricted to the decoded class. Every byte projected to DEL carries an eight-bit literal, including DEL itself. Four literals restore the held-out source. Stop at the original byte count. No separate boundary or class stream is needed.

The score is the sum of negative log probabilities in bits, including partial windows, plus the length and literals. The fiber column includes these fixed costs for every arm. This measures ideal code length given shared models and training dictionaries. It excludes model transmission and finite precision coder overhead. The checks reconstruct bytes from the symbols and ranks. No weights are saved.

Each fit takes 320 updates. Dense training matrix operations including both backward products total 2,138,088,407,040 at width 64 and 8,774,316,195,840 at width 208. PyTorch counts each batch shape. The local head takes half the embedding and output parameters, leaving the Transformer blocks unchanged. The two heads use independent batches. Equal dense work allows different amounts of text per update.

## Reproduce

Run these checks from this directory with Python 3.12 or newer. They use the standard library and the checksum utility. The exact verifier checks finite examples using rational arithmetic. It does not establish a performance bound for CPython.

```sh
sha256sum -c SHA256SUMS
python3 -I -B verify_results.py
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1
python3 -I -B verify_deep_coarse_graining_exact_q.py
python3 -I -O -B verify_deep_coarse_graining_exact_q.py
python3 -I -B -W error verify_deep_coarse_graining_exact_q.py
```

All three modes pass 627 checks and detect six planted errors with identical stdout (SHA-256 `2b46d8a2682ee81bc587e6f85c6c243277bc6569c74e827aeea7e96d5b9554e0`). The report checker independently recomputes the scores, both gates, all 20 paired tests and the energy integrals.

The CPU codec replay needs the source tree above, NumPy 2.5.5, SciPy 1.18.1 and PyTorch 2.15.0+cu132. Run `OPENBLAS_NUM_THREADS=1 python3 -I -B check_codecs.py`. The benchmark and meter adapt code from commit `9cef22fd848f6bdfdaa5d6de36dc6d35a05c0e53` of the earlier study.

For a fresh GPU run use a separate copy since the commands write new traces and a report. The launcher requires the external `host_resource_guard.py` with a heavy pool and idle GPU check. Set `HOST_GUARD` to its absolute path. Each budget runs under a separate 900-second timeout with 10 GiB of available host RAM required.

```sh
unset CUDA_VISIBLE_DEVICES
./run_guarded.sh
python3 -I -B verify_results.py --build
```

## RTX 3080 Laptop GPU

The NVML traces sample the whole device roughly every 50 ms, including preparation and evaluation. Energy uses trapezoidal integration with no idle subtraction. The final column comes from `nvidia-smi` after the training process exits. [The report](STAGE1_VERDICT.json) includes each fit, both traces' hashes and the script hashes.

| Parameters | Samples | Seconds | Mean W | Wh | NVML peak MiB | Torch peak MiB | Exit bytes | Post MiB |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 171,136 | 2,484 | 126.668 | 75.267 | 2.648330 | 705.1875 | 154.6206 | 0 | 2 |
| 1,514,656 | 3,078 | 156.438 | 76.305 | 3.315835 | 721.1875 | 185.2358 | 0 | 2 |
