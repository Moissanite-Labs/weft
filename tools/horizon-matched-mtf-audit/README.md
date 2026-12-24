# How much does remembering earlier blocks save?

A model can spell a repeated word again or point to its place on a list. This tool measures how much the list saves when the model and the list both start fresh. It then lets the list remember earlier blocks of the same article or file.

Keeping the list across blocks accounted for most of the saving on both inputs. With resets, the dictionary of 8,192 entries beat the list with learned merges in both tests at 256. The merging step helped English but raised the cost on CPython.

## Where the saving comes from

Start with a fixed dictionary of 2,048 entries. Replace it with a list that resets at every block. Then join common pairs of symbols. Finally, keep the list across blocks. Each column gives the previous cost minus the new cost in bits per original byte (BPB). A negative saving means the change cost more.

| Input and limit | List alone | Merges | Earlier blocks | Total | Static gain | Static 8,192 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| English 256 | -0.083607 | +0.122169 | +0.503514 | +0.542075 | +0.291576 | 2.723618 |
| CPython 256 | +0.179856 | -0.061853 | +0.499954 | +0.617957 | +0.246763 | 2.456540 |
| English 512 | -0.023952 | +0.149684 | +0.434810 | +0.560543 | +0.305511 | 2.695893 |

The list (Delta_symbolic), merges (Delta_L2) and earlier blocks (Delta_horizon) sum to the total before rounding. Static gain is a separate comparison of 2,048 minus 8,192. The last column gives the cost with 8,192 entries.

| Input and limit | Within block | Earlier blocks | Paired p for earlier blocks |
| :--- | ---: | ---: | ---: |
| English 256 | 7.11% | 92.89% | 3.4503e-13 |
| CPython 256 | 19.10% | 80.90% | 5.8414e-06 |
| English 512 | 22.43% | 77.57% | 0.0027015 |

The within block share combines the list and the merges. Each share uses the ratio of mean savings. We train each method separately. These differences include how the predictor learns from the changed stream.

## Mean cost in bits per byte

| Method | English 256 | CPython 256 | English 512 |
| :--- | ---: | ---: | ---: |
| Static 2,048 | 3.015195 | 2.703303 | 3.001404 |
| Static 8,192 | 2.723618 | 2.456540 | 2.695893 |
| Reset alone | 3.098801 | 2.523447 | 3.025355 |
| Reset with merges | 2.976633 | 2.585300 | 2.875671 |
| Reset with shuffled rules | 3.096521 | 2.523265 | 3.021254 |
| Document alone | 2.549139 | 2.051199 | 2.532062 |
| Document with merges | 2.473119 | 2.085346 | 2.440861 |
| Document with shuffled rules | 2.549857 | Unmeasured | Unmeasured |

## Paired savings and checks

Each cell gives the saving with the first method. Parentheses give the p value from a two-sided paired t test. Reset and document methods here use learned merges. The tests measure variation across training seeds on fixed documents. English uses ten seeds at 256 and three at 512. CPython uses five. The extra document shuffle supplies the fourth English comparison at 256.

| Comparison | English 256 | CPython 256 | English 512 |
| :--- | ---: | ---: | ---: |
| Reset vs static 2,048 | +0.038562 (0.0050569) | +0.118003 (0.0012283) | +0.125733 (0.0049879) |
| Reset vs static 8,192 | -0.253015 (5.7369e-10) | -0.128760 (0.00051674) | -0.179778 (0.0076765) |
| Reset vs no merges | +0.122169 (1.2694e-07) | -0.061853 (0.013666) | +0.149684 (0.029717) |
| Reset vs shuffled | +0.119888 (7.2214e-08) | -0.062035 (0.02225) | +0.145583 (0.030636) |
| Document vs no merges | +0.076020 (8.6131e-07) | -0.034146 (3.5089e-06) | +0.091202 (0.021754) |
| Document vs shuffled | +0.076738 (1.3025e-06) | Unmeasured | Unmeasured |
| Document vs static 8,192 | +0.250499 (3.0861e-13) | +0.371194 (1.058e-07) | +0.255032 (0.0011493) |
| Static 8,192 vs 2,048 | +0.291576 (3.9791e-11) | +0.246763 (1.3794e-05) | +0.305511 (0.0054984) |

| Check | Result | Evidence |
|:---|:---|:---|
| Byte recovery and reset | PASS | 720 articles and 174 files recovered. Changing each of 960 prefix positions left the target block unchanged. |
| Reset with merges against both static dictionaries | FAIL | English required at least 0.15 BPB with p below 0.001. CPython required 0.20 with p below 0.01. |
| Merges in English at 256 | PASS | All four comparisons favour learned rules with p below 0.01. |
| Earlier blocks | PASS | Both English differences, shares and paired tests are measured. This check sets no minimum saving. |

## What can the model see?

Each model starts from an empty attention window and predicts the same block of source bytes. We cut the bytes before grouping words or learning anything from that block. We keep each final short block. Only the document method carries a list across blocks. Both methods clear the list at each new article or file.

