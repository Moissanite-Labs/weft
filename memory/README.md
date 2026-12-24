# Memory pillars

This directory holds two self-contained research modules for fast weight memory.
Both are pure standard library Python, ship no trained weights or corpora, and
carry compact verified receipts plus deterministic CPU tests.

| Pillar | Path | What it does | Status |
|---|---|---|---|
| Fast weights | [fast_weights/](fast_weights/) | Streaming ridge writes with multi-scale per-head decay and chunk-boundary reads | Overall FAIL: 2 of 4 documented outcomes, 1 of 4 formal gates |
| Gauge memory | [py_gauge/](py_gauge/) | Confound controls, barrier-safe pair merging, and a discounted lexical memory | Overall FAIL: 2 of 4 formal gates |

Both pillars overall fail their original promotion criteria. The fast weights receipts
record 2 of 4 documented outcomes passing, which is 1 of 4 formal gates, not 2 of 4
formal gates. The gauge memory receipts record 2 of 4 formal gates passing.

The discounted memory misses both full-document ceilings (English by +0.04149 BPB and code
by +0.00446 BPB). The unrelated-cache swap still beats an empty cache, so a residual
generic prior remains and the sliding advantage does not collapse completely.

The green CPU CI checks the implementation against its oracles and cross-checks the
receipts from three interpreter modes. It is not a full GPU benchmark promotion, a
fresh live-model run, or a latency replay.

Run both CPU test suites from the repository root:

```bash
CUDA_VISIBLE_DEVICES="" python3 -I -B memory/fast_weights/test_fast_weights.py
CUDA_VISIBLE_DEVICES="" python3 -I -B memory/py_gauge/test_py_gauge.py
```

Neither module changes the C1 to C7 runtime under `weft/runtime/`. Each module
keeps its own receipts and checksums, so a reader can check the numbers against
the code without downloading data. Each module also states where its measured
gates failed, so the receipts do not overstate the results.
