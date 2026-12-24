# Do pointers to recent tokens save bits?

This tool tests a lossless way to represent repeated names in code. It lets people building tokenisers compare the cost of predicting the pattern with the cost of spelling out the names.

**The joint claim failed.** At 171k parameters the method beat all four controls on the scoped grammar. At 171k and 1.51M parameters on CPython, pointers and merging cost 3.290527 and 3.057878 bits per original byte (BPB). Direct prediction cost 2.732781 and 2.439258. Lower is better.

## Gate A failed on cache hits

Calibration used the last tenth of the training stream. It chose 16 closed tokens and 16 cache slots on CPython. The score used the cost of predicting the next event and any literal from one previous token. It favoured the smallest cache. The [protocol](PROTOCOL.md) fixes this choice before test scoring. The result applies to the selected setting.

| Held-out data | Hits | Misses | Hit rate | Miss rate | Merged symbols / Layer 1 | Ratio |
|:--|--:|--:|--:|--:|--:|--:|
| Grammar | 18,531 | 4,096 | 81.8977% | 18.1023% | 7,949 / 47,302 | 0.168048 |
| CPython | 35,519 | 118,865 | 23.0069% | 76.9931% | 102,721 / 233,462 | 0.439990 |

On CPython, merging raw tokens gave 216,155 symbols (0.925868). The pointer method cleared the 0.72 length threshold. It fell short of the required 50% hit rate among open tokens. The grammar used ten closed syntax tokens and 16 cache slots. It paid exactly two literals per function.

## Gate B and total cost

Gate B FAIL. Results by corpus and size are grammar 171k PASS, CPython 171k FAIL, grammar 1.51M FAIL, CPython 1.51M FAIL. Each cell gives mean ± sample standard deviation across seeds 17, 29, 43, 71 and 101. Each fit uses 171,136 or 1,514,656 trainable parameters.

| Arm | Grammar 171k | CPython 171k | Grammar 1.51M | CPython 1.51M |
|:--|--:|--:|--:|--:|
| `l1_baseline` | 0.395771 ± 0.006659 | 2.732781 ± 0.006889 | 0.378750 ± 0.006434 | 2.439258 ± 0.009667 |
| `l2_supersymbol` | 0.439015 ± 0.023991 | 2.755543 ± 0.007143 | 0.439102 ± 0.036159 | 2.474685 ± 0.008927 |
| `l2_entropy_spike` | 0.393228 ± 0.005701 | 2.684021 ± 0.007273 | 0.354150 ± 0.001053 | 2.367807 ± 0.004189 |
| `lhsq_anon_spatial` | 0.611986 ± 0.002066 | 3.302055 ± 0.004258 | 0.580849 ± 0.001588 | 3.000093 ± 0.004388 |
| `alpha_lru_only` | 0.324430 ± 0.001773 | 3.345116 ± 0.008361 | 0.321607 ± 0.001688 | 3.118082 ± 0.002429 |
| `alpha_lru_l2` | 0.310359 ± 0.000548 | 3.290527 ± 0.006804 | 0.314456 ± 0.002764 | 3.057878 ± 0.003878 |

At 1.51M the grammar gain over entropy routing was 0.039694 BPB. It missed the 0.05 margin despite a small p value. The merged method had the lowest mean on the grammar at both sizes.

On CPython, merging changed the cost relative to pointers alone by -0.054589 BPB at 171k and -0.060204 at 1.51M. Compared with entropy routing, the changes were +0.606506 and +0.690071 BPB.

The next table gives the cost of the other arm minus the cost of merged pointers. Positive values favour merged pointers. Parentheses give two-sided paired Student p values against zero. The five pairs measure seed variation on one fixed split. With so few pairs the test depends on the normality assumption. The p values are unadjusted.

| Arm | Grammar 171k | CPython 171k | Grammar 1.51M | CPython 1.51M |
|:--|--:|--:|--:|--:|
| `l1_baseline` | +0.085412 (9.1283e-06) | -0.557746 (7.9231e-08) | +0.064294 (5.7466e-05) | -0.618620 (3.8045e-09) |
| `l2_supersymbol` | +0.128656 (0.00029225) | -0.534983 (5.9644e-08) | +0.124646 (0.0014324) | -0.583193 (1.5377e-08) |
| `l2_entropy_spike` | +0.082869 (7.1443e-06) | -0.606506 (6.1021e-09) | +0.039694 (2.6423e-06) | -0.690071 (2.2288e-10) |
| `lhsq_anon_spatial` | +0.301627 (6.4081e-10) | +0.011528 (0.0073883) | +0.266393 (3.5728e-09) | -0.057786 (1.6668e-05) |
| `alpha_lru_only` | +0.014071 (0.00010923) | +0.054589 (5.034e-07) | +0.007151 (0.0082142) | +0.060204 (3.0843e-06) |

