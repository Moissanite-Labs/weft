# MesaNet `LDLT` SPD Guard, Adaptive Bimodal CG Stagnation Detector & Spectral Condition Cap

Pure-stdlib, pure-$\mathbb{Z}/\mathbb{Q}$ (`fractions.Fraction`) exact verification study and reusable guard primitives for symmetric positive-definite (SPD) regularized associative-memory linear solves $(H_t + \Lambda)^{-1} q$ in recurrent/delta-rule memory architectures.

Status, checked 2026-12-22 on main `070fdef5`: the study landed under #242, closed 2026-11-30. Issues #241 and #230 are open. Issue #308 is open; its boundary fix merged in pull request #309 on 2026-12-15. CI runs this suite in the verify job. The suite has 9 tests.

## Scope & Files

- [`mesanet_spd_cg_guard.py`](./mesanet_spd_cg_guard.py): Zero-dependency, pure-$\mathbb{Q}$ (`0` floats, `0` true divisions `/`, `0` power operators `**`, `0` bare `assert`s) implementation of:
  1. **Root-free exact `LDLT` SPD guard (`ldlt_decompose_q`, `ldlt_spd_guard`, `require_spd_q`):** rejects empty, non-square, asymmetric, singular, and indefinite Gram states before conjugate-gradient (CG) readout.
  2. **Exact CG solver & adaptive bimodal stopping (`cg_solve_exact`, `evaluate_adaptive_bimodal_heads_q`):** enforces strict quadratic energy descent $\phi_2(x_{k+1}) < \phi_2(x_k)$, pairwise residual orthogonality $r_i^\top r_j = 0$, and $A$-conjugacy $p_i^\top A p_j = 0$, certifying exact termination at $n \in \{2, 3, 4, 6, 8, 12, 16\}$, in 2, 3, 4, 6, 6, 6, and 6 steps in the certificate.
  3. **Exact IEEE-754 RNE `BF16` simulator & stagnation detector (`bf16_round_q`, `bf16_cg_trace`, `detect_cg_stagnation_q`):** detects false-convergence CG residual stagnation by comparing the recurred residual against the true recomputed residual $\|q - A x\|^2$.
  4. **Spectral condition-number cap & precision-cliff verifier (`verify_spd_regularization_q`, `verify_spectral_diag_floor_q`, `verify_kappa_cap_separation_q`, `verify_precision_cliff_q`):** separates uncapped repeated-token Gram divergence from decay-bounded conditioning and certifies the `BF16` vs `FP32` precision cliff.
  5. **Parsing boundary and certificate (`parse_q`, `parse_strict_json`, `canonical_json_bytes`, `check_pure_q_ast`, `build_certificate`, `verify_committed_certificate`):** non-canonical rationals, bytes input, float and duplicate-key JSON, and relative imports of banned modules fail closed with error codes.
- [`test_mesanet_spd_cg_guard.py`](./test_mesanet_spd_cg_guard.py): Deterministic unit & tamper-rejection suite (AST purity, `LDLT` reconstruction, CG invariants, bimodal stopping, `BF16` SPD break, stagnation detection, negative controls, certificate tamper checks, isolated CLI parity, boundary inputs failing closed with codes, and overflow, cycle, symlink, spec, and element-shape cases). 9 tests.
- [`mesanet_spd_guard_certificate.json`](./mesanet_spd_guard_certificate.json): Pinned canonical JSON certificate with self-checked `certificate_sha256`.

## Exact Verified Witnesses

1. **Fixed-Step Truncation Residual Floor & Bimodal Adaptive Step Cut:**
   - $n = 4$ ($\mathrm{diag}(1, 10, 100, 1000)$, $q = \mathbf{1}$), truncated at $k = 2$: exact relative squared residual `272301183/226686622` $> \epsilon^2 = 10^{-8}$, whereas exact CG reaches `0/1` in $4$ steps.
   - $n = 32$ ($\mathrm{diag}(1^2, \dots, 32^2)$, $q = \mathbf{1}$), fixed `30`-step truncation: exact relative squared residual `5101231508335516506984415429003/312884164917861472849175151022848` $> 10^{-8}$, whereas exact CG reaches `0/1` in $32$ steps.
   - `16`-head `32x32` bimodal workload (`14` fast heads converging in `4` steps + `2` slow ill-conditioned heads taking `31` steps at $\epsilon = 10^{-4}$): adaptive relative-residual stopping cuts mean CG steps from `30` to `59/8` (`7.375`), a `240/59` ($\approx 4.07\times \ge 2\times$) reduction without under-solving stiff heads.
