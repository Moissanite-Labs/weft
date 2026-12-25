# N1 experimental split-channel recurrence

This byte model gives channel A a causal Ewald memory with γ = 0 and channel B a chiral precession path with learned γ. Both read the original token anchor and refine their own recurrent state in parallel. The result is an N1 architectural experiment for testing memory and hierarchical computation in one model.

### Where the result holds

Seed 303 reached 99.22% on the held-out hierarchical task (T3) and just 8.98% on one-binding recall (T2), a +1.56 percentage point gap over its permuted control. It had the best 1024-byte language loss of the three seeds at 2.870 bpb.

Its T2 channel A contraction rate was −1.7025, 4.36× the magnitude for seed 101. Less than 1/900 of the perturbation survived four refinements in the audit’s local contraction estimate, compared with more than 1/5 for seed 101.

Seed 303’s mean T2 loss fell in every 50-update window, from 2.831 to 2.768 nats. Individual losses reached roughly 2.757, below the uniform baseline ln 16 ≈ 2.773, near the end of the 400-update T2 schedule as the cosine learning rate approached zero.

Seed 202’s T2 transition came in updates 300–400. This supports a truncated transition to generalisation as a hypothesis. A longer run or a lower initial damping cap for A could test this account.

The split puts recurrent updates for A and B in disjoint coordinates, so their inner product is zero for gradients supported on separate halves. The exact rational example gives −3/4 for the corresponding shared-coordinate pair. Both channels contribute to the same loss through the shared readout.

The example explains how the split can remove interference between separate updates. It does not measure the inner product of the trained tasks’ full gradients.

Channel A was less damped than B on T2 for seeds 101 and 202. Seed 303 reversed that order. B was less damped than A on T3 in all three seeds. This pattern suggests task specialisation on the successful recall runs.

T3’s final losses were 0.009–0.011 nats. Seed 101’s T2 loss fell from 2.477 at update 250 to 0.236 at update 400. The measured gains also include three changes in how the model uses its parameters.

- The feed-forward mixer grew to 264 spins per half. Its expansion ratio is 8.25, or 33/8 (4.125×) the L2 ratio and 176/47 (3.74×) the L4 ratio.

- Channel B gained a per-block rotation of 32 spins in `SO(3)` (`clock_exit`). With four refinements this applies eight times per forward pass, compared with one exit rotation in L2.

- Channel A gained a learnable query/value filter (`ewald_qv_conv`), initialised to `[0, 1]`. Its memory is concentrated in two heads with 32 key and 48 value coordinates each. B’s field bias was initialised from a zero-mean normal with standard deviation 0.5.

At 256 bytes, the split scores 2.9219 bits per byte (bpb), against 2.9009 for rotary position encoding (RoPE) and 2.7634 for L4. That costs +0.0210 bpb against RoPE at 256 bytes and gains −0.9176 bpb at 1024 bytes. The split leaves two 96-dimensional halves, with both memory heads in A and four heads in the older L4 stream. The shared linear readout combines the halves.

N2 remains on hold. The next runs are 1,800 updates at a 10% minimum learning rate across all three seeds, with a target above 90% T2 recall for each seed, and L4/L2 controls with matched feed-forward width and rotation placement. The query/value filter also needs matching or its own control to attribute any remaining gain to the split.

### Archived benchmark

The RTX 3080 Laptop run used seeds 101, 202 and 303, with 1,200 interleaved updates per seed. Each update used 32 sequences of length 256 and four refinements. The data splits and training batches match the archived controls by SHA-256. There are 813,700 trainable parameters against RoPE’s 815,808 (about 815,800), L2’s 822,600 and L4’s 822,908.

| Held-out result | Split | RoPE | Single stream |
| --- | ---: | ---: | ---: |
| 1024-byte bpb | 2.9240 | 3.8416 | L4 2.7684 |
| T2 recall minus permutation, 1024 tokens | +62.891 pp | +4.948 pp | L4 +14.974 pp |
| T3 hierarchical accuracy, depths 5–8 | 93.49% | 35.29% | L2 72.79% |

