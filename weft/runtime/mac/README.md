# Darwin / Apple Silicon harness

- `__init__.py`: package exports, 10 names across the three modules below.
- `metal_loom.py`: compatibility entry point. It delegates to the C1 plasm
  cycle in `weft/runtime/plasm/` and forwards `r_invariant` and
  `initial_budget`. The focal arena is fixed at 256 by 256, so `dim` is
  checked against 256 and is not a free parameter.
- `swarm_loom.py`: Vectorized Plasm Colony micro-swarm on Apple Silicon MPS with `StratifiedSwarmArena` zero-copy shared memory. Five zero-order modes: `paper1_blind`, `hgt_isolated`, `hgt_foraging`, `dissipative_chemostat` (pull request #118, merged 2026-11-11, L2 laws), and `graded_chemostat` (E15 unsolved-gap allocation). Results: `https://github.com/Moissanite-Labs/weft-loom/tree/main/experiments/apple-silicon-swarm-2026-11/` and `https://github.com/Moissanite-Labs/weft-loom/tree/main/experiments/graded-chemostat-e15-2026-11/`.
- `within_shard_midrank_pool` in `swarm_loom.py`: pools cell scores across shards as within-shard mid-rank percentiles. A per-shard shift or rescaling leaves the result unchanged when it preserves the strict order and ties of the float64 scores (adding `1e16` to `0.0` and `1.0` ties them, which changes the result). The pool is an unweighted mean over the shards a cell appears in, so with different shard sets a cell can rank below one it beats on every shared shard. Not yet called by `run_swarm_loom_cycle`.
- `darwin_sysctl.py`: compatibility entry point. It re-exports
  `read_darwin_hardware_metrics` and `read_host_hardware_metrics` from
  `weft/runtime/telemetry/host_metrics.py` (C6).

## Verification

The swarm tests import NumPy and PyTorch. Install the pinned CI packages
first, as both CI jobs do:

```bash
python3 -m pip install -r scripts/requirements-ci.txt
python3 weft/runtime/mac/darwin_sysctl.py
python3 weft/runtime/mac/metal_loom.py
python3 -m unittest discover -s weft/runtime/mac -p 'test_*.py'
```

`test_swarm_loom.py` holds 16 tests: 2 shared-memory arena lifecycle, the
watermark and tension gates across all five modes and the graded chemostat
quota, 1 mode comparison, MPS when available, 7 `within_shard_midrank_pool`
tests, and 3 arena boundary tests. The verify and plasm-macos CI jobs both
run this command. The two entry points have no unit tests of their own. CI runs
each one as a script.