| Test input | Positions available | Bytes per full block | Blocks | Mean tokens with static 2,048 | Mean tokens with reset and merges |
|:---|---:|---:|---:|---:|---:|
| English | 256 | 160 | 8,077 | 51.26 | 103.85 |
| CPython | 256 | 160 | 2,364 | 45.54 | 76.63 |
| English | 512 | 320 | 4,051 | 101.25 | 199.70 |

The limits leave room for spellings that take several tokens. Some training blocks of 256 bytes exceeded 256 tokens in a sizing check. Every stream here fits without truncation. These results apply to fixed blocks. A sliding window filled with 256 or 512 tokens would expose more history.

At 160 bytes, the English reset list could refer back to 4,773 of 114,359 units outside the frequent set. The document list could refer to 57,435. In CPython the counts were 3,534 and 15,481 out of 23,452. The list can grow with the document. Ranks above 255 still cost a marker and one or more digits.

## How the reader recovers the text

The [source experiment](https://github.com/Moissanite-Labs/weft/tree/63ab27098d5d587fea811ac40c4ff8be8bb7e4c6/tools/lexfree-mtf-layer2-scaling) supplies the split hashes, the byte accounting and the list rules.

A main title needs an empty row on each side. WikiText-2 has 600 training, 60 validation and 60 test articles. CPython has 154 training and 20 test files. Test scores cover 1,287,656 and 376,707 original bytes respectively.

Byte pair encoding repeatedly joins common pairs. Both static methods use the same training dictionary up to their respective sizes. The dynamic method groups letters and digits together, groups identical whitespace and takes other characters singly. A byte cut can split a word or a character. Each side preserves the bytes independently.

The 256 most common units have direct symbols. Other units start with a spelling using the first 512 byte dictionary entries and two markers. Move to front (MTF) puts the last unit used outside the common set first. Each of the first eight ranks has its own symbol. Ranks 8 through 255 take a marker and one byte.

The second pass (L2) learns 244 pair replacements from training documents. It can combine direct symbols and the first eight ranks. It cannot cross a spelling, longer reference or block boundary. Both scopes share the rules. The shuffled control permutes their input symbols. It matches dictionary capacity but makes fewer replacements, so the comparison includes changes in stream length.

The predictor scores every spelling, marker, rank and merged symbol. We sum negative log probabilities in bits with double precision normalisation and totals. We charge 64 bits for the document count and 64 per document for its token count. The reader starts a new block once it recovers the agreed number of bytes. The [framing check](check_framing.py) recovers every test boundary using those counts alone.

This is an ideal length with the trained model and dictionaries shared. No rounded bitstream is written. The [run file](STAGE1_VERDICT.json) includes the losses for each document, the rule and stream hashes, the sampled block hashes and all paired differences. It contains no weights or source text.

## What stays equal?

All arms have 1,509,760 parameters. At width 192 the larger static embedding alone would exceed the budget. All arms here use width 128. The input and output share weights. Token embeddings take 17.37% for static 2,048, 69.46% for static 8,192 and 8.69% for the list methods. Larger dictionaries leave fewer weights for the feedforward layers.

Each seed samples identical training blocks across arms. Each fit covers 921,600 padded positions over 300 updates. Only real tokens contribute to loss.

The [budget calculation](decisions.py) counts dense matrix work, including full attention and the output projection. It matches within each context length. It excludes elementwise operations, the optimiser and dictionary fitting. Actual runtimes and counts of predicted tokens vary.

The [protocol](PROTOCOL.md) specifies the seeds and decision thresholds. The original experiment used width 192, 96 positions, continuous document tokenisation and 320 updates. The fractions here divide by the measured gain in each new comparison. Applying them to the old scores would require assuming that all those changes leave the fractions unchanged.

## Reproduction

Use Python 3.12 with NumPy 2.5.5, SciPy 1.18.1, PyArrow 26.0.1 and tokenizers 0.23.3. From this directory the following checks read the saved results without a GPU.

```sh
sha256sum -c SHA256SUMS
export PYTHON="$HOME/.venvs/aletheia-gpu/bin/python3"
./parity.sh
"$PYTHON" -I -B tables.py --check
```

A full replay needs the cached WikiText snapshot and CPython 3.14 files named in [prepare.py](prepare.py). Training needs PyTorch 2.15.0 with CUDA 13.2, an RTX 3080 and the host guard in [run_guarded.sh](run_guarded.sh). Use a separate copy because the last command replaces the results.

```sh
export HF_HUB_OFFLINE=1 RAYON_NUM_THREADS=3
"$PYTHON" -I -B prepare.py
./replay.sh
"$PYTHON" -I -B -W error check_framing.py
./run_guarded.sh
```

## Run checks

The three interpreter modes produced the same stream hashes. Each caught 19 codec faults including the planted leak and 17 changes to the report. The predictor checks found zero change in earlier outputs after altering later inputs for all six model shapes.

The [device trace](device_nvml.csv) covers all 136 fits and their evaluation. Integrating 5,048 power readings over 253.74 seconds gives 19,820.53 joules (5.5057 Wh), averaging 78.11 watts. The process flushed the verdict before cleanup. The allocator held zero live bytes at exit and the [device reading](post_mib.txt) was 2 MiB after exit.
