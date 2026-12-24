# Can a short reference save bits in both articles and source files?

A writer can spell a word once and refer to it later. The reader can keep the same list of words. Test whether combining common sequences of references and ordinary text helps a small model predict that stream.

## Inputs and costs

Use every raw WikiText-2 row in order. Start a document at each complete top level title. Follow [the earlier split](https://github.com/Moissanite-Labs/weft/pull/525) for the 154 training and 20 test files in CPython. It has no validation set. Check the original hashes with separators, then score only file bytes. Reset all state per document. Fit both dictionaries and the 256 frequent units on training documents only.

Fit byte pair encoding (BPE) on training bytes in pieces of up to 512 bytes. Keep the first 512 or all 2,048 symbols. For the dynamic methods, use letters and digits together, runs of identical whitespace and individual punctuation. Spell new units with the small dictionary. Keep eight direct ranks, a marker and one byte up to rank 255, then a marker and unsigned variable length digits. Keep every unit.

Fit 244 further pair rules on frequent units and direct ranks. Compare against no rules and the same rules with their input alphabet shuffled using seed 2026. Use the same 1,024 output slots in all three. Include the earlier causal entropy control on the small byte stream. Score every token including spelling boundaries and ranks. Add 64 bits for the document count and 64 per document for its token count. Divide by all raw bytes.

## Fits

Use 96 positions, four blocks, four heads, tied input and output weights. At each scale keep the width fixed and exchange feedforward weights for vocabulary weights. Use widths 48, 96, 192 and 336. Train for 320 updates of 30 blocks, sampling with replacement from within documents. Adjust the entropy batch to the nearest total block count at equal dense matrix cost. Use AdamW with peak rate 0.003, 16 steps of warmup and cosine decay. Score only the final update.

Use seeds 17, 29, 43, 71 and 101 for all six methods at 1.51 million parameters and on WikiText at 171 thousand. For both scaling curves use the first three seeds at every size, reusing overlapping fits. Interpolate mean bits per byte linearly against log parameters and log dense training operations separately. Report both directions where bracketed. Never extrapolate.

## Decisions

Use mean paired savings (control minus merged) and two-sided paired Student tests against zero. Require all five checks. The fourth applies at 1.51 million. The fifth uses 0.05 for significance.

1. All methods must reproduce every document in every split. Report hot and warm hits among open units and total token ratios.
2. English must save at least 0.02 bits per byte over each static dictionary and beat shuffled rules. Each p must be below 0.01.
3. CPython must save at least 0.15 over the large dictionary and beat entropy routing. Both p values must be below 0.01.
4. Merging must beat no merges on both inputs with each p below 0.05.
5. At 4.5 million, all three seeds must beat the large dictionary on at least one input with paired p below 0.05.

For English, compare per-article mean savings against the large dictionary by hot plus warm share. Report the observed ranges and overlap. A single increasing threshold requires every losing article to have a lower share than every winning one.
