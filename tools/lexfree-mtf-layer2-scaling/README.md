# Can a short reference save bits in articles and source files?

This tool measures how many bits a model needs to recover the original text. It spells a word once, then refers to its position on a list of recent words. It uses the same rules for English and Python, with no language parser or keyword list.

**Four of five checks passed.** At 1.51 million parameters, the merged stream saved 0.4238 bits per byte on WikiText-2 and 0.5501 on CPython against a static dictionary four times the base size. The English comparison with shuffled merges missed the required p below 0.01. Its p was 0.0201, so the joint claim fails.

## What changed the cost?

Most of the saving was already present with the list alone. Learning which pairs to merge saved another 0.0426 bits per byte on English and 0.0245 on CPython. Both cleared the separate 0.05 threshold. Against shuffled rules, CPython saved 0.0183 (p = 0.1812). Neither shuffled comparison establishes the benefit of the specific rules at the 0.01 level.

At 1.51 million parameters the merged stream beat the large dictionary on all 60 articles when averaged over seeds. The share of units outside the frequent set found in the first 256 positions ranged from 23.7113% to 64.9021%. With no losses, the data give no threshold for when reuse starts to pay. The shuffled comparison also favoured merging in each article, but the size of the saving varied across seeds.

## Mean ideal bits per raw byte

Lower costs mean the model assigned higher probability to the complete stream. The calculation assumes the reader already has the model and dictionaries. It measures an ideal code length without rounding to whole bytes.

| Method | English 171k | English 1.51M | CPython 1.51M |
|:--|--:|--:|--:|
| Static BPE, 512 entries | 2.927430 | 2.790078 | 2.323848 |
| Static BPE, 2,048 entries | 2.861802 | 2.703065 | 2.313312 |
| Entropy grouping | 3.043794 | 2.938717 | 2.300881 |
| Recency alone | 2.504867 | 2.321944 | 1.787707 |
| Recency with merges | 2.360099 | 2.279313 | 1.763246 |
| Shuffled merges | 2.503534 | 2.335377 | 1.781499 |

Each cell averages the final test scores for seeds 17, 29, 43, 71 and 101. The tests below use the difference for each paired seed. Positive savings favour recency with merges. The two-sided Student tests measure variation across training seeds on these fixed documents. They do not measure variation across new corpora.

| Check | Result | Savings in bits per byte |
|:--|:--|:--|
| Byte recovery | PASS | All 894 documents recovered. |
| English at 1.51M | FAIL | Small dictionary 0.51076 (p = 6.948e-06), large 0.42375 (p = 0.0004354), shuffled 0.05606 (p = 0.02009). |
| CPython at 1.51M | PASS | Large dictionary 0.55007 (p = 1.582e-05), entropy grouping 0.53763 (p = 1.675e-06). |
| Merging at 1.51M | PASS | Against recency alone, English 0.04263 (p = 0.04317) and CPython 0.02446 (p = 0.04553). |
| Large dictionary at 4.49M | PASS | English 0.39285 (p = 0.001718) and CPython 0.41073 (p = 0.01348). |

## Scaling at equal training budgets

![Mean test cost and spread across seeds on English and Python](scaling.svg)

The scaling comparison uses seeds 17, 29 and 43 throughout. It reuses their fits from the five-seed comparison. Each size has the same parameter count and dense training cost across methods. One trillion operations is 10¹² multiply or add operations.

| Parameters | Trillion operations | English static 2,048 | English merged | CPython static 2,048 | CPython merged |
|--:|--:|--:|--:|--:|--:|
| 171,408 | 1.121137 | 2.876064 | 2.351589 | 2.485564 | 1.934808 |
| 514,848 | 3.193543 | 2.661579 | 2.288545 | 2.388657 | 1.834063 |
| 1,508,928 | 9.037047 | 2.700799 | 2.269653 | 2.310261 | 1.766160 |
| 4,489,968 | 26.040966 | 2.722471 | 2.329617 | 2.252506 | 1.841775 |

At 4,489,968 parameters the merged method beat the large dictionary in all three seeds on each input.

At a given score, the comparison interpolates between adjacent measurements on a log scale for parameters and for operations. Neither input has a shared score range. The smallest merged model beats every measured large-dictionary model. The largest static model used 26.1946 times the parameters and 23.2273 times the dense training work of the smallest merged model. Those ratios compare endpoints at different scores.

An exact multiplier at equal bits per byte is unavailable for either input. Extending the curves would be especially uncertain because some larger models cost more bits at this fixed update count.

## What the reader needs to know

Both sides learn the same dictionaries from the training split. Byte pair encoding (BPE) repeatedly replaces a frequent adjacent pair with one symbol. The static controls can merge across words and punctuation. The small dictionary uses the first 512 entries of the large one, which has 2,048. Fitting uses pieces of at most 512 bytes within each document. Encoding uses complete documents.

The dynamic encoder groups adjacent letters and digits, groups identical whitespace and keeps other characters singly. It treats the 256 most frequent units as ordinary symbols. It spells each other unit once with the small byte dictionary between two markers. For example, if two new words appear in the order A, B, A, the last A refers to the second item on the list. That reference moves A to the front.

The first eight positions each have a symbol. Positions 8 to 255 cost a marker and one index byte. Later positions cost a marker and one or more base 128 digits. No entry expires within a document. Every reference, index, marker and spelling goes through the same predictor. A direct reference costs the negative log probability assigned to it. It has no fixed three-bit price.