The grammar needs savings of at least 0.05 BPB against each of the first four arms. CPython needs positive savings against direct prediction, raw merging and anonymous grouping. Each required p must be below 0.01. Both sizes must pass. Pointers alone are an extra comparison on both corpora, as is entropy routing on CPython.

## Where the bits went

Each cell gives main stream + identity recovery including overhead = total BPB. Components are rounded independently.

| Corpus and arm | 171,136 parameters | 1,514,656 parameters |
|:--|--:|--:|
| Grammar `lhsq_anon_spatial` | 0.138988 + 0.472998 = 0.611986 | 0.134256 + 0.446593 = 0.580849 |
| Grammar `alpha_lru_only` | 0.207709 + 0.116721 = 0.324430 | 0.204882 + 0.116725 = 0.321607 |
| Grammar `alpha_lru_l2` | 0.193638 + 0.116721 = 0.310359 | 0.197731 + 0.116725 = 0.314456 |
| CPython `lhsq_anon_spatial` | 0.636143 + 2.665911 = 3.302055 | 0.627809 + 2.372284 = 3.000093 |
| CPython `alpha_lru_only` | 1.592096 + 1.753019 = 3.345116 | 1.575817 + 1.542265 = 3.118082 |
| CPython `alpha_lru_l2` | 1.537507 + 1.753019 = 3.290527 | 1.515613 + 1.542265 = 3.057878 |

On CPython at 171k, pointers saved 0.912892 BPB in recovery compared with anonymous grouping. The merged main stream cost 0.901364 more. The two effects nearly cancelled.

## What the decoder knows

Suppose a function first uses `a`, then `b`, then `a` twice. It sends `MISS MISS REC_1 REC_0` and the two literals `a b`. Reading the first pointer brings `a` to the front. Renaming both variables consistently leaves the event sequence unchanged. Byte pair encoding (BPE) can now learn one pattern across many names.

Closed tokens have their own codes. For an open token the encoder stores the last K distinct open tokens, most recent first. The decoder starts with the same empty list. Assume the two lists agree through a prefix. A closed code recovers its token directly. A rank selects the same list entry on both sides. A miss consumes the next literal. Both sides then apply the same move to the front and eviction rule.

This proves recovery by induction for every finite input. A reset follows a public position or a decoded closed marker. No cache snapshot is sent. The inverse rejects invalid ranks, redundant misses and leftover literals. The range consists of valid encodings.

For an injective renaming that preserves the open and closed sets and fixes closed symbols, the cache lists correspond entry by entry. Ranks and misses therefore agree.

Each BPE code expands to a fixed sequence of earlier codes. The decoder expands it, reads a literal only at each miss and stops at the declared original byte count. A hit costs zero extra identity bits. Predicting its rank still costs bits in the main stream. This tracks recent token identity. It cannot resolve lexical shadowing or tell whether two byte pairs are parts of the same identifier.

## An exact example

Fix the syntax and count only variable slots. In each scope choose a uniform ordered pair of distinct names from K = 2^q possibilities per name. Bind x then y and alternate them for R more slots in total, with R even. Reset at every scope. Write n = R + 2 and P = K(K-1). The following rates use shared codebooks and a known scope count, or a count whose cost per slot vanishes in the limit.

| Code | Main symbols per slot | Bits per original slot |
|:--|--:|--:|
| Direct q-bit names | 1 | q |
| One raw pair rule with q+1 bits per code | a = 1 - (n-1)/(nP) | (q+1)a |
| One anonymous template and independent q-bit literals | 1/n | q |
| One recency template and q-bit literals | 1/n | 2q/n |

The raw rule joins one ordered pair. It saves n/2 positions in one orientation and n/2 - 1 in the reverse orientation. All other pairs save nothing. Even B raw pair rules can affect at most 2B/P of scopes, since the first merge must join two original names. For fixed B and n the saving is of order 1/K². This argument depends on the alternating grammar. Common punctuation can change the result.

With capacity at least two, all P choices produce two misses then R copies of rank one. The canonical template and the anonymous template each collapse to one symbol with at most n-1 pair rules within a scope. A single possible template takes zero bits when the number of scopes is known. The anonymous code sends an extra Rq bits. At K = 64 and R = 8 the two rates are 6 and 6/5 bits per slot.

These are exact lengths for specified codes. The ideal joint entropy of the pair is log2(P), slightly below 2q because the second name must differ. A predictor that knows the reuse rule could recover those repeats even from anonymous slots. The extra cost belongs to the independent literal model. The GPU experiment learns probabilities and varies both reuse order and syntax.

### When the cache misses

A repeat hits exactly when fewer than K distinct other open tokens intervened since its previous use in the same chunk. Each new intervening identity moves it one rank back. For C passes over W distinct tokens in fixed cyclic order, the first pass misses W times. Later passes hit everywhere for W ≤ K and nowhere for W > K. The hit fractions are (C-1)/C and zero.