2. **`BF16` SPD Break, Swamping, & CG Stagnation Detection:**
   - $H_{\text{exact}} = [[1027/8, 515/256], [515/256, 65/2048]]$ has $\det = 1795/65536 > 0$ (strictly SPD), while its IEEE-754 RNE `BF16` representation has $\det = -1/4096 < 0$ (indefinite, caught immediately by `ldlt_spd_guard`).
   - Sequential `BF16` update swamping: $\mathrm{bf16}(\mathrm{bf16}(64 + 1/4) + 1/4) = 64/1$ (losing $+1/2$).
   - On $A_2 = [[257/4, 48], [48, 145/4]]$, $q_2 = [1, -1]$: exact CG exhibits a transient Euclidean residual spike at step 1 (`2/1 -> 6272/81`) before vanishing at step 2 (`0/1`). Under `10`-step `BF16` CG, the recurred residual appears tiny (`2153/262144 < 1/100`) while the true residual stagnates at `93433/4096` ($> 3\|q_2\|^2 = 6$), which `detect_cg_stagnation_q` flags cleanly. The certificate records no false positive on the exact $A_2$ iterates.
3. **Spectral Condition Cap & `BF16` vs `FP32` Precision Cliff:**
   - Singular rank-1 Gram $H_{\text{sing}} = [[1, 2], [2, 4]]$ fails `ldlt_spd_guard` when $\Lambda = 0$, and passes with diagonal Rayleigh floor $\ge 1/4$ once regularized by $\Lambda = \frac{1}{4} I$.
   - Under repeated unit-norm writes over $t = 2000$ steps, an uncapped recurrence reaches $\kappa = 8001/1$, whereas capping the decay gate at $0 \le \gamma_t \le b_\gamma = 399/400$ keeps $\lfloor \kappa_{\text{capped}} \rfloor = 1590 < 1601/1 = 1 + 4/(1 - b_\gamma)$ uniformly for all $t \ge 0$.
   - At $\kappa_{\max} = 1601$: $\kappa_{\max} \cdot 2^{-7} = 1601/128 > 1$ (`BF16` loses full mantissa precision), while $\kappa_{\max} \cdot 2^{-23} = 1601/8388608 < 1/5000$ (`FP32` retains wide margin).
4. **Negative Controls:** `14/14` deep semantic must-fail controls (singular/asymmetric/indefinite Gram matrices, non-orthogonal residuals, non-conjugate directions, energy increase, boundary tolerance failures, step-cut below `2x`, `BF16` indefinite admission, swamping miss, uncapped condition blowup, diagonal floor violation, precision-cliff under-estimate, and float/duplicate-key JSON injection) are rejected deterministically.

## Relevance to Read-Side Addressing & Frozen-Backbone Diagnostics

In delta-rule and least-squares memory retrofits (see issue `#241` §2.B and `#230`, both open), crowded keys raise the key-Gram condition number $\kappa(H_t + \Lambda)$ and amplify read-side sensitivity even when written content remains intact. These exact guards separate numerical readout failures (asymmetry, indefiniteness under low-precision storage, fixed-step under-solving, false-convergence `BF16` residual stagnation, and uncapped decay growth) from representation-level addressing errors.

## Reproduction (CPU-Only, 3-Mode Isolated Parity)

CI runs the lane check and this suite in the verify job. In the block below, `--check` is the certificate parity step, the hash is of the `--json` standard output, and the final status line assumes a clean tree before the run.

```bash
python3 -m unittest discover -s scripts -p test_check_lanes.py
python3 scripts/check_lanes.py

for flags in "-I -B" "-I -O -B" "-I -B -W error"; do
  PYTHONDONTWRITEBYTECODE=1 python3 $flags studies/mesanet-spd-cg-readout-guard/mesanet_spd_cg_guard.py --check --json > /tmp/weft_guard.json
  sha256sum /tmp/weft_guard.json
  PYTHONDONTWRITEBYTECODE=1 python3 $flags -m unittest discover -s studies/mesanet-spd-cg-readout-guard -p 'test_*.py'
done
rm -f /tmp/weft_guard.json
test -z "$(git status --porcelain)"
```
