# Can a model save bits by reading names alongside code?

This tool lets tokeniser builders test a way to shorten repeated names. It spells each name once per file or function. On each repeat it says how recently the name appeared. The model reads those references alongside the surrounding syntax.

On held-out CPython at 1.51 million parameters, merging common patterns around recent names cost **1.9775 bits per byte**. Direct prediction cost 2.4393 and entropy routing cost 2.3678. Lower is better.

## What the decoder reads

Take `x + y + x + x`. After the first two spellings the list is `[y, x]`. Rank 1 selects `x` and moves it to the front. Rank 0 now means `x` again. The decoder can follow both references without seeing any future code.

| Name occurrence | Symbols sent |
|:--|:--|
| First in a document | NEW, Layer 1 spelling, END_ID |
| Rank 0 to 7 | One HOT symbol for that rank |
| Rank 8 to 255 | WARM and two hexadecimal digits |
| Rank 256 or higher | FAR and digits from least to most significant, with the last digit marked |

This rule is called move-to-front (MTF). The list never evicts a name. Each code restores the same name and makes the same change to both lists. A reset between documents empties both lists. In CPython it also represents the newline used to join files. In the grammar it adds no output bytes. Every reset costs a prediction.

Byte pair encoding (BPE) replaces a frequent pair with a new symbol. Layer 2 learns 66 such rules on training data. Each joins syntax, hot references or earlier pairs. Restoring the pair expands it into earlier symbols. The rules cannot cross a reset, an escape or a new name. Literal codes and rank digits only appear after that step, so their values can overlap the event codes.

## Held-out cost

The score is bits per original byte (BPB). Each cell gives the mean and sample standard deviation for seeds 17, 29, 43, 71 and 101.

| Method | Grammar 171k | CPython 171k | Grammar 1.51M | CPython 1.51M |
|:--|--:|--:|--:|--:|
| Direct prediction | 0.395771 ± 0.006659 | 2.732781 ± 0.006889 | 0.378750 ± 0.006434 | 2.439258 ± 0.009667 |
| Entropy routing | 0.393228 ± 0.005701 | 2.684021 ± 0.007273 | 0.354150 ± 0.001053 | 2.367807 ± 0.004189 |
| Separate predictors | 0.335315 ± 0.002835 | 2.266245 ± 0.004523 | 0.316922 ± 0.001271 | 2.015201 ± 0.010994 |
| Inline without merges | 0.326402 ± 0.002168 | 2.319106 ± 0.011201 | 0.330808 ± 0.003459 | 2.043334 ± 0.006772 |
| Inline with merges | 0.315948 ± 0.000199 | 2.219733 ± 0.005191 | 0.314338 ± 0.002630 | 1.977474 ± 0.011709 |
| Shuffled merges | 0.329181 ± 0.001491 | 2.322255 ± 0.012672 | 0.326873 ± 0.004628 | 2.044972 ± 0.010537 |

### Five checks

1. **Recovery and length PASS.** All six methods recovered all 32,222 documents. Hot and warm ranks covered 83.20% of CPython names against a 70% minimum. The merged main stream used 0.6208 symbols per Layer 1 token against a 0.65 maximum. With all spellings and digits included the ratio was 0.7249.

2. **Direct and shuffled controls PASS.** At 1.51M on CPython the savings were +0.461784 BPB over direct prediction (p = 1.7038e-07) and +0.067498 over shuffled merges. Both needed at least 0.03 and the first needed p below 0.01.

3. **Entropy routing PASS.** At the same size the CPython saving was +0.390333 BPB.

4. **Merging PASS.** Inline merging needed a lower mean than inline coding alone on both corpora at both sizes. At 1.51M the savings were +0.065860 BPB on CPython and +0.016470 on grammar.

5. **Inline prediction PASS.** Savings over separate prediction needed to be positive on CPython at both sizes. They were +0.046512 and +0.037727 BPB.

The table below gives each alternative's cost minus the merged inline cost. Positive numbers favour inline merging. Parentheses give two-sided paired Student p values against zero. The five pairs measure variation across seeds on one fixed split. The tests assume normally distributed differences and use no adjustment for multiple comparisons.

| Method | Grammar 171k | CPython 171k | Grammar 1.51M | CPython 1.51M |
|:--|--:|--:|--:|--:|
| Direct prediction | +0.079823 (1.189e-05) | +0.513048 (1.401e-08) | +0.064412 (5.377e-05) | +0.461784 (1.704e-07) |
| Entropy routing | +0.077281 (6.852e-06) | +0.464288 (9.18e-08) | +0.039812 (6.3e-06) | +0.390333 (9.724e-08) |
| Separate predictors | +0.019367 (9.601e-05) | +0.046512 (2.055e-05) | +0.002584 (0.1649) | +0.037727 (0.008785) |
| Inline without merges | +0.010455 (0.0003821) | +0.099373 (4.498e-05) | +0.016470 (0.001067) | +0.065860 (0.0001202) |
| Shuffled merges | +0.013233 (3.526e-05) | +0.102522 (3.501e-05) | +0.012535 (0.01234) | +0.067498 (0.00118) |

## Which symbols cost bits?

