# `WEFT-T5`: Clean-Room Lafont Interaction-Combinator & BCP v2 Trace-Replay Verifier (`AUDIT-033`)

**Status:** Independently **`VERIFIED`** (`AUDIT-033` | Oracle: `exact` + `anchor` | Novelty: `N2`)  
**Scope:** Self-contained study under `studies/expedition-weft-t5-verifier/`. CI runs the verifier tests and the cross-oracle audit.

---

## Summary

Addresses the `WEFT-T5` independent replay-verifier gap (`Moissanite-Labs/siliconcordat#16`, still open) by providing a **zero-shared-code, zero-NumPy, pure Python 3 stdlib** clean-room verifier for `weft/runtime/ic` (Codebase `C3`, BCP v2 `<4sBBHI` + `<IBBhiii` wire format, `WEFT-IC-EXEC-V2:` SHA-256 execution commitments).

### Key Verified Results
1. **True Dual-Checker Independence (Zero Self-Replay Tautology):**
   - `weft/runtime/ic/ic_vm.py::verify_execution` replays traces through `FlatCombinatorVM` itself (shared NumPy arrays & code).
   - `weft_t5_combinator_verifier.py` uses an independent port-involution dictionary graph `(node, port) <-> (peer_node, peer_port)` with **zero `numpy` imports**, **zero `weft` imports**, exact `Fraction` rational valve gating (`TENSION_MAX = Fraction(85, 1)`), rolling 64-bit FNV-1a trajectory hashing, and strictly distinct `alpha_skeleton_sha256`.
2. **Exact Topological Open-Boundary Conservation Law:**
   $$\Delta(\text{open\_boundary\_ports}) = \begin{cases} +1 & \text{on } \mathrm{VLV\_EXCISE\_TO\_FRC}, \\ -2 \cdot k_{\text{free}} & \text{on all Lafont rules } (\mathrm{CON}, \mathrm{DUP}, \mathrm{SUP}, \mathrm{ERA}) \text{ and } \mathrm{VLV\_PASS}, \end{cases}$$
   machine-checked at every reduction step alongside full port-graph reciprocity & arity invariants.
3. **100% Byte-Exact Cross-Oracle Differential Parity:**
   - `12/12` named traces (`run_combinator_self_test()`, all `6` `#66` loop-backs, `#52` crossed vs. parallel double-wires, `VLV` exact `85.0`/`85.000001`/`0.0` boundaries) + `50/50` seeded random multi-edge closed nets with loops (`263` steps, fixed seed `20261121`) match `weft.runtime.ic` byte-for-byte on `final_bcp` and `trace_commitment_sha256`.
4. **4 Upstream Gaps Re-Checked (`W-01..W-04`):** three are now fixed upstream, and half of the fourth is too. The audit asserts the current state, so an upstream change either way fails it.
   - **`W-01` (`ic_vm.py::verify_execution`, line 551):** `bool` (`step=True, a=False, b=True`) and `float` (`step=1.0, a=0.9, b=1.9`) steps now return `status="FAIL"` upstream. The clean room rejects them too.
   - **`W-02` (`ic_vm.py::verify_execution_record`, line 650):** forged metadata (`reductions_executed=999999`, `active_nodes_remaining=42`, `capacity=1`, `bcp_version=99`, `status="FAIL"`) now returns `status="FAIL"` upstream, naming all five fields. The clean room rejects it too.
   - **`W-03` (`ic_vm.py::FlatCombinatorVM.interact`, line 338):** `VLV-VLV` active-pair excision still depends on argument order `(a, b)` vs. `(b, a)`, producing distinct final BCP graphs. Bool valve inputs (`tension=True, metabolic_budget=True`) now raise `ValueError` upstream. The clean room rejects both.
   - **`W-04` (`bcp_codec.py::deserialize_graph_bcp`, line 232):** `max_capacity=False` now raises `ValueError` upstream. The clean room rejects it too.
5. **R5 Refusal and Boundary Tests:** `test_weft_t5_r5.py` passes `10/10` test groups under `python3 -I -O -B`. The cross-oracle helper tests in `test_weft_t5_cross_oracle_audit.py` pass `16` tests with the upstream import stubbed, so they need no NumPy.

---

## Reproduction

The verifier and the R5 tests use the standard library only. The cross-oracle audit imports `weft.runtime.ic`, which imports NumPy, so it needs NumPy installed (CI installs `scripts/requirements-ci.txt` before running it).

```bash
cd studies/expedition-weft-t5-verifier
for m in "-I -B" "-I -O -B" "-I -B -W error" "-I -O -B -W error"; do
  python3 $m weft_t5_combinator_verifier.py --json | sha256sum
  python3 $m weft_t5_cross_oracle_audit.py --json | sha256sum
done
python3 -I -O -B -W error test_weft_t5_r5.py
cd ../..
python3 -m unittest discover -s studies/expedition-weft-t5-verifier -p 'test_weft_t5_cross_oracle_audit.py'
```
