# MoE Router-Pinning Leverage Bound and Top-k Swap-Cliff Study

Quantising a Mixture-of-Experts (MoE) layer uniformly treats the gating projection identically to the expert MLPs, even though those two parameter groups play structurally asymmetric roles in the forward pass. Perturbing an expert matrix by a bounded relative error $\varepsilon_e$ shifts that expert's contribution continuously, whereas perturbing a router logit across the top-$k$ decision boundary swaps an active expert outright and introduces an $O(1)$ jump in output error. Because a linear router carries $P_r = E \cdot d_{\mathrm{model}}$ parameters while a SwiGLU expert bank carries $P_e = 3 E \cdot d_{\mathrm{model}} \cdot d_{\mathrm{ff}}$ parameters, pinning the router at a higher bit-width $b_r$ while compressing the experts to $b_e$ adds an amortised cost of $(b_r - b_e) / (1 + 3 d_{\mathrm{ff}})$ bits per weight — a quantity independent of both the expert count $E$ and the hidden width $d_{\mathrm{model}}$.

This study pairs a machine-checked Lean 4 development of those algebraic and boundary-margin bounds with an exact-rational Python oracle and an independent strict-C11 verifier over a 64-task, 256-expert top-8 synthetic benchmark.

## 1. Exact Algebraic Structure (Lean 4)

The formal development in [MoeRouterPinningCert.lean](lean/MoeRouterPinningCert.lean) builds on `prelude` plus four targeted `Init` modules (`Init.Data.Nat.Basic`, `Init.Data.Int.Basic`, `Init.Data.List.Basic`, `Init.NotationExtra`), with zero Mathlib dependencies and zero axioms across all 39 public theorems (`#print axioms` reports `[]` for every theorem; no `sorry`, `admit`, `axiom`, `native_decide`, or hardcoded single-number `by decide` statements).

1. **Bit-budget decomposition and convexity.** For arbitrary natural parameter counts $P_r, P_e$ and bit-widths $b_e \le b_r$, the total bit count decomposes as
   $$P_r b_r + P_e b_e = (P_r + P_e) b_e + (b_r - b_e) P_r,$$
   so the effective bit-width $b_{\mathrm{eff}} = (P_r b_r + P_e b_e) / (P_r + P_e)$ lies in $[b_e, b_r]$, with strict interior inequalities whenever $b_e < b_r$ and $P_r, P_e > 0$ (`budget_decomp`, `overhead_cleared_denom`, `beff_convex`, `beff_lower_strict`, `beff_upper_strict`).

2. **SwiGLU $E \cdot d_{\mathrm{model}}$ cancellation and $O(1/d_{\mathrm{ff}})$ decay.** Substituting $P_r = E d_{\mathrm{model}}$ and $P_e = 3 E d_{\mathrm{model}} d_{\mathrm{ff}}$ cancels the factor $E d_{\mathrm{model}}$ identically from the cleared-denominator overhead ratio (`overhead_swiglu_cancellation`, `overhead_swiglu_lt_inv`). For $d_{\mathrm{ff}} = 768$, $b_r = 16$, and $b_e = 3$, the amortised overhead stays strictly below $1/100$ bits per weight for every positive $E$ and $d_{\mathrm{model}}$ (`overhead_swiglu_768_bf16_q3`), equalling $13/2305 \approx 0.005640$ bpw (`b_eff = 6928/2305 ≈ 3.005640` bpw).

3. **Signed integer top-$k$ margin preservation, contraposition, and sharpness.** Over signed integers `Int`, write `WithinEps s q eps` for $|q - s| \le \varepsilon$ (expressed without subtraction underflow as $q \le s + \varepsilon \land s \le q + \varepsilon$). Whenever a boundary pair satisfies $s_{\mathrm{in}} - s_{\mathrm{out}} = g$ with $2\varepsilon < g$, the quantised scores preserve strict ordering $q_{\mathrm{out}} < q_{\mathrm{in}}$ (`int_margin_preserved_gap`, `int_no_swap_strict`). Contrapositively, any tie ($q_{\mathrm{in}} \le q_{\mathrm{out}}$) forces $g \le 2\varepsilon$ and any strict inversion ($q_{\mathrm{in}} < q_{\mathrm{out}}$) forces $g < 2\varepsilon$ (`int_swap_forces_small_gap`, `int_strict_swap_forces_strict_gap`). Both thresholds are exact: for any $0 \le \varepsilon$ and $g \le 2\varepsilon$ (respectively $g < 2\varepsilon$), constructive witnesses exhibit valid $\varepsilon$-perturbations achieving $q_{\mathrm{in}} \le q_{\mathrm{out}}$ (respectively $q_{\mathrm{in}} < q_{\mathrm{out}}$) (`int_swap_witness_sharp`, `int_strict_swap_witness_sharp`).

