# Fast weights: streaming ridge with multi-scale decay

This module implements causal chunked ridge updates with per-head exponential
decay. It is pure standard library Python with no trained weights, no corpus
files, and no accelerator requirement.

## What is in here

| File | Purpose |
|---|---|
| `ridge.py` | Chunked boundary mixer, explicit Gram-sum oracle, decay helpers |
| `receipts.json` | Compact verified measurements from three fixed seeds |
| `test_fast_weights.py` | Deterministic CPU oracle, prefix causality, fault and receipt checks |
| `SHA256SUMS` | Checksums of the packaged files |

The decay factors are `(0.25, 0.70, 0.96)` per head, with a chunk size of 128
tokens. At that chunk size the corresponding write half-lives are about 64,
249, and 2173 tokens. Each chunk reads only states written by strictly earlier
chunks; the first and trailing chunks are masked.

## Verified results

The receipts record 2 of 4 documented outcomes passing and 1 of 4 formal gates
passing. Both PASS rows below are documented outcomes. This pillar fails its original
promotion criteria overall.

All numbers are in bits per byte (BPB), where lower is better. The three seeds
are 17, 29, and 43. Positive language-model gains mean lower loss.

| Documented outcome | Result | Measured outcome |
|---|---|---|
| Isolated multi-scale decay with position encoding kept | PASS | Pure ridge 3.171 to 2.7470 mean BPB, a gain of 0.424 BPB; 2 of 3 seeds clear 2.770 |
| Combined repair with position encoding removed | FAIL | Mean 3.2916 BPB; removing position encoding alone gave 3.5132 BPB |
| Hybrid language model at 4096 bytes | FAIL | Mean gain 0.0190 BPB overall and 0.0201 after position 512 against a 0.05 target; 1 of 3 seeds meets both targets |
| Correlated identifier recall | PASS | 99.49% hybrid against 0.39% windowed attention and 0.86% a recurrent state baseline; 0.43% when definition values are shuffled |
| Mixer forward and backward latency at 8192 tokens | FAIL | Chunk boundary 6.56 ms versus full ridge 22.13 ms, a 3.5x cut; still 1.65x an optimized attention kernel against a 1.35x limit |

The recall test uses 48 identifiers at cosine similarity 0.80, with queries at
positions 2049 through 4095 and 24576 queries per seed. The latency gap remains
because the chunk loop launches from Python even though it uses roughly eight
times fewer arithmetic operations than full attention. No trained weights are
included (`WEIGHTS=0`).

## Checks

The green CPU CI runs these three interpreter modes. It checks the implementation
against its explicit oracle, prefix causality, planted faults, and receipt values.
It does not rerun the language-model benchmark or the latency measurements, so it is
not a full GPU benchmark promotion.

```bash
CUDA_VISIBLE_DEVICES="" python3 -I -B test_fast_weights.py
CUDA_VISIBLE_DEVICES="" python3 -I -O -B test_fast_weights.py
CUDA_VISIBLE_DEVICES="" python3 -I -B -W error test_fast_weights.py
sha256sum -c SHA256SUMS
```
