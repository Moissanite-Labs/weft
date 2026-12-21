# Weft Plasm Substrate & Mitotic Loom (`weft/runtime/plasm`)

Codebase **C1** in [`docs/program/decomposition.md`](../../../docs/program/decomposition.md), implementing Interfaces **I4** ([Shared-Memory Layout](../../../docs/interfaces/I4-shared-memory.md)) and **I7** (Weight Commitments) and consuming Interface **I3** (`weft/runtime/invariants`).

## Purpose and boundary

Manage the 3-tier POSIX shared-memory arena (`540,688` bytes) and execute the models-as-cells engineering contract (#6):
- **Boundary isolation**: `StratifiedMemoryArena` (`focal_workspace` 262,144 B, `sympathetic_ring` 4,096 B, `hippocampal_lattice` 262,144 B, header + lock 12,304 B).
- **Speculative A/B child lineages (#5, #22)**: candidate weight matrices `W_cand_a` and `W_cand_b` are evaluated directly against an explicit `target_out` tensor (`Fitness(target) + alpha * Novelty(hippocampus)`) and committed verbatim only when they reduce target error and pass `weft.runtime.invariants.verify_weight_update_safety_ex` and the watermark check.
- **Core-freezing plasticity mask (#6, #22)**: freezes the first `dim // 4` rows (`mask[:core_rows, :] == 0.0`) so core parameters and embedded provenance watermarks experience zero drift (`core_row_drift == 0.0`) while periphery weights adapt.
- **Provenance watermark threat model (#4)**: embeds the linear mark in the frozen core subspace and verifies both cosine alignment and relative L2 trigger-response drift on every cycle. The distance gate alone is not a provenance control: it limits how much the weights move, not which directions, so a candidate that fails the watermark check is never committed.
- **Clean shared-memory teardown (#17)**: releases all ctypes/numpy memoryviews before closing `SharedMemory`.

## Current layout and lineage

The implemented I4 profile is a native ctypes arena with a 16-byte header,
`float32[256,256]` focal workspace, `float32[1024]` sympathetic ring,
`float32[64,1024]` hippocampal lattice, and 12,288 reserved lock bytes.
The [I4 contract](../../../docs/interfaces/I4-shared-memory.md) specifies offsets,
ABI limits, lifecycle, and the alternative layouts preserved from earlier design
iterations. Equal byte counts do not imply compatible layouts. There is no
in-memory version field or synchronization protocol yet.

Zero-copy applies to the mapped ctypes/NumPy CPU views. Tensor reads explicitly
copy into independent CPU/MPS tensors. The `cryptographic_lock` field is reserved
storage, not an implemented lock or cryptographic guarantee.

[`i4-vectors.json`](i4-vectors.json) is a static, independently specified layout
fixture with little-endian golden samples. `test_plasm.py` compares the producer
to that fixture and exercises both directions of byte exchange with a separately
attached raw consumer mapping.

## Modules

- [`plasm.py`](plasm.py): the arena and the cycle described above. [`__init__.py`](__init__.py) re-exports its public names.
- [`assay_gate.py`](assay_gate.py): the anchored assay gate below. Standalone; no harness calls it yet.
- [`identifiability_gate.py`](identifiability_gate.py): a multi-probe divergence gate, exact Farkas probe identifiability, Helly-swept synaptic corridors, and a fixed-radix quantizer with a Haar probe refresh. Its header states the source proofs are not re-verified here. Standalone; the cycle does not call it.
- [`synaptic_flow.py`](synaptic_flow.py): unit-capacity Dinic routing, min-cut certificates, orthogonal mitosis expansion, and exact `fractions.Fraction` certificates. `identifiability_gate.py` imports the quantizer from it. Standalone; the cycle does not call it.
- [`geosphere_rollback/`](geosphere_rollback/README.md): [`pi16_spec8_lean_bridge.py`](geosphere_rollback/pi16_spec8_lean_bridge.py), 16-byte holonomy checkpoints with rollback and a Spec8 Lean bridge. Its own README gives the scope and the live-Lean boundary. Standalone; the cycle does not call it.

Neither `plasm.py` nor `__init__.py` imports the assay, identifiability, synaptic, or geosphere modules. They sit beside the cycle, tested on their own, until a design decision wires one in.

## Verification

Install the pinned dependencies first. Both CI jobs that run this suite install them before discovery, and the modules import NumPy while four test files import PyTorch (three at module level, one inside a test).

```bash
python3 -m pip install -r scripts/requirements-ci.txt
python3 -m unittest discover -s weft/runtime/plasm -p 'test_*.py'
```

Discovery runs seven test files: [`test_plasm.py`](test_plasm.py) (arena, cycle, I4 fixture), [`test_assay_gate.py`](test_assay_gate.py), [`test_identifiability_gate.py`](test_identifiability_gate.py), [`test_synaptic_flow.py`](test_synaptic_flow.py), [`test_mps_baseline.py`](test_mps_baseline.py) (the committed Paper 1 MPS baseline file and device selection), [`test_report_ownership.py`](test_report_ownership.py) (report contract and arena ownership, #51), and [`geosphere_rollback/test_pi16_spec8_lean_bridge.py`](geosphere_rollback/test_pi16_spec8_lean_bridge.py) (the live-Lean test skips when `lean` is absent).

## Anchored assay gate

[`assay_gate.py`](assay_gate.py) separates a true capability gain from proxy-reward bleed in an A/B assay, the
measurement question raised in the colony review (#111, finding F1). Two mixtures alone cannot tell the two apart:
bleed `alpha` and conversion `c = alpha` give the same observed scores. Given `alpha` from an anchor batch that holds
no item able to truly convert, the gate recovers the selection gain `r` and conversion rate `c` exactly, in
`fractions.Fraction` arithmetic. It is a standalone helper; no harness calls it yet. Tests:
[`test_assay_gate.py`](test_assay_gate.py).