| Held-out data | First uses | Hot | Warm | Far | Hot + warm rate | Layer 1 | Merged main | Full inline |
|:--|--:|--:|--:|--:|--:|--:|--:|--:|
| CPython | 2,254 | 7,555 | 3,937 | 67 | 83.20% | 233,462 | 144,937 | 169,238 |
| Grammar | 4,096 | 18,531 | 0 | 0 | 81.90% | 47,302 | 19,979 | 28,171 |

The main stream includes structural escapes, resets and the markers for spellings and ranks. The other 24,301 CPython symbols carry spellings, terminators and rank digits. The inline model scores all 169,238 symbols. Two hex digits represent eight bits of rank information. The learned cost also depends on their probabilities and the cost of predicting WARM.

The [previous cache](https://github.com/Moissanite-Labs/weft/pull/524) counted open byte fragments and reset every 4,096 tokens. Its 23.01% hit rate and this study's 83.20% use different denominators. This test changes the unit to whole names and the reset to a document boundary as well as removing eviction.

### What each comparison measures

- Direct prediction uses the original Layer 1 codes. Entropy routing keeps those targets and uses surprise to pool three positions into two in the middle blocks. A residual path retains the original token representations.

- The separate model uses the same merged patterns as the inline model. A second predictor sees only the last two symbols from spellings and rank digits. Both predictors get half the embedding and output width. The main model duplicates the narrower input and averages its two output halves.

- Inline prediction uses one causal Transformer. Without Layer 2 it reads the same events before pair replacement. The shuffled control permutes the base symbols in the learned rules with seed 2026. It keeps the rule count, vocabulary and literal format. The resulting sequence lengths differ.

The separate model trains on independent samples of each stream. The comparison changes context, capacity allocation and sampling. A difference in BPB measures the cost of those choices together. It cannot identify mutual information between patterns and names.

### Data and accounting

The CPython training set contains 154 top-level modules from the system Python 3.14 library. The 20 files in its email package form the test set. The raw splits have 4,749,597 and 376,726 bytes. The grammar draws two distinct names per function and reuses them in a guard and two arithmetic expressions. It uses 30,000 training and 2,048 test functions from seeds 2026 and 2027.

The two controls use the original joined streams. The name codec uses Python 3.12's tokeniser and excludes keywords. It applies the same 127 training byte pairs separately within each name or intervening span. On CPython the 176 most frequent Layer 1 codes fit directly as structural symbols. Other structural codes need an escape. The grammar uses a fixed lexer.

For each fit, add the natural log losses of every test symbol in all streams and divide by ln(2). Add 64 bits for the raw split length and eight bits per byte mapped to the DEL marker. Four such bytes cost 32 bits on held-out CPython. Divide by the raw test byte count, including file separators. The decoder consumes those extra bytes in order, including on repeats.

These are ideal code lengths with shared dictionaries and models. The byte checks exercise the token codec. Scores exclude finite precision coder overhead and the cost of shipping weights. The controls recover the joined stream and the audit compares each file at its original offset.

## Matched training and verification

Four blocks, four heads, 96 positions and 320 updates give 171,136 or 1,514,656 parameters. Each fit uses 2,138,088,407,040 or 8,774,316,195,840 dense matrix operations including gradients. The harness counts each batch shape and perturbs future inputs to check causality. Equal matrix work can expose different amounts of raw text. Timing includes preparation and evaluation.

Across 40 control fits the largest absolute change from the previous run was 4.44e-16 BPB.

The RTX 3080 Laptop GPU averaged 77.326 W over 274.506 seconds. Integrating 5,431 device power readings from the NVIDIA Management Library gave 5.896233 Wh. Sampled memory peaked at 749.19 MiB. PyTorch peaked at 187.98 MiB and held 0 bytes at teardown. After exit nvidia-smi reported 2 MiB.

The [fixed protocol](PROTOCOL.md) defines the decision rules. The [fit ledger](STAGE1_VERDICT.json) contains scores, target counts, rules, hashes and paired differences. The [device trace](device_nvml.csv) records power and memory samples. No weights are stored.

From this directory the standard library checks cover small documents, malformed streams, loss accounting, the fit ledger and the device trace.

```sh
sha256sum -c SHA256SUMS
python3 -I -B check_exact.py --parity
python3 -I -B verify_results.py
```

The exact check ran 9,841 small documents through four variants, tested five rank boundaries and caught 19 planted faults. Output matched in all three modes (`-I -B`, `-I -O -B`, `-I -B -W error`). The output SHA-256 is `e5c45353209fdf20f1a2192ca241b46a8cd9d2487375782df9e759fd46d88b0d`.

Use Python 3.12.16 and NumPy 2.5.5 for `python3 -I -B check_codecs.py`. It replays every document and checks ranks independently using last-use positions. The files under `/usr/lib/python3.14` must match the recorded hashes.

For a fresh run use a separate copy because the launcher replaces the ledger and trace. Set `HOST_GUARD` to the external `host_resource_guard.py` and `PYTHON` to the interpreter with PyTorch 2.15.0+cu132 and NumPy. Run `./run_guarded.sh` on an idle RTX 3080 with at least 10 GiB of host memory available. The guard sets a 900 second timeout.
