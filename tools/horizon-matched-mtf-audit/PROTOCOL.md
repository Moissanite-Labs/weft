# How much does a word list remember?

A repeated word can point back to a spelling the model can still see. It can also point into a previous block. Compare clearing the list at every block with keeping it for the document. Give all models the same source bytes in each block.

Use the five hashed splits from [the original experiment](https://github.com/Moissanite-Labs/weft/pull/526). Take 160 bytes per 256 positions or 320 per 512, keeping each document tail. Reject overflow. Fit the 8,192 entry byte pair dictionary on training text. Take prefixes for 2,048 entries and 512 spelling symbols. Fit the 256 frequent units and 244 second pass rules on whole training documents. Keep the same rules for both scopes. Shuffle rule inputs with seed 2026.

Use four attention layers of width 128, four heads and tied embeddings. Exchange eight vocabulary entries for one hidden unit in every feedforward layer. Use 300 AdamW updates of 3,072 padded positions, sampling the same blocks with replacement per seed. Warm up for 16 steps to 0.003 and decay by cosine to 10%. Count all predicted tokens with double precision normalisation and totals. Add 64 bits for the document count and 64 per document for its token count. Divide by original bytes.

For English use 17, 29, 43, 71, 101, 127, 149, 173, 197 and 223. Use the first five on CPython and the first three for English at 512. Train two static dictionaries and both word lists with and without rules. Include shuffled rules for the reset list throughout and for the document list in the ten seed test. Use two sided paired Student tests across seeds against zero.

1. Require exact recovery for every document and independence from prefix changes with resets.
2. Reset with rules must save at least 0.15 bits per byte over each static method on English with p below 0.001 and 0.20 on CPython with p below 0.01 at 256.
3. On English at 256, each scope with rules must beat both its own controls with p below 0.01.
4. Measure reset minus retained list cost with rules and its paired p at both English lengths. Divide by the saving from static 2,048 to the retained list with rules in that same comparison. This check has no direction or significance cutoff.
