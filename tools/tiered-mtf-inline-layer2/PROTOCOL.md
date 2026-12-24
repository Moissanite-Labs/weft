# Can a model save bits by seeing names alongside syntax?

The decoder keeps every name in the current file or function. It moves each name it reads to the front. The test asks whether merging short patterns around the most recent names helps predict the next code. The final update of each fit counts. There is no selection on test scores.

## Fixed comparison

Use the [recency study](https://github.com/Moissanite-Labs/weft/pull/524) at `5ccc6a06` for the two controls, byte splits, grammar, schedule and dense matrix budget. Keep the whole split as one stream for the controls. Reset the list on each of the 154 training files and 20 test files, or each of 30,000 training and 2,048 test functions. Use Python 3.12 name tokens except keywords, and the 64 grammar names.

Use ranks 0 to 7 directly, two hex digits for 8 to 255 and an escape with unlimited digits beyond that. First uses carry their spelling and a terminator. Fit up to 66 pair rules to training syntax and hot ranks. The null uses the same rules with a fixed permutation of the base symbols (seed 2026). Compare with no merges and with a separate predictor for spellings and rank digits.

Use seeds 17, 29, 43, 71 and 101. Fit four blocks with four heads and 96 positions for 320 updates. Match trainable parameters and dense matrix operations including backward passes within each size. Count all scored symbols, 64 bits for byte length and eight bits for each original byte at least 127. Divide natural log losses by ln(2) before adding side bits. Divide total bits by the original split length in bytes.

## Decision rules

1. Every method must recover every training and test document before fitting. On held-out CPython require at least 70% hot plus warm hits among name occurrences and at most 0.65 merged main symbols per original token. Count ranks above 255 separately. Report the full inline length as well.
2. At 1,514,656 parameters on CPython require mean savings of at least 0.03 bits per byte over direct prediction with paired two-sided Student p below 0.01 against zero. Also require at least 0.03 over the shuffled control.
3. At that size require a lower CPython mean than entropy routing.
4. Require a lower mean than inline coding without merging on both corpora. Report each scale and require both for the joint result.
5. Require a lower CPython mean than separate prediction. Report each scale and require both for the joint result.

The last two comparisons have no specified margin or significance threshold. All five checks must pass for a positive result.