With a fixed q-bit literal the miss cost per access is q/C or q. A deterministic cycle can still have zero asymptotic entropy given its period. Under independent uniform draws from W names, a warm cache holds min(W,K) of them. When W > K a miss then leaves W-K equiprobable identities, with log2(W-K) bits of conditional entropy. A skewed stream can hit often even with W > K.

## What the benchmark counts

The CPython split and control dictionaries match the earlier run. Across 40 paired reruns, the largest change was about 0.00000117 BPB in the smaller anonymous model.

The four controls reuse the implementations from [the earlier study](https://github.com/Moissanite-Labs/weft/pull/523). Layer 1 predicts the original tokens. Raw merging uses 31 frequent pairs or triples and falls back to byte singles for some tokens. Entropy routing pools two of three inputs in the middle layers according to surprise. It still predicts every original token.

Anonymous grouping clusters tokens by their left and right neighbours. Its second head specifies the original token within each group. The two recency methods share one miss predictor. It sees the previous two original tokens. The decoder excludes closed tokens, resident names and the reserved start code. The two heads learn from independent samples. The two recency arms use the same miss samples for each seed.

All methods use a 64-bit byte count. CPython maps bytes at or above 127 to a marker. Four such bytes require 32 more bits in the test set. The report folds this overhead into the fiber column. With natural log losses M for the main stream and L for the local choices, the total is `((M + L) / ln(2) + 64 + 8 * escapes) / original_bytes`.

These are ideal model code lengths with shared trained weights, dictionaries and fixed settings. They exclude the cost of distributing a model and any finite precision coder overhead. The byte round trips exercise token encoding and decoding. The exact verifier also serialises an explicit end code and a two-bit literal per miss on a four-token alphabet.

The CPython split has 4,749,597 training bytes and 376,726 held-out bytes. Its 127 frequent byte pairs come from training only. The synthetic lexer treats each name as one token. CPython uses byte fragments, so an open token can be punctuation or part of a word. The 96-position model context and the 4,096-token source cache reset on different clocks. The two-token local history can cross a cache reset.

Each fit uses 320 updates. Counting dense matrix products and their gradients gives 2,138,088,407,040 operations at width 64 and 8,774,316,195,840 at width 208. The program checks each batch shape and perturbs future inputs to test causality. Equal matrix work can expose different amounts of original text per step. No weights are saved.

## Reproduce the checks

From this directory, the standard library checks cover the exact examples, the report and both GPU traces.

```sh
sha256sum -c SHA256SUMS
python3 -I -B check_exact.py
python3 -I -B verify_results.py
```

The exact check runs `verify_alpha_lru_exact_q.py` with `-I -B`, `-I -O -B` and `-I -B -W error`. All three outputs have SHA-256 `697fbee0bbc0d721db5bee91a9469471f01aa75f73edc8736bbe7d17b640be56`. It checks 131,070 round trips, 30 scope settings, 4,224 cyclic settings and eight invalid streams.

For CPU replay, use Python 3.12, NumPy 2.5.5, SciPy 1.18.1 and PyTorch 2.15.0+cu132. The source files must match the hashes in `benchmark.py` under `/usr/lib/python3.14`. Run `OPENBLAS_NUM_THREADS=1 python3 -I -B check_codecs.py`. It checks recovery of every original byte and uses a separate cache to verify each rank and miss context.

For a new GPU run use a separate copy. The launcher writes new data and replaces the traces. Set `HOST_GUARD` to the external `host_resource_guard.py` and `PYTHON` to the interpreter with these dependencies. The guard requires an idle GPU and at least 10 GiB available host memory. Each size runs separately with a 900-second timeout.

```sh
./run_guarded.sh
python3 -I -B verify_results.py --build
```

## RTX 3080 Laptop GPU

The meter reads device power and memory through the NVIDIA Management Library (NVML) about every 50 ms. It integrates power over elapsed time including preparation, training and scoring. Sampled device memory can miss brief spikes. PyTorch also records its peak allocation and checks for zero allocated bytes at exit. The last column comes from nvidia-smi after the process exits.

| Parameters | NVML samples | Seconds | Mean W | Wh | Device peak MiB | Torch peak MiB | Exit bytes | Post MiB |
|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| 171,136 | 2,629 | 135.724 | 71.857 | 2.709067 | 1045.1875 | 480.3379 | 0 | 2 |
| 1,514,656 | 3,299 | 169.711 | 72.977 | 3.440291 | 927.1875 | 348.5156 | 0 | 2 |

[Full per-seed results](STAGE1_VERDICT.json) include the calibration scores, codebooks for grouped and merged pointer events, input hashes, score counts, paired differences and telemetry checksums.
