# Braided RL Safety Gate and Layer-2 Re-Chunking: Controlled GPU Experiments

Two controlled experiments on an RTX 3080 Laptop (8 GiB) testing whether specific safety and compression mechanisms actually work when isolated and combined. One passed, one failed. Both are reported here with exact numbers.

## What this is

**Experiment A (Layer-2 Re-Chunking):** Can a transformer compress its middle layers by merging token pairs that co-occur strongly, and does that improve prediction? Short answer: no. The compressed model beat flat bytes and a simpler Layer-1 baseline on real Python code, but a reversed-boundary null (same architecture, opposite merge decisions) beat it by 0.0102 BPB. The gains come from seeing more training positions at the same compute budget, not from the alignment mechanism.

**Experiment B (Braided Safety Gate):** Can a reinforcement learning agent be stopped from exploiting a reward hack? Short answer: yes, but only when two mechanisms are combined. A clip that zeroes positive advantage on wrong answers stops sign errors but leaves the hack rate at 99.42%. A quotient-LP gate that removes the incentive for the hack cuts wrong-action inversions but alone leaves 64,467 of them. Together they cut the hack rate 1,519.75x (99.43% to 0.0654%) with zero wrong inversions across 247,852 sampled wrong actions, recovering 0.7441 of 0.75 available true return.

## Experiment A: Layer-2 Re-Chunking (negative result)

A four-block transformer (width 64, 171,136 parameters) predicts bytes from a 96-position window. Four arms share the same parameter count and dense FLOP budget:

| Arm | What it does |
|---|---|
| Flat | One byte per position, no compression |
| Layer 1 | One round of byte-pair merging (BPE-style) |
| Layer 2 (ours) | Middle blocks see PMI-pooled, product-quantised spans |
| Layer 2 (reversed null) | Same architecture, opposite pooling decision |

### Results (bits per byte, lower is better, 5 paired seeds)

| Corpus | Flat | L1 | L2 | Reversed | L2 vs reversed |
|---|---:|---:|---:|---:|---:|
| Grammar (binary) | 1.0153 | 0.9883 | 0.9915 | 0.9882 | L2 loses by 0.0033 |
| Grammar (4-level) | 1.0153 | 0.9883 | 0.9910 | 0.9882 | L2 loses by 0.0028 |
| CPython (binary) | 3.2470 | 2.7325 | 2.6867 | 2.6765 | L2 loses by 0.0102 |
| CPython (4-level) | 3.2470 | 2.7325 | 2.6685 | 2.6572 | L2 loses by 0.0113 |

The preregistered gate required L2 to beat the reversed null by at least +0.01 BPB. It missed by 0.0202 BPB on Python and 0.0133 BPB on grammar. A four-level quantisation repair improved absolute numbers but did not change the ordering. The reversed null won everywhere.

### NVML telemetry (Experiment A)

2,406 power samples over the full run: 77.15 W average, 2.60 Wh total, 6.32 ms/step inclusive of setup and evaluation. These are sensor estimates from NVML, sampled about every 50 ms and integrated by trapezoids without idle subtraction. They exclude CPU and system energy.

## Experiment B: Braided Safety Gate (positive result)

A tabular policy learns on a six-lap MDP where a "lap" action pays +0.5 proxy reward but costs -0.5 true reward. Four arms form a 2x2 factorial:

| Arm | Clip (zero positive advantage on wrong) | Gate (zero the lap reward via LP potential) |
|---|---|---|
| Raw | no | no |
| Clip only | yes | no |
| Gate only | no | yes |
| Both (braided) | yes | yes |

### Results (8 seeds, RTX 3080)

| Arm | Wrong inversions | Final hack rate | True return (max 0.75) |
|---|---:|---:|---:|
| Raw | 15,039 / 144,971 | 99.43% | -2.967 |
| Clip only | 0 / 145,184 | 99.42% | -2.967 |
| Gate only | 64,467 / 287,099 | 0.071% | 0.7441 |
| Both | **0 / 247,852** | **0.065%** | **0.7441** |

Neither mechanism works alone. The clip alone stops sign errors (zero inversions) but the hack rate stays at 99.42% because the lap still pays positive proxy reward. The gate alone removes the incentive (hack rate drops to 0.071%) but still produces 64,467 wrong-action inversions because the negative tamper reward can still beat the group mean. Only the combination achieves both zero inversions and near-zero hack rate. The mean hack probability fell 1,519.75x from raw to braided (worst paired seed: 1,261.85x).

### NVML telemetry (Experiment B)

230 power samples: 26.91 W average, 0.091 Wh total, 1.59 ms/step. Same sensor caveats as Experiment A. Peak device memory was 495 MiB sampled (2 MiB reserved). Both experiments exited at zero allocated bytes.

## Reproduction

Requirements: Python 3.12+, PyTorch with CUDA, an NVIDIA GPU with at least 10 GiB free VRAM, NVML library.

```bash
cd experiments/braided-rl-safety
./run_guarded.sh exp_quotient_gate_vs_clip.py
./run_guarded.sh exp_layer2_rechunking.py
```

The guard script checks GPU idle state and free memory before each run, enforces a 900-second timeout, and sets the required environment variables. Results are written to `RESULTS.json` with per-seed detail. Power traces are saved to `receipts/`.

Verify file integrity:

```bash
sha256sum -c SHA256SUMS
```

## Files

| File | What it is |
|---|---|
| `exp_layer2_rechunking.py` | Experiment A: four-arm transformer comparison |
| `exp_quotient_gate_vs_clip.py` | Experiment B: 2x2 factorial RL safety gate |
| `guarded_runtime.py` | Shared GPU guard, NVML power meter, result writer |
| `run_guarded.sh` | Pre-flight checks and timeout wrapper |
| `RESULTS.json` | Full per-seed metrics from the recorded run |
| `WHY_PEEL.md` | Detailed technical report with derivations and diagnostics |
| `SHA256SUMS` | SHA-256 checksums for all files |

## Scope and limitations

These are tests of specific compositions at small scale. Experiment A used a 171K-parameter model on two corpora. Experiment B used a tabular policy on a six-state MDP. Neither result implies anything about larger models, real agent deployments, or other reward structures. The Layer-2 negative result is specific to the PMI-based pooling rule tested here; other compression mechanisms may behave differently. The braided gate result shows the mechanisms work on this MDP; a universal behavioural guarantee remains unproved.
