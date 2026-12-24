# Preregistration: Layer-2 discrete super-symbol inversion

Registered before any training run. This is an identifier-cleaned copy for public posting; the original file SHA-256 `1428e0cd3a50068b94221e576c0bf74be488ce12a8fce8e7d615554867270314` is pinned in `RESULTS.json`.

Source: a prior experiment surprise (reversed null beat MI-aligned Layer-2 hidden pooling). Local guarded RTX 3080 only. One primary comparison per corpus, no checkpoint selection, no cross-corpus averaging. Fixed before any training run.

## Budget and data (inherited exactly from the prior Layer-2 experiment)

Width D=64, 4 blocks, 4 heads, V=256 with BOS=255, T=96 reset windows, 320 steps, fused AdamW lr .003 wd .01, 16-step warmup times cosine to 10 percent, FP32 tensors with TF32 allowed. Paired seeds 17, 29, 43, 71, 101. Dense ledger 6B[sum_blocks(8 D^2 L + 2 D L^2) + T D V], 2 FLOPs per MAC including QK, AV and both adjoints, excluding pointwise ops, lookups, routing, quantiser, optimiser, preprocessing and eval. B=59 at lengths 96,96,96,96 equals B=72 at lengths 96,64,64,96: 6,681,526,272 FLOPs per step, 2,138,088,407,040 per fit. Every arm carries exactly 171,136 trainable scalars. Grammar: stationary cyclic 16-state chain, seeds 2026/2027, 2,880,000 train and 196,608 test bytes, entropy rate 23/24 BPB. CPython: top-level /usr/lib/python3.14 modules train, email package test, ASCII projection min(127,x), disjoint files, 4,749,597 train and 376,726 test bytes. Layer 1: 48 grammar digraphs or top-127 train byte bigrams, one simultaneous round, leftmost greedy, round-trip checked.

## Arms (six runs, five commissioned names plus the Gate-1 reversed null)

1. L1_baseline: the prior experiment's Layer-1 chunk arm unchanged. B=59, all four blocks at 96.
2. L2_mi_pool: the prior experiment's Layer-2 rechunk arm unchanged. B=72, middle blocks at 64, train PMI >= 2 bits routes 01|2 vs 0|12, binary product VQ at +/-0.8 with straight-through gradient, full-resolution skip.
3. L2_entropy_spike: identical compressed architecture and budget. Routing only changes: cut immediately after the more surprising of the triple's first two tokens. Surprise s(t|prev) = -log2((count_train(prev,t)+1)/(rowcount_train(prev)+256)) on the Layer-1 train stream; rows with zero counts (BOS) back off to add-1 unigram. left = s(b|a) > s(a|prev), prev is the previous triple's third token (BOS before the first triple), s(BOS)=0. Ties cut after a. All statistics train-only and causal.
4. L2_entropy_spike_null: exact negation of arm 3's routing decision, same architecture, same budget.
5. L2_factored_supersymbol: Level-2 MDL grammar over the Layer-1 token stream, fixed vocabulary layout: 128 byte singles 0..127, 96 passthrough singles 128..223 for the most frequent Layer-1 merge codes by train token count (all that exist if fewer), 31 super-symbol codes 224..254, BOS 255. Super-symbol candidates are all Layer-1 bigrams and trigrams observed in train; rank by MDL gain count*(length-1), ties by pattern tuple ascending; take 31. Encoder: leftmost greedy longest match (trigram before bigram); an unmatched Layer-1 byte single passes through; an unmatched passthrough merge code emits its single; any other unmatched merge code emits its two constituent bytes as singles. Local decoder: the deterministic dictionary, a point mass, zero nats, zero parameters. Upper model: the identical 4-block width-64 Transformer with 256-way head over the Z stream, B=59, L=96. Total BPB = upper NLL nats / (ln 2 * original held-out byte count). Each Z scored exactly once from shifted reset 96-windows, tail included. Design rationale measured on train before registration: a pure 127-pair Level-2 dictionary without passthrough expands unmatched merge codes to two bytes and makes the Z stream LONGER than L1 on CPython (1.11x train), so passthrough singles are required for the intervention to shorten credit depth at all.
6. L2_supersymbol_misaligned_null: identical architecture, vocabulary layout, passthrough selection, encoder, decoder and budget; the 31 super-symbol codes are ranked from odd-offset Layer-1 bigram and trigram counts only (misaligned evidence), applied by the same canonical greedy scan.

## Mandatory lossless normalization audit (per corpus, per factored arm)

Byte round-trip decode(Z_train)==train and decode(Z_test)==test exactly; canonical re-encode idempotence encode(decode(Z))==Z; double-precision softmax row sums within 1e-9 of 1; scored token count equals len(Z_test) with each position scored once; local factor nats exactly 0 so total nats equals upper nats; encoder online-boundary stability at 96 plus 7 cut points (segments whose longest-match decision window closes strictly before the cut never change under suffix extension; the pending window is 2 tokens because trigram matches look ahead 2); model suffix-perturbation probe gives exact prefix equality at all 96 cut points. Any failure aborts the run.

## Kill gates (paired seed means, two-sided 95 percent Student intervals over 5 seeds)

Gate 1, per corpus: mean paired (L2_mi_pool - L2_entropy_spike) >= 0.01 BPB AND mean paired (L2_entropy_spike_null - L2_entropy_spike) >= 0.01 BPB. Gate 1 passes overall if at least one corpus meets both margins; both corpus results are reported. Grammar headroom caveat recorded in advance: the prior experiment's realised oracle floor leaves under 0.01 BPB above L1, and on grammar the entropy rule degenerates toward the reversed-MI rule, so grammar alone may be unable to discriminate.

Gate 2, per corpus: mean paired (L1_baseline - L2_factored_supersymbol) >= 0.02 BPB AND mean paired (L2_supersymbol_misaligned_null - L2_factored_supersymbol) >= 0.01 BPB. Gate 2 passes overall if at least one corpus meets both margins (commission: Grammar and/or CPython).

Overall verdict PASS if Gate 1 or Gate 2 passes; FALSIFIED if both fail, with a written peel of the obstruction. Reproduction deltas against the prior experiment's L1 (2.73252572 code, 0.98829751 grammar) and L2 (2.68666518 code, 0.99148656 grammar) are reported, not gated.

## Telemetry and resource contract

host_resource_guard.py --exec --min-mem-gib 10 --require-gpu-idle --timeout-seconds 720, PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True, venv aletheia-gpu, -I -B. NVML power sampled about every 50 ms, trapezoid integration, no idle subtraction. Peak allocated and sampled device memory under 6 GiB (6144 MiB). Exit allocated CUDA bytes exactly 0. Verdict fsynced before teardown. All writes inside this workspace, mode 0600 (scripts 0700). Independent exact int/Fraction verification in three interpreter modes with bit-identical stdout SHA-256.
