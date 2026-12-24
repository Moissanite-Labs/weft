# Test fixed before training

Can recent repeats save enough bits to pay for the names we still need to send? Compare all six methods at both budgets. Use the final step of every fit. No test selection or retuning.


* Use the split, byte pair codes, controls and training schedule from [the grouping study](https://github.com/Moissanite-Labs/weft/pull/523). Train on top-level Python modules in the system Python 3.14 library. Test on its email package. Check both raw and projected hashes. Every method pays 64 bits for original length and eight bits for every byte mapped to DEL, including DEL itself.

* Generate 30,000 training functions and 2,048 test functions with independent seeds 2026 and 2027. Draw two distinct parameters uniformly from 64 names. Each occurs three to six more times in a guard, arithmetic and a return expression. Choose operators and reuse order at random. Use a fixed lexer. The anonymous control uses eight groups here and sixteen on CPython.

* Start each cache empty at each function or each 4,096 source tokens. Closed tokens leave it unchanged. A hit sends its rank. A miss sends one literal. Use all fixed syntax as closed tokens on the grammar. On source try the 16, 32 or 64 most frequent training tokens. Try capacities 16, 32 and 64 where the closed set, pointers and miss fit in 127 symbols. One slot is reserved for start.

* Choose once per corpus for both pointer arms and sizes. Fit on the first 90% of training tokens and minimise the sum of two add-one bigram code lengths on the remaining 10%. Score unmerged events given the previous event and miss identities given the preceding original token. Break ties by smaller closed set then smaller cache.

* Refit counts on all training data. Merge the most frequent adjacent pair repeatedly to fill 127 slots, breaking ties by ascending pair. Replace left to right. Allow merges across cache resets as the decoder resets on expanded tokens.

* Allocate half of the embedding and output budget to each of the two heads for the last three arms. Sample equal numbers of macro and local targets independently. The anonymous head predicts every token within its group. The pointer head predicts only misses from the two preceding decoded tokens and excludes closed and cached tokens. Use the same miss samples with and without merging.

* Use four blocks, four heads, width 64 or 208, context 96, 320 updates and seeds 17, 29, 43, 71 and 101. Match dense matrix operations including both backward products. Exclude lookups, masking, preprocessing, elementwise work, optimiser and evaluation. Use batches of 59 windows (72 for routing) at width 64 and 149 per five updates (36 per update for routing) at width 208.

* Gate A requires at most 0.72 merged events per original token and at least 50% hits among open tokens on held-out CPython. Report misses and lengths for both corpora.

* Gate B uses total bits per original byte. Compare the merged pointer arm to every other method by paired two-sided Student tests against zero across five seeds. Require p below 0.01 and a mean saving of at least 0.05 against each of the four controls on grammar. On CPython require a positive saving with the same significance against direct prediction, raw merging and anonymous grouping.

* Report entropy routing on CPython and unmerged pointers on both as extra comparisons. Both sizes must pass. Any required failure rejects the joint claim.
