# Weft-Geosphere `16 B` $\Pi_{t_0}$ Holonomy Rollback & `Spec8 × Lean 4.36.0` Micro-Prover Bridge

Pure Python standard-library runtime extension under `weft/runtime/plasm/geosphere_rollback/` generalizing C1 Plasm's speculative A/B lineage rollback and core-freezing plasticity to **`16 B` $SU(2)$ holonomy checkpoints** and **parallel `8`-branch `Spec8 × Lean 4.36.0` speculative theorem verification**.

## Components

- [`pi16_spec8_lean_bridge.py`](pi16_spec8_lean_bridge.py):
  - **`16 B` $\Pi_{t_0}$ holonomy checkpoint & rollback (`pack_pi_t0_16b`, `unpack_pi_t0_16b`, `Spec8HolonomyEngine.rollback_16b`):** Packs each $SU(2)$ quaternion spinor into an exact little-endian `float4` (`16 B`; `128 B` per `8`-spinor head; `12,288 B` across `12` layers × `8` heads × `8` spinors), validates tight dyadic unit-norm spinor bounds (`|‖q‖² - 1| <= 1/1024`), element-wise FP32 finiteness, and strict list/tuple/int/real typing across both spinors and $S_{\text{prefix}}$, enforces atomic check-then-assign SHA-256 restoration (`0.0` drift against an independent pre-perturbation reference copy), and leaves engine state untouched on any validation or SHA mismatch failure.
  - **`Spec8` Woodbury (`4-IMMA` / `6,400 B` SMEM) state machine:** Strict shape/int8/finiteness-validated causal multi-step `causal_woodbury_s_pred(arena, b_sel, tau)`, atomic rank-`win_len` FP32 `S_prefix` commit, and SFU-free rational Cayley $SU(2)$ replay with Newton-Raphson unit-norm polish.
  - **`R12` + `R13b` `Lean 4.36.0` sandbox oracle (`Lean4R12SandboxOracle`):** Resolves elan proxy binaries (`<elan>/bin/lean`) pre-scrub to their direct toolchain executable (`<prefix>/bin/lean`) via `--print-prefix`, wraps all subprocess invocations (`--print-prefix`, `--version`, and `--stdin`) into typed `WeftHolonomyError` failures (`LEAN_VERSION_BAD` / `LEAN_EXEC_ERROR`), and runs all kernel checks inside an allowlist-scrubbed environment (`scrubbed_r12_lean_env`, dropping `LEAN_PATH`, `LEAN_*`, `ELAN_*`, `LAKE_*`, `LD_*`, `DYLD_*`), ensuring live execution succeeds even under `env -i PATH="$HOME/.elan/bin:/usr/bin:/bin" HOME=/nonexistent LEAN_PATH=/tmp/poison`. Applies an `18`-rule comment/Char-literal-aware static trust-escape pre-filter (`static_r13b_prefilter`) and enforces `#print axioms` purity (`propext`, `Quot.sound` only — zero `sorryAx`, zero `Classical.choice`, zero `native_decide`, zero warnings) across `8` parallel branches. Operators may optionally pin a local Lean 4 executable via the privileged `WEFT_LEAN_BIN` (or `ALETHEIA_LEAN_BIN`) environment variable.
- [`test_pi16_spec8_lean_bridge.py`](test_pi16_spec8_lean_bridge.py): Pure-stdlib `unittest` suite covering Woodbury causal parity (`< 1e-5`), strict unit-spinor/finiteness/type/overflow/check-then-assign rollback-atomicity guards, `12L` KV-cache compression math, all `18` `R13b` static rules, `#print axioms` parsing, `R12` hostile `LEAN_PATH` & elan-proxy pre-scrub resolution, mock-oracle subprocess & `OSError`/`TimeoutExpired` error paths, and live `Lean 4.36.0` `7/7` pure-`Init` verification (gracefully skipping only the live-`lean` test when `lean` is absent in CI while running the full deterministic + mock-oracle suite with zero failures).

