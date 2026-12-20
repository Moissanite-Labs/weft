# Weft Invariants Gate (`weft/runtime/invariants`)

Codebase **C2** in [`docs/program/decomposition.md`](../../../docs/program/decomposition.md), implementing Interface **I3** ([`docs/interfaces/I3-invariant-gate.md`](../../../docs/interfaces/I3-invariant-gate.md)).

## Purpose and boundary

Provide pure, zero-side-effect safety predicates and canonical conformance vectors shared across the Python runtime (`plasm`, `ic`, `gateway`), the browser port (`site/assets/js/invariant-gate.js`), and the bare-metal C11 header (`weft_invariants.h`).

- **Owns**:
  - `invariants.py`: baseline-relative Frobenius distance gate (`||W_cand - W_base||_F <= r_invariant`), metabolic budget precondition (`budget >= cost > 0`), organizational/cellular tension bound (`0 <= tension <= 85.0`), and the 15% upstream / 85% weaver metabolic valve split.
  - `vectors.json`: cross-language conformance test vectors (38 cases: 24 weight updates, 8 tension bounds, 6 royalty splits).
  - `eval_harness.py`: fixed evaluation harness for the gate (#223). Runs every weight-update vector under three radius factors and three budgets, plus one adaptive sequence where accepts move the baseline and spend budget. Writes `eval_results.json`; `--check` recomputes and fails on drift, and CI runs that check.
  - `eval_results.json`: the committed harness table. Regenerate with `python3 weft/runtime/invariants/eval_harness.py` from the repository root. Never edit by hand.
  - `weft_invariants.h`: bare-metal C11 header repaired from `weft/terrafab-calc.md:50-100` (fixes M1 compared-sizes trap and M6 budget pre-check order). The weight gate also keeps a `float32` budget moving when the step is smaller than one unit in the last place, compares the radius in `double` before any `float` cast, and can reject a bit change on indices marked by an optional `locked_mask`. The 7-argument `weft_verify_weight_update_safety` entry point is unchanged.
  - `test_invariants.py`: Python verification against all cases in `vectors.json` (list and PyTorch fast paths), plus compilation and execution of `test_invariants_c.c` and `test_invariants_state_parity_c.c`, and a 256-vector C11-vs-Python differential stream.
  - `test_invariants_c.c`: compiled C11 conformance runner that parses `vectors.json` directly, runs one direct Zeno sub-ULP loop (not expressible as a single JSON vector), and can read the differential binary stream from the Python test.
  - `__init__.py`: package exports for the gate names above.
  - `test_eval_harness.py`: tests for the fixed evaluation harness (13 test methods).
  - `test_invariants_overflow_zeno.py`: scaled Frobenius norm parity and Zeno budget floor regression tests (6 test methods).
  - `test_invariants_state_parity_c.c`: C11 remaining-budget parity, negative-cost block, and 100,000-step Zeno sub-ULP monotonicity checks, compiled and run by `test_invariants.py`.
- **Dependencies**: Python 3 standard library (`math`, `json`, `pathlib`), optional fast-path for `torch.Tensor`, and a standard C11 compiler (`cc`/`clang`/`gcc`) for header verification.

## Verification

```bash
python3 -m unittest discover -s weft/runtime/invariants -p 'test_*.py'
node --test weft/runtime/aywa/test_invariant_gate.mjs
```
