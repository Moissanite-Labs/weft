# Layer-2 Discrete Super-Symbol Targets: A Preregistered Negative Result

Six controlled transformer arms on an RTX 3080 Laptop (8 GiB) testing two preregistered hypotheses about where next-token prediction loss lives: routing chunk boundaries by entropy spike, and replacing byte targets with factored discrete super-symbols. Both kill gates failed on both corpora. Everything is reported here with exact numbers, including the negative result.

## What this is

A four-block transformer (width 64, 171,136 trainable parameters per arm) predicts tokens from 96-position windows on two corpora: a synthetic 16-state grammar and CPython 3.14 standard-library source. Six arms share the same parameter count and the same dense FLOP budget (6,681,526,272 FLOPs per step), trained with five paired seeds (17, 29, 43, 71, 101). Two hypotheses were registered before any training run (see `PREREG.md`):

- **Gate 1 (entropy-spike routing):** cutting Layer-2 chunk boundaries after the more surprising token beats MI-aligned pooling and its exact reversed null by at least 0.01 BPB on one corpus.
- **Gate 2 (factored super-symbol head):** a Level-2 vocabulary of 31 MDL-ranked super-symbol codes plus passthrough singles, with a deterministic zero-parameter local decoder, beats the Layer-1 baseline by at least 0.02 BPB and its misaligned null by at least 0.01 BPB on one corpus.

## Arms

| Arm | What it does |
|---|---|
| `L1_baseline` | One byte per position after one round of byte-pair merging |
| `L2_mi_pool` | Middle blocks see PMI-pooled spans (train PMI >= 2 bits) |
| `L2_entropy_spike` | Same architecture; routing cut after the more surprising token |
| `L2_entropy_spike_null` | Exact negation of the entropy routing decision |
| `L2_factored_supersymbol` | 256-way head over the Level-2 Z stream; deterministic local decoder |
| `L2_supersymbol_misaligned_null` | Same, but the 31 codes ranked from misaligned (odd-offset) evidence |

## Results (test bits per byte, lower is better, 5 paired seed means)

| Arm | Grammar | CPython |
|---|---:|---:|
| `L1_baseline` | 0.988298 | 2.732526 |
| `L2_mi_pool` | 0.991487 | 2.686665 |
| `L2_entropy_spike` | 0.988161 | 2.683766 |
| `L2_entropy_spike_null` | 0.991487 | 2.677331 |
| `L2_factored_supersymbol` | 0.987050 | 2.755289 |
| `L2_supersymbol_misaligned_null` | 0.987790 | 2.759659 |

## Gate scorecard (registered margins)

| Gate | Required | Grammar | CPython | Verdict |
|---|---|---|---|---|
| 1a: mi_pool - entropy_spike | >= 0.01 | +0.003326 | +0.002899 | fail |
| 1b: null - entropy_spike | >= 0.01 | +0.003326 | -0.006435 | fail |
| 2a: L1 - factored | >= 0.02 | +0.001248 | -0.022763 | fail |
| 2b: misaligned_null - factored | >= 0.01 | +0.000740 | +0.004370 | fail |

Overall verdict: **FALSIFIED** (both gates fail on both corpora). The honest reading: entropy-spike routing ties the baseline on grammar and beats it by 0.049 BPB on CPython, but the reversed null beats the entropy rule on CPython too, so the specific routing rule is not the active ingredient. Factored super-symbols gain 0.0012 BPB on grammar (far under margin) and lose 0.0228 BPB on CPython. The misaligned null tracks the factored arm within 0.005 BPB everywhere, so the MDL code ranking is not what drives the small grammar gain either.

## Lossless codec audits (these passed)

Byte-exact round-trip `decode(Z) == original` on train and test, canonical re-encode idempotence, and online-boundary stability at 103 cut points all pass on both corpora and both factored arms. Softmax row sums stay within 1e-9 of 1, and reproduction deltas against the prior Layer-1/Layer-2 runs are under 4e-9 BPB. Grammar L2 test compression is 0.6489 of the Layer-1 stream (3.082 bytes per Z-token); CPython compresses to 0.9259 (1.743 bytes per Z-token). The codec machinery is solid; the learning hypotheses are what failed. See `WHY_PEEL.md` for the obstruction analysis.

## NVML telemetry (139.15 s wall, 19,200 steps, 120,729,600 tokens)

2,643 power samples at about 50 ms intervals, trapezoid integration, no idle subtraction: 69.99 W average, 9,739.8 J (2.7055 Wh) per run, 80.7 uJ per token (12,395 tokens per joule). Sampled device peak 813.19 MiB, torch peak allocated 217.80 MiB, and exit allocated CUDA bytes exactly 0. These are sensor estimates excluding CPU and system energy. Full trace: `receipts/layer2_super_symbol_nvml.csv`.

## Reproduction

CPU smoke test (no GPU needed), all three interpreter modes must give byte-identical stdout:

```bash
CUDA_VISIBLE_DEVICES="" python3 -I -B smoke_cpu.py        # SHA-256 946c93cd...
CUDA_VISIBLE_DEVICES="" python3 -I -O -B smoke_cpu.py     # identical
CUDA_VISIBLE_DEVICES="" python3 -I -B -W error smoke_cpu.py  # identical
```

Expected stdout SHA-256: `946c93cd6ade9c4558105efa4e4ed082015099cd95a3af247f3728878dc949e8` (SMOKE PASS, 8 groups). Full GPU run: `./run_guarded.sh exp_layer2_inversion.py` (pre-flight checks 10 GiB free and an idle GPU, 900 s timeout). The CPython corpus reads `/usr/lib/python3.14`; use the corpus hashes in `RESULTS.json` to detect drift. Verify file integrity with `sha256sum -c SHA256SUMS`.

## Provenance

`RESULTS.json` is the recorded run verdict with two identifier renames (top-level key and trace filename); no numbers were changed. It pins the SHA-256 of the exact scripts and preregistration that ran on the GPU: script `5e482b58ead5c0ef88f7196ebbe68cf0134e4b7ab944271adc3afb05f00d50a8`, runtime `44a4684ebda74d1dcf52792be4b8e659e24f75476b6229484f3bc78b814fef95`, preregistration `1428e0cd3a50068b94221e576c0bf74be488ce12a8fce8e7d615554867270314`. The `.py` and `.md` files shipped here are those same files with docstrings and internal identifiers cleaned for public posting; the cleaned copies reproduce the smoke test byte-for-byte (same stdout SHA-256 as above).

## Files

| File | What it is |
|---|---|
| `exp_layer2_inversion.py` | Six-arm experiment: training, eval, codec audits |
| `guarded_runtime.py` | Shared GPU guard, NVML power meter, result writer |
| `smoke_cpu.py` | CPU-only smoke test of all pipelines |
| `run_guarded.sh` | Pre-flight checks and timeout wrapper |
| `PREREG.md` | Preregistered hypotheses, arms, gates, resource contract |
| `RESULTS.json` | Full per-seed verdict from the recorded GPU run |
| `WHY_PEEL.md` | Obstruction analysis of the negative result |
| `receipts/layer2_super_symbol_nvml.csv` | Raw NVML power and memory trace |
| `SHA256SUMS` | SHA-256 checksums for all files |

## Scope and limitations

Small-scale controlled tests: a 171K-parameter model, 320 steps per fit, two corpora. Grammar offers under 0.01 BPB of headroom above the baseline (recorded before the runs), and the entropy routing rule degenerates there, so grammar alone cannot discriminate the routing arms. Nothing here implies anything about larger models or other compression mechanisms. The negative result is specific to the two registered hypotheses; the lossless codec layer is reusable as-is.