- [`__init__.py`](__init__.py): Package exports, 32 names: `LEAN4_STATIC_RULES`, `SPEC8_BRANCHES`, `SPEC8_DIM`, `SPEC8_FUSED_4IMMA_SMEM_BYTES` (1,056), `SPEC8_SPINORS_PER_HEAD`, `SPEC8_WOODBURY_SMEM_BYTES`, `UNIT_SPINOR_N2_TOL`, `WEFT_PI_T0_BYTES_PER_SPINOR`, `Lean4R12SandboxOracle`, `Spec8Checkpoint`, `Spec8HolonomyEngine`, `WeftHolonomyError`, `build_pure_init_spec8_goal_suite`, `canonical_json_bytes`, `cayley_su2`, `compute_state_bytes_saved`, `f32`, `lean_binary_available`, `pack_pi_t0_16b`, `parse_lean4_print_axioms`, `quat_mul`, `quat_nr_polish`, `require_ok`, `resolve_lean_binary`, `round_fp16`, `run_deterministic_preflight_receipt`, `run_live_lean_spec8_synthesis`, `scrubbed_r12_lean_env`, `sha256_hex`, `static_r13b_prefilter`, `strip_lean4_source`, `unpack_pi_t0_16b`.

Engine defaults are `gamma=0.95`, `eta=0.05`, `seed=11117`. Arena synthesis defaults to `seed=42` and produces quantized values from -127 to 127 (never -128), FP16-rounded `ek` values, and spinor inputs uniform in -0.18 to 0.18. Arena validation covers only the selected branch and the rows up to the depth in use, and the scale `sc` is checked for finiteness only, so zero and negative scales pass. `quat_nr_polish` is one Newton step with no domain check: `(2, 0, 0, 0)` returns `(-1, -0.0, -0.0, -0.0)` and `(3, 0, 0, 0)` returns `(-9, -0.0, -0.0, -0.0)`. `round_fp16` clamps to 65504 before rounding, so `round_fp16(1e30)` returns `65504.0`; infinity is rejected.

Commit returns `action`, `b_win`, `win_len`, `causal_spred_l2`, `max_su2_unit_norm_err`, and `post_state_sha256`. Rollback returns `action`, `pi_t0_bytes_per_spinor`, `bit_exact_sha_restored`, and `post_state_sha256`. `rollback_16b` does not check the checkpoint `step_id`: a checkpoint taken before a commit still rolls back, and the same checkpoint can roll back more than once. Each rollback raises `step_counter` and `rollbacks`. A SHA mismatch leaves state and both counters unchanged.

The oracle defaults to `timeout_s=30`. Binary resolution order is `WEFT_LEAN_BIN`, then `ALETHEIA_LEAN_BIN`, then `lean` on `PATH`, then `~/.elan/bin/lean`. The version check accepts any output containing `version 4.`; Lean 4.36.0 is the version the live results below were recorded with, and it is not enforced. A `--print-prefix` run that exits non-zero, or whose prefix has no executable `bin/lean`, falls back to the candidate path with no error. `lean_binary_available` returns false on failure instead of raising. The scrubbed environment keeps only `PATH`, `HOME`, `LANG`, `LC_ALL`, `TMPDIR`, `USER`, and `TERM`, and may prepend the elan bin directory to `PATH`. The prefilter returns the 18 rule ids in `LEAN4_STATIC_RULES`, plus `R00_BAD_CONTROL_CHARS` and `R00_UNTERMINATED_COMMENT`. `verify_branch_candidate` passes `branch_idx` through unchecked, and any stderr output or the word warning in stdout rejects the branch.

## `16 B` $\Pi_{t_0}$ Rollback vs `12L, d=512` FP16 KV-Cache Compression

| Horizon $T$ | `12L, d=512` FP16 KV Cache | `Weft` `16 B` Spinor | `Weft` Full `12L × 8H × 8S` Holonomy | Compression (vs `16 B` Spinor) | Compression (vs Full `12L`) |
| :---: | :---: | :---: | :---: | :---: | :---: |
| `512` | `12,582,912 B` (`12.0 MiB`) | `16 B` | `12,288 B` | `786,432×` | `1,024×` |
| `2,048` | `50,331,648 B` (`48.0 MiB`) | `16 B` | `12,288 B` | `3,145,728×` | `4,096×` |
| `8,192` | `201,326,592 B` (`192.0 MiB`) | `16 B` | `12,288 B` | **`12,582,912×`** | **`16,384×`** |