4. **Arbitrary-length weighted linear accumulation.** When the active top-$k$ set is preserved (`List ActiveExpert`), non-negative integer weights $w_r$ and signed per-expert perturbations satisfying $|v_r - \hat{v}_r| \le e_r \le \varepsilon_e$ combine linearly without discontinuity (`list_weighted_err_bounds`, `list_common_eps_bound`, `list_weighted_uniform_err`).

5. **Orthogonal-expert swap-cliff separation.** Under mutually orthogonal unit-norm experts with relative error bound $e_{\mathrm{num}}/D \le 1$, replacing an active expert of weight $w$ by a decoy shifts the $\ell_1$ output error from at most $W \cdot (e_{\mathrm{num}}/D)$ to at least $w + w(1 - e_{\mathrm{num}}/D) = w(2 - e_{\mathrm{num}}/D)$ (`orthogonal_swap_jump_identity`, `orthogonal_swap_exceeds_weight`, `cliff_ratio_orthogonal_witness`).

## 2. Exact-Arithmetic Benchmark and Multi-Oracle Verification

To test the boundary cliff concretely alongside the universal proofs, [verify_moe_pinning.py](python/verify_moe_pinning.py) generates a deterministic 64-task certificate ([certificate.json](python/certificate.json)) with $E = 256$ experts, top-$k = 8$, geometric simplex weights $w = (512, 256, 128, 64, 32, 16, 8, 4) / 1020$, expert relative bound $\varepsilon_e = 1/256$, and SwiGLU dimensions $d_{\mathrm{model}} = 2048$, $d_{\mathrm{ff}} = 768$ ($P_r = 524{,}288$, $P_e = 1{,}207{,}959{,}552$, $b_r = 16$, $b_e = 3$). Each task constructs 8 active experts and 8 decoys separated by a positive boundary gap strictly above $Q_{\mathrm{pin}} = 64$ ($\varepsilon_r = 32$) and below $Q_{\mathrm{uni}} = 65536$ ($\varepsilon_u = 32768$).

| Metric | Exact Verified Value | Gate |
| --- | --- | --- |
| Amortised router overhead | `13/2305` bpw ($\approx 0.005640$) | `< 1/100` (`PASS`) |
| Effective layer bit-width $b_{\mathrm{eff}}$ | `6928/2305` bpw ($\approx 3.005640$) | $b_e \le b_{\mathrm{eff}} \le b_r$ (`PASS`) |
| Uniform coarse router swaps ($Q_{\mathrm{uni}} = 65536$) | `512 / 512` across 64 tasks | $\ge 256$ (`PASS`) |
| Pinned router swaps ($Q_{\mathrm{pin}} = 64$) | `0 / 512` across 64 tasks | `= 0` (`PASS`) |
| Worst-case uniform $\ell_1$ error | `21801/10880` ($\approx 2.00377$) | recomputed exactly |
| Worst-case pinned $\ell_1$ error | `1/256` ($= 0.00390625$) | $\le \varepsilon_e$ (`PASS`) |
| Swap-cliff ratio (uniform / pinned) | `43602/85` ($\approx 512.965\times$) | $\ge 50\times$ (`PASS`) |
| IEEE-754 binary64 negative control | `winner_exact = 1`, `winner_f64 = 0` | strict tie-collapse (`PASS`) |
| Canonical payload SHA-256 | `e6e8bc9029713e354b5e31d97d59a177b570a054201412dd74f4c336fae487a3` | Python & C11 match |

The IEEE-754 binary64 negative control compares $s_0 = 2^{54} + 1$ against $s_1 = 2^{54} + 2$. In exact integer arithmetic $s_1 > s_0$ (`winner_exact = 1`), whereas under binary64 round-to-nearest-even both integers round to $2^{54} + 2$, collapsing the strict inequality into a tie (`winner_f64 = 0`). Margin certification near tight boundaries therefore cannot rely on floating-point comparison alone.

