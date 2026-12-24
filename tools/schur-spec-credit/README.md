# Can a smaller draft model preserve the next token?

A language model scores every possible next token. We let 18 of the 24 layers guess a token and ask the full model to check it. Three questions decide how useful that is. Can we predict what the missing layers would have added? How many guesses can we afford before asking the full model to check them? Can a batch of checks change the answer through rounding alone?

## What we measured

Qwen2.5-0.5B on one RTX 3080 Laptop GPU with 8 GiB. We use BF16 for layer skipping and draft traces. KL is in nats per scored token. Lower is better.

| Check | Result | Measurement |
| :--- | :--- | :--- |
| K1. Repair the skipped block | FAIL | Naive KL divided by weighted KL for four and six skips was 1.348 and 1.383. |
| K2. Predict and plan skips | FAIL | Joint rank correlation 0.4172, floor 0.2304, update curl 0.5052, attention curl -0.2696. |
| K3. Control draft length | PASS | Retained 98.03% on good traces. Worst stress slowdown 1.028025 against 37/36. |
| K4. Recover serial choices | FAIL | Both precisions recovered 64/64 sequences. Both exceeded the 3% replay budget. |
| K5. Bound probability drift | PASS | 32,768 of 32,768 matched prefixes met the two-sided bound. |

| Bridge | KL for four / six skips |
| :--- | :--- |
| Unchanged input | 0.45795 / 0.87125 |
| Random projection | 0.37215 / 0.72991 |
| Unwhitened SVD | 0.33613 / 0.60869 |
| Isotropic Schur | 0.32012 / 0.58915 |
| Weighted Schur | 0.33961 / 0.63010 |

| Schedule for 18 active layers | KL / top choice agreement |
| :--- | :--- |
| Uniform, unchanged input | 3.07294 / 24.51% |
| Uniform, repaired | 8.11126 / 6.25% |
| Additive, repaired | 0.72480 / 61.52% |
| Coupled, repaired | 0.72480 / 61.52% |

The isotropic bridge gave the lowest KL for both blocks. The coupled and additive planners selected the same zero-based layers, 9, 10, 12, 13, 18 and 21. Both beat uniform spacing. Adding pair costs did not improve the choice.

The next table gives tokens per unit of modelled cost. Serial decoding scores 1. The interleaved column alternates high and low acceptance traces. The forced column replaces the low traces with rejections.

| Policy | Good | Interleaved | Forced | All real |
| :--- | ---: | ---: | ---: | ---: |
| Static 1 | 1.4678 | 1.3652 | 1.0377 | 1.3622 |
| Static 2 | 1.6777 | 1.4668 | 0.9595 | 1.4653 |
| Static 3 | 1.7735 | 1.4564 | 0.8732 | 1.4522 |
| Static 4 | 1.7937 | 1.4023 | 0.7941 | 1.4112 |
| Streak reset | 1.7898 | 1.3919 | 1.0538 | 1.4000 |
| AIMD | 1.7809 | 1.3897 | 1.2175 | 1.4072 |
| Flat debt | 1.7519 | 1.3334 | 1.1433 | 1.3396 |
| Spec-Credit | 1.7583 | 1.4515 | 1.1841 | 1.4573 |

With measured median costs, Spec-Credit retained 99.74% of the best fixed width on good traces. On the full trace its estimated rate was 99.00 tokens/s against 101.70 for serial. The fitted parameters were (E, A, q) = (77, 736, 1000). The worst fitted slowdown was 1.091056 against 3271/3000.

| Precision | Raw matches | Guarded matches | Replays / 16,384 | Calibration / observed max error | Above calibration | Max TV |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| BF16 | 17/64 | 64/64 | 5125 (31.28%) | 1.4375 / 2.3125 | 6 | 0.138744 |
| FP16 | 54/64 | 64/64 | 1017 (6.21%) | 0.21484375 / 0.203125 | 0 | 0.018024 |

The BF16 estimate was exceeded six times. No accepted choice outside the replay set disagreed with its serial check. All 32,768 rows also satisfied the sharper spread inequality.