The table counts spinor bytes only. A checkpoint also carries an `S_prefix` snapshot (32 by 32 values), a `step_id`, and a SHA, and `rollback_16b` needs the snapshot. `state_bytes()` is 4,224 bytes for one head: 128 bytes of spinors and 4,096 bytes of FP32 `S_prefix`. If all 96 heads retain `S_prefix`, retained state is 405,504 bytes and the T=8,192 ratio is about 496x. Which count the headline should use is open in #441.

## Live `Lean 4.36.0` `7/7` Pure-`Init` Spec8 Synthesis Results

Verified locally against `Lean (version 4.36.0, x86_64-unknown-linux-gnu, commit 611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9, Release)` (including under `env -i PATH="$HOME/.elan/bin:/usr/bin:/bin" HOME=/nonexistent LEAN_PATH=/tmp/poison`) across `64` parallel candidate branches (`Step 0` all-reject + `7` pure-`Init` goals × `8` branches):

- **Step 0 (All-Reject Adversarial Round):** `8/8` branches rejected (`R13b` static blocks + live `R13B_FORBIDDEN_AXIOM: Classical.choice` catch on `by grind`), triggering `16 B` $\Pi_{t_0}$ rollback from `pre_rollback_u_drift = 0.411955` back to `0.0` spinor drift and `0.0` $S_{\text{prefix}}$ drift against the pre-perturbation state (`bit_exact_sha_restored = true`).
- **Steps 1–7 (Live Pure-`Init` Goals):** `7/7` solved (`G1_nat_add_comm_assoc`, `G2_int_diff_sq_identity`, `G3_cayley2x2_unit_norm_homog`, `G4_cayley_su2_unit_norm_homog`, `G5_cayley2x2_beltrami_commutator`, `G6_weft_crow_cancellation_witness`, `G7_a16_hamming_even_xor_cancel`) with only constructive axioms (`[]` or `[propext, Quot.sound]`), `0` `Classical.choice`, `0` `sorryAx`, and `0` `native_decide`.

## Scope and Evidence Boundary

- **Directly certified by this module and its tests:** `16 B` $\Pi_{t_0}$ holonomy serialization/deserialization and atomic check-then-assign rollback, exact `12L, d=512` FP16 KV-cache compression arithmetic, `Spec8` causal Woodbury `s_pred` and rank-`win_len` commit parity (`< 1e-5`), `R12` allowlist-scrubbed subprocess isolation, `R13b` `18`-rule static filtering and `#print axioms` verification, deterministic `3`-mode `-I` preflight replay, and local live `Lean 4.36.0` `7/7` pure-`Init` synthesis.
- **Outside the scope of this PR:** External GPU hardware training/evaluation benchmarks and GPU microbenchmark latencies are intentionally omitted here and will only be linked once self-contained, rehashable receipt artifacts ship in-tree or in `Moissanite-Labs/weft-loom`. Ubuntu CI runners do not install `lean`, so CI runs the full deterministic, `R12`/`R13b`, and mock-oracle suite while skipping only the live-`lean` test.

## Verification

```bash
# Run through the repository's C1 plasm unittest discovery (also executed in CI)
python3 -m unittest discover -s weft/runtime/plasm -p 'test_*.py'

# Deterministic preflight receipt (bit-identical across -I -B, -I -O -B, -I -B -W error)
python3 -I -B weft/runtime/plasm/geosphere_rollback/pi16_spec8_lean_bridge.py --mode deterministic

# Standalone unit suite, 7 test methods (runs live Lean when installed; skips the live-lean test cleanly in CI)
python3 -I -B weft/runtime/plasm/geosphere_rollback/test_pi16_spec8_lean_bridge.py

# Live Lean 4.36.0 7/7 pure-Init synthesis under env -i with poisoned LEAN_PATH & HOME=/nonexistent
env -i PATH="$HOME/.elan/bin:/usr/bin:/bin" HOME=/nonexistent LEAN_PATH=/tmp/poison \
  python3 -I -B weft/runtime/plasm/geosphere_rollback/pi16_spec8_lean_bridge.py --mode live-lean --no-timings
```

The deterministic receipt commits only the first goal and blocks 6 static traps. `--no-timings` affects only live-lean mode. A typed `WeftHolonomyError` from the command line exits with code 2.
