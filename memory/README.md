# Memory pillars

This directory holds two self-contained research modules for fast weight memory.
Both are pure standard library Python, ship no trained weights or corpora, and
carry compact verified receipts plus deterministic CPU tests.

| Pillar | Path | What it does | Status |
|---|---|---|---|
| Fast weights | [fast_weights/](fast_weights/) | Streaming ridge writes with multi-scale per-head decay and chunk-boundary reads | 2 of 4 outcomes pass |
| Gauge memory | [py_gauge/](py_gauge/) | Confound controls, barrier-safe pair merging, and a discounted lexical memory | 2 of 4 gates pass |

Run both CPU test suites from the repository root:

```bash
CUDA_VISIBLE_DEVICES="" python3 -I -B memory/fast_weights/test_fast_weights.py
CUDA_VISIBLE_DEVICES="" python3 -I -B memory/py_gauge/test_py_gauge.py
```

Neither module changes the C1 to C7 runtime under `weft/runtime/`. Each module
keeps its own receipts and checksums, so a reader can check the numbers against
the code without downloading data. Each module also states where its measured
gates failed, so the receipts do not overstate the results.