The three jobs used 22.6994 Wh at a time-weighted mean of 77.35 W. Peak sampled board memory was 2923.2 MiB. Each job ended with zero allocated PyTorch bytes.

## Why these checks differ

**K1. Predict the missing update.** A bridge adds a correction to the input of a skipped block. We give it 32 directions. The random baseline draws directions and fits their coefficients. The unwhitened baseline chooses the strongest directions shared by the input and the missing update. A direction can look strong simply because its input varies a lot.

Schur-Splice first rescales the input so that each supported direction has unit second moment. It then keeps the directions that predict the most variation in the missing update. The isotropic version counts all output directions equally. The weighted version counts errors more heavily where they move probability between likely tokens.

For the latter we average the Fisher matrix `Hᵀ(diag(p) − ppᵀ)H` over calibration positions, using the model's actual output matrix H and next-token probabilities p. This approximates the cost at the output. It omits the effect of intervening layers. A least-squares optimum under this metric can lose on held-out KL divergence, the average extra log loss relative to the full distribution.

We skip the central four or six layers, starting at zero-based indices 10 and 9. Both blocks must at least halve KL relative to leaving the input unchanged and beat both the random and unwhitened bridges. We also report next-token agreement, negative log likelihood and perplexity.

**K2. Decide where to skip.** The Schur floor measures the average squared error left after the best unrestricted linear prediction. The curl proxy measures the share of the fitted update in its skew-symmetric part, the part that moves a vector perpendicular to itself. We also measure that fraction for each attention map minus the identity.

We compare each predictor with the KL from skipping one layer without repair. We rank the floor and the update curl separately and add their ranks. This joint score must have Spearman correlation above 0.45 with KL across 24 layers. Higher correlation means the score sorts layers more like their measured cost.

The scheduler chooses exactly six skips, with at most two in a row. On a second skip the coupled planner replaces the first cost with the measured cost of bypassing the pair. The additive planner sums individual costs. Both use the same fitted bridges at evaluation. The coupled plan must lower KL and raise agreement over the additive plan and equally spaced skips, with and without repair.

We also measure the drop in prediction error from adding the middle state to the inputs when predicting two layers ahead. That quantity is nonnegative. It does not imply that skipping a pair costs more than the sum of skipping each layer alone.

**K3. Pay for guesses.** We compare greedy predictions from the 18-layer draft and the full model on each successive full-model prefix. Until the first mismatch, the accepted draft tokens lead to the same prefixes. This gives a common stream for replay at any width. One check advances by the number of accepted guesses plus one. A proposal never crosses a prompt boundary.

Spec-Credit tracks the cost of drafts minus the work they saved. At width k and a accepted tokens, debt rises by `E + A k − q a`, with a floor of zero. At debt d the maximum width is `min(4, 1 + floor((D − 1 − d)/A))`. At the budget D it takes eight serial steps and resumes one unit below the budget.

We estimate acceptance p by dividing two exponentially weighted sums with decay 0.92, one for accepts and one for observed trials `min(k,a+1)`. We choose the allowed width with highest expected yield per unit cost under independent accepts. The ratio of expectations equals p in that model. A finite moving estimate can still be biased.

The primary replay uses `(E,A,q,D) = (0,1,4,12)`. We compare with fixed widths 1 to 4, a four-miss streak counter, the unit increase/decrease policy labelled AIMD in the verifier, and a fixed-width debt controller. The latter three use the same eight-step cooldown. We also report serial decoding.

The good regime is the highest quarter of traces by acceptance. We require at least 97% of the best fixed width there. Credit must beat width four and streak reset when good traces alternate with the lowest quarter and separately with forced zero accepts. The full trace and alternating code and maths traces are additional controls.

Three stress tests run for 10,000 decisions each. They reject everything, accept one on every fourth probe, or offer one acceptance at a policy-specific vulnerable state. The largest slowdown must stay within 2% of 37/36. That exact bound applies in the long run when a probe is required at least every ninth step. The finite run has a start-up cost.