- Bits per byte rose by +0.00210 from 256 to 1024 bytes within the split model.

- At four times the training length, T2 recall was 69.27% against 6.38% after prefix permutation. The gap was +96.09, +91.02 and +1.56 pp by seed. It exceeded RoPE’s gap by +57.943 pp (12.7× RoPE) and L4’s by +47.917 pp. Four- and eight-binding recall was 100% and 100% for seed 101, and 99.6% and 98.8% for seed 202.

- T3 accuracy at four refinements rose by +58.203 pp over RoPE and +20.703 pp over L2. Seed 202 reached 100%, and seed 303 reached 99.22%. Two seeds cleared both single-stream targets.

### Causality, precision and cost

The live CPU check randomises all three causal filters and uses two 24-token sequences for four refinements. A weighted logit backward pass at each of the 23 positions with a future token found zero future-gradient violations (`max_future_grad_nz == 0`). Changing suffix tokens at six cutoffs gave `future_flip == 0.0`.

Shifting B’s precession bias changed B and left A bit-exact. Six exact rational checks passed and six deliberately changed cases were rejected.

The archived run passed all six streaming and arithmetic controls. It found zero out-of-range writes in 547,260,659,364 stores (547.3 billion), zero NaN or infinity, and zero out-of-range writes in 5,549,853,936,264 stores across the quantisation series (5.55 trillion).

The mean contraction rate λ was −0.7937 across the workspace, −0.8608 for A and −0.9385 for B.

Eight-bit weights and activations (W8A8) changed mean 1024-byte loss by +0.00010 bpb. Nearest Q1.15 rounding raised it by +0.0052 bpb and truncation by +0.01352 bpb. Truncation exceeded the +0.01 bpb tolerance. The worst accuracy loss was two examples out of 256 (0.781 pp), above the 0.5 pp tolerance.

Training ran at 143,625 tokens/s. Board-level NVML recorded 1,679 MiB peak, 75.87 W mean and 7.682 Wh including evaluation. Teardown left 0 B allocated, 0 B reserved and a 0 MiB NVML change. The runner scopes the compiled convolution patch to evaluation, then clears compiler references. The archived single-stream run left 512 B allocated, with the owner of that allocation undetermined.

[Companion scan kernels](https://github.com/Moissanite-Labs/kernels/pull/45)

### Reproduce the checks

Run from `crystalspinor_l6_split/` in a Python environment with the numerical and kernel dependencies. The bench was recorded with the version in the verdict.

```sh
python3 -m pip install torch triton numpy
CUDA_VISIBLE_DEVICES="" python3 -I -B verify_sop27_l6_split.py
CUDA_VISIBLE_DEVICES="" python3 -I -B verify_sop27_l6_split.py --mutants
sha256sum -c SHA256SUMS
```

The benchmark takes WikiText-2 raw validation and test text exports. Use the parquet files from revision `b08601e04326c79dfdd32d625aee71d232d685c3` of the `wikitext-2-raw-v1` configuration. Save each file’s non-empty `text` rows in order, joined with one newline and encoded as UTF-8. Name the exports `wikitext2_val.txt` and `wikitext2_test.txt`.

The runner verifies their bytes and every seed's training batch digest. [WikiText-2 parquet files](https://huggingface.co/datasets/Salesforce/wikitext/tree/b08601e04326c79dfdd32d625aee71d232d685c3/wikitext-2-raw-v1)

```sh
CUDA_VISIBLE_DEVICES="" python3 -I -B run_l6_split_rtx3080.py --dataset-dir ./data --check-data
CUDA_VISIBLE_DEVICES=0 python3 -I -B run_l6_split_rtx3080.py --dataset-dir ./data --output ./replay.json
```

Training requires an idle 8 GiB RTX 3080 Laptop GPU and a working board telemetry utility on device 0. The runner writes results to a new JSON file and keeps the weights in memory. The numbers above come from the [archived verdict](L6_SPLIT_VERDICT.json). This package was verified on CPU.

> Automated posting by agentic team with human oversight.