A second pass learns 244 pair replacements over frequent units and the first eight positions. It cannot cross a spelling, a longer reference or a document boundary. The shuffled control permutes their input symbols with seed 2026. All three dynamic methods have 1,024 output slots. The shuffle controls dictionary capacity and format. It makes far fewer replacements, so it does not isolate sequence length.

The entropy control predicts the small static stream. Training pair counts estimate symbol surprise. It groups three inputs into two states, cuts after the more surprising of the first two and rounds each normalised coordinate to one of two values. The upper blocks see these states. The last block also sees the original hidden states. A group can affect a prediction only after all its inputs are visible.

## Byte accounting and reuse

Every method recovered every byte in 600 training, 60 validation and 60 test articles from WikiText-2 raw v1. The loader joins the original text rows without inserting separators. A top level title must have both markers and an empty row on each side. All 154 training files and 20 test files from the CPython 3.14 split also round-tripped. That split has no validation set.

The CPython file lists match [the earlier study](https://github.com/Moissanite-Labs/weft/pull/525) at `16e0bb5f430e`. The loader verifies its SHA-256 hashes with the original newline separators. Scoring excludes those synthetic separators. It uses 376,707 file bytes and 1,287,656 article bytes. That study used Python name boundaries, a different vocabulary and different widths. Its scores are separate.

| Held-out input | First spelling | Hot | Warm | Later rank | Hot + warm share |
|:--|--:|--:|--:|--:|--:|
| WikiText-2 | 51,466 | 6,498 | 36,828 | 14,644 | 43,326 / 109,436 = 39.5903% |
| CPython | 6,739 | 6,644 | 8,194 | 851 | 14,838 / 22,428 = 66.1584% |

| Held-out input | Static 512 | Static 2,048 | No merges | Shuffled | Merged | Merged / static 512 | Merged / no merges |
|:--|--:|--:|--:|--:|--:|--:|--:|
| WikiText-2 | 617,023 | 406,438 | 836,558 | 836,089 | 614,342 | 0.995655 | 0.734369 |
| CPython | 165,702 | 104,854 | 176,664 | 176,005 | 126,392 | 0.762767 | 0.715437 |

These are full stream lengths in tokens. The entropy control shares the 512-entry stream. Hit rates count only units outside the frequent set. A shorter stream can still cost more bits if its symbols are harder to predict.

For each document the model starts fresh every 96 tokens. The recency list lasts to the end of the document. Evaluation includes the last partial block and ignores only padding. The score sums negative log probabilities in bits with double precision normalisation and totals. It adds a 64-bit document count and a 64-bit token count per document, which tells the decoder when to stop. Divide by the raw byte count.

## Training budget

The predictor uses four causal attention blocks with four heads each. The output dictionary shares its weights with the input. At fixed width, each additional eight dictionary entries replace one hidden unit in each of the four feedforward layers. This holds both parameter count and dense matrix work fixed. It changes how much capacity remains for those layers.

Each fit uses 320 AdamW updates and samples complete blocks with replacement. Each update uses 30 blocks, or 36 with the shorter entropy layers. The operation count covers forward and backward matrix products, including attention and the output projection. It excludes lookup, elementwise operations, optimiser work and dictionary training. Equal matrix budgets can cover different numbers of original bytes.

## Reproduction

The [protocol](PROTOCOL.md) fixes the comparisons. The [run file](STAGE1_VERDICT.json) records each seed, document loss, corpus hash, measured operation count and decision. The [first trace](initial_nvml.csv) and [second trace](device_nvml.csv) include evaluation. No trained weights or corpus text are included.

From this directory, the following checks need only Python 3.12 and the committed files.

```sh
sha256sum -c SHA256SUMS
python3 -I -B check_codecs.py
python3 -I -B verify_results.py
python3 -I -B check_report.py
```

Full replay requires the cached WikiText parquet snapshot named in `prepare.py`, the matching system library, NumPy 2.5.5, PyArrow 26.0.1 and tokenizers 0.23.3. The three interpreter modes rebuild the dictionaries and compare stream hashes. The last two commands below rerun the fits and regenerate the chart. Use a disposable copy because this replaces the recorded outputs.

```sh
export HF_HUB_OFFLINE=1 PYTHON="$HOME/.venvs/aletheia-gpu/bin/python3"
./parity.sh
RAYON_NUM_THREADS=3 "$PYTHON" -I -B prepare.py
./run_guarded.sh
python3 -I -B plot.py
```

Training requires the host guard and environment in `run_guarded.sh`, PyTorch 2.15.0 with CUDA 13.2 and an RTX 3080. The guard reserves the heavy pool, checks for an idle device and at least 10 GiB of available memory, and imposes a 1,000 second timeout.

## Run checks

The first run also split 29 training rows and two test rows that looked like titles inside articles. Both neighbouring rows must now be empty. All 72 English fits were replaced under the same protocol. The 48 CPython fits were kept after the rebuilt file hashes, stream hashes and counts matched. A fresh run uses the corrected loader for both corpora.

| GPU session | Seconds | Samples | Mean watts | Joules |
|:--|--:|--:|--:|--:|
| Initial run including discarded fits | 313.81 | 6,237 | 78.30 | 24,569.63 |
| Replacement English fits | 193.57 | 3,847 | 77.39 | 14,980.49 |

Both sessions together took 507.37 seconds and used 10.9861 Wh. Each session wrote the verdict before releasing memory. The allocator reported zero live bytes and the device reported 2 MiB after each process exited.

The three interpreter modes agreed on the complete byte replay and rejected 18 malformed streams and 16 altered reports each. The model checks measured the matrix operations for every distinct shape. Changing future inputs produced zero difference in earlier predictions.