Verification rests on three independent checks wired into [check.sh](check.sh):

- **Exact Python oracle (`verify_moe_pinning.py`).** Pure stdlib (`int`, `fractions.Fraction`, `hashlib`, `json`), zero bare `assert`s. Produces byte-identical stdout and zero stderr across `python3 -I -B`, `python3 -I -O -B`, and `python3 -I -B -W error`.
- **Independent strict-C11 verifier ([moe_pinning_cert.c](src/moe_pinning_cert.c)).** Compiles cleanly under both `-std=c11 -O3 -Wall -Wextra -Werror -pedantic` and `-std=c11 -O1 -g -fsanitize=address,undefined -Wall -Wextra -Werror -pedantic` (`ASAN_OPTIONS=detect_leaks=1`). Recomputes the canonical sorted-key SHA-256 digest via a self-contained FIPS 180-4 implementation, parses the certificate with strict type checks, uses overflow-checked `__int128` rationals and exact floor division matching Python `//` on negative scores, contains zero hardcoded summary literals, and matches Python stdout byte for byte (`62,208` task-checks in `1.205 s` $\approx 51{,}615$ checks/s under `-O3`).
- **Mutation rejection suite (80/80 rejected, 0 false accepts).** Both Python and C11 test 10 tamper classes (8 instances each): 9 deep semantic classes (`72` mutants — per-task swap counts, overhead fraction, router scores, simplex weights, expert error bounds, cliff ratio, bit-budget $P_e$, binary64 control, and aggregate swap/$b_{\mathrm{eff}}$ claims) whose `sha256` field is re-signed so rejection strictly exercises full recomputation, plus 1 hash-integrity class (`8` mutants) whose payload stays valid while one digest hex character is flipped.
- **Lean kernel re-check.** Fresh `lake build` (`RC=0`, `39` universal theorems reporting `[]` axioms) followed by `leanchecker --fresh MoeRouterPinningCert` (`RC=0`, peak RSS `145.0 MiB`, well under the `250 MiB` cap).

## 3. Scope and Limitations

The Lean theorems are unconditional within their algebraic model, whereas the numerical cliff ratio (`43602/85 ≈ 513x`) reflects a deliberately sharp synthetic worst case: 256 mutually orthogonal unit-norm experts, fixed geometric top-8 weights, and coarse/pinned grids straddling the boundary gap on every task. Real MoE checkpoints differ in three ways that matter empirically:

- Neighbouring experts in trained weights often share correlated representations rather than lying mutually orthogonal, so swapping an expert for its nearest runner-up can produce a smaller jump than $w(2 - \varepsilon_e)$.
- Softmax renormalisation shifts gate weights smoothly across near-ties, and downstream residual blocks can partially absorb isolated layer-level routing flips.
- The SwiGLU amortised overhead $(b_r - b_e)/(1 + 3 d_{\mathrm{ff}})$ assumes a single linear router $E \times d_{\mathrm{model}}$ paired with three-matrix SwiGLU experts; two-matrix MLPs give denominator $1 + 2 d_{\mathrm{ff}}$, and architectures with shared experts or auxiliary routers carry corresponding adjustments.

Even with those caveats, the structural asymmetry holds: router pinning costs fractions of a hundredth of a bit per weight once $d_{\mathrm{ff}}$ is in the hundreds, removing the discontinuous routing-flip failure mode before expert quantisation noise is touched.

## 4. Files and Reproduction

- [lean/MoeRouterPinningCert.lean](lean/MoeRouterPinningCert.lean) — pure-`Init` Lean 4 formalisation (39 universal theorems, `[]` axioms).
- [lean/lakefile.toml](lean/lakefile.toml) and [lean/lean-toolchain](lean/lean-toolchain) — Lean 4.36.0 build configuration.
- [python/verify_moe_pinning.py](python/verify_moe_pinning.py) — exact integer/rational certificate builder, verifier, and 80-mutant suite.
- [python/certificate.json](python/certificate.json) — deterministic verified 64-task certificate.
- [src/moe_pinning_cert.c](src/moe_pinning_cert.c) — independent strict-C11 verifier with overflow-checked `__int128` rationals and FIPS 180-4 SHA-256.
- [check.sh](check.sh) — end-to-end verification script.

To reproduce every check from this directory:

```bash
CUDA_VISIBLE_DEVICES="" PYTHONDONTWRITEBYTECODE=1 ./check.sh
```
