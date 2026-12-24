# Why-Peel: Layer-2 Discrete Super-Symbol Inversion

## What was tested

Two preregistered hypotheses about where next-token prediction loss lives:

1. **Gate 1:** routing Layer-2 chunk boundaries by entropy spike (cut after the more surprising of the first two tokens of a triple) beats MI-aligned pooling and its reversed null by at least 0.01 BPB on at least one corpus.
2. **Gate 2:** a factored discrete super-symbol target head (31 MDL-ranked Level-2 codes plus passthrough singles, deterministic point-mass local decoder) beats the Layer-1 baseline by at least 0.02 BPB and its misaligned null by at least 0.01 BPB on at least one corpus.

## Result

Both gates fail on both corpora (grammar and CPython), so the registered verdict is FALSIFIED. Exact numbers are in `README.md` and `RESULTS.json`.

## Peel: why the hypotheses failed

1. **Grammar has almost no headroom.** The preregistration recorded in advance that the realised oracle floor leaves under 0.01 BPB above the Layer-1 baseline on grammar, and the CPU smoke test confirms the entropy rule degenerates there (left-cut fraction 0.031, 0% agreement with the MI rule on deterministic triples). Grammar cannot discriminate routing arms. Only CPython can, and there the reversed null (2.677331) beats the entropy rule (2.683766), so the specific routing rule is not the active ingredient. Any boundary perturbation of this size moves CPython BPB by roughly 0.05, dwarfing the 0.003 to 0.006 differences between routing rules.
2. **Factored super-symbols trade credit depth against alphabet fragmentation.** On grammar the Z stream compresses to 0.649 of the Layer-1 length and the factored arm gains 0.0012 BPB, far under the 0.02 margin. On CPython the Z stream barely compresses (Z/L1 = 0.926) and the factored arm loses 0.0228 BPB: the 256-way head must now model super-symbol identities that occur once or twice, and the deterministic local decoder contributes zero nats but also zero smoothing.
3. **The misaligned null tracks the factored arm** within 0.004 to 0.005 BPB on both corpora, so the MDL ranking of the 31 codes is not what drives the (small) grammar gain either.

## What survives

The lossless codec layer is solid: byte-exact round-trip, canonical re-encode idempotence, and online-boundary stability at 103 cut points all pass on both corpora and both factored arms, with reproduction deltas under 4e-9 BPB against the prior Layer-1/Layer-2 runs. The negative result is about the learning hypotheses, not about the codec machinery, which is reusable as-is.

## Reproduction

- CPU smoke (no GPU): `CUDA_VISIBLE_DEVICES="" python3 -I -B smoke_cpu.py` in all three interpreter modes; byte-identical stdout SHA-256 `946c93cd6ade9c4558105efa4e4ed082015099cd95a3af247f3728878dc949e8`.
- Full GPU run: `./run_guarded.sh exp_layer2_inversion.py` (pre-flight GPU checks, 900 s cap); the verdict writes to `RESULTS.json` with the NVML trace in `receipts/`.