We separately time 200 synchronised calls per width from zero to six on a 64-token prefix. We fit an affine cost in thousandths of a serial step and replay with those parameters and D = 12A. The reported tokens per second use the measured median times for drafting and checking. They estimate throughput from traces. They exclude controller overhead and do not measure a serving system.

**K4. Check the winner.** For each precision we estimate the largest absolute logit change from 512 matched prefixes on eight calibration prompts. We freeze this estimate before decoding. A batch result is safe if its two best logits differ by more than twice the actual error bound. Each logit could move in the opposite direction by that bound.

We decode 256 tokens per prompt with no early stopping. The serial, unguarded and guarded sequences each continue from their own choices. The audit computes serial logits at every guarded prefix to measure error. Only ambiguous choices use those serial answers. The replay rate counts such choices, not elapsed time. An empirical maximum can be exceeded on new data.

**K5. Check the distribution.** Total variation (TV) is half the sum of absolute probability differences. For maximum absolute logit error ε, unnormalised weights change by factors in [1/r, r] with r = exp(ε). The sharp bound is (r − 1)/(r + 1) = tanh(ε/2). We check it separately for every prefix using that prefix's measured error.

After subtracting the smallest change, the factors lie in [1, exp(s)], where s is the largest change minus the smallest. The sharper check is (1 + TV)² ≤ exp(s)(1 − TV)². Both use double precision, temperature one and tolerance 1e-12. We count violations of the frozen calibration estimate separately.

[The companion Lean 4 work](https://github.com/Foundation-0/quotient-lp-bounds/pull/24) reports 304 theorems on the underlying mathematics. For example, the exact streak-reset slowdown is 9/5 for one cooldown step, 5/3 for two and 8/5 from three onwards. None of those results predicts the best schedule on Qwen.

## Reproduce

Use CPython 3.12.16. The rational verifier and saved report check use only the standard library. The latter recomputes the controller tables, enumerates all six-skip schedules to check both optima, and checks the saved decisions and energy totals. It cannot reconstruct logits from aggregate counts.

```sh
sha256sum -c SHA256SUMS
python3 -I -B verify_spec_splice_exact.py
python3 -I -B report.py
```

For the numerical checks and GPU jobs we used PyTorch 2.15.0 with CUDA 13.2, Transformers 5.24.0, SciPy 1.18.1, NumPy 2.5.5 and PyArrow 26.0.1. The GPU jobs require Linux, NVML, nvidia-smi and the external host resource guard. Set HOST_RESOURCE_GUARD to its path. The guard must export ALETHEIA_RESOURCE_GUARD_ACTIVE=1 after admission.

```sh
python3 -I -B check_methods.py
src=$PWD
out=$(mktemp -d)
(cd "$out" && bash "$src/run_guarded.sh" bf16 fp16 splice)
python3 -I -B report.py --assemble "$out"
```

The GPU wrapper runs one job at a time on device zero. It requests the heavy pool, 10 GiB available host memory and an idle GPU. Wait and execution limits are each 900 seconds per job. The checked guard had SHA-256 `75524392f04a80e57df296c4daa33b43ccbc08f588f7f595fba0c6766f9a8f48`.

The offline cache must contain Qwen/Qwen2.5-0.5B, the openai/gsm8k main test split and project-numina/NuminaMath-LEAN formal statements. The revisions are pinned in `benchmark.py`. We take the last 64 tokens of distinct eligible questions, CPython standard library function excerpts and Lean statements. No prompts or model parameters are distributed.

Each split has 64 maths, 32 Python and 32 Lean prompts. Every fourth calibration row selects schedules, leaving 96 prompts for fitting. We score eight positions per held-out prompt across all three domains. K3 generates 64 tokens per held-out prompt. K4 and K5 use the 64 held-out maths prompts in batches of eight. All passes recompute the full prefix without a key/value cache.

`STAGE1_VERDICT.json` contains the score tables, binary acceptance traces, width timings and decisions. `telemetry.json` integrates board power by the trapezoid rule over each job, including setup and calibration. Joules per token divides that total by the evaluated continuation tokens, counted once per reference stream. It includes the cost of all comparison passes.
