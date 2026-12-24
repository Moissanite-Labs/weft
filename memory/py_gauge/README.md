# Gauge memory: confound controls and discounted lexical cache

This module packages the controls and the discounted lexical memory used to
test whether a document-scoped cache really stores document-specific
information. It is pure standard library Python with no trained weights, no
corpus files, and no accelerator requirement.

## What is in here

| File | Purpose |
|---|---|
| `codec.py` | Byte-preserving units, barrier-safe merge counting, bits per byte accounting |
| `gauge.py` | Discounted Pitman-Yor memory with constant-time point queries and an independent oracle |
| `receipts.json` | Compact verified measurements from three fixed seeds |
| `test_py_gauge.py` | Deterministic CPU oracle, prefix causality, merge rejection, and receipt checks |
| `SHA256SUMS` | Checksums of the packaged files |

The memory uses discount 0.5, concentration 10.0, and recency decay 0.97.
A barrier translation replaces every forbidden symbol with an end marker before
adjacent pair counting, so a merge can never join two symbols across a barrier.

## Verified results

The receipts record 2 of 4 formal gates passing. This pillar fails its original
promotion criteria overall.

All numbers are in bits per byte (BPB), where lower is better. English and code
results are given in that order. The three seeds are 17, 29, and 43.

| Benchmark gate | Result | Measured outcome |
|---|---|---|
| Beyond-window confound control | PASS | Sliding cache beats stride-one static window by 0.2396 English and 0.3599 code BPB; an equal-byte unrelated cache swap drops the sliding advantage to -0.3674 and -0.1444 BPB, leaving 89.80% English and 73.20% code of the gain as document-specific |
| Gauge-safe pair merging | PASS | Translating barriers before pair counting flips the code loss from -0.0766 / -0.0332 to +0.0621 / +0.0217 in both scopes, while English stays +0.0929 / +0.0598 |
| Cold start with discounted memory | FAIL | 2.9595 / 2.3536 BPB versus ceilings of 2.7236 / 2.4565; the tied 2048-unit embedding budget takes 19.59% of the total parameter budget against 69.46% for the static window baseline |
| Full documents with discounted memory | FAIL | 2.4145 / 1.9755 BPB beats static sliding 2.6965 / 2.4084 and document-scoped merging 2.4779 / 2.0787, with per-document paired p = 8.94e-72 English and p = 1.54e-28 code, but misses both full-document ceilings by +0.04149 English (2.373) and +0.00446 code (1.971) BPB, and fails the three-seed p < 0.001 gate |

The unrelated cache swap still beats an empty cache by 0.0691 English and
0.1661 code BPB, so the collapse is incomplete and a residual generic prior
remains (10.20% English and 26.80% code of the sliding gain). The paired
seed test uses two-sided Student t with two degrees of freedom and a critical
value of 31.60. No trained weights are included (`WEIGHTS=0`).

## Checks

The green CPU CI runs these three interpreter modes. It checks the implementation
against its oracles and cross-checks the receipts. It does not rerun the live
benchmark or the latency measurements, so it is not a full GPU benchmark promotion.

```bash
CUDA_VISIBLE_DEVICES="" python3 -I -B test_py_gauge.py
CUDA_VISIBLE_DEVICES="" python3 -I -O -B test_py_gauge.py
CUDA_VISIBLE_DEVICES="" python3 -I -B -W error test_py_gauge.py
sha256sum -c SHA256SUMS
```
