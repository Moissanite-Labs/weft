# Paired-RoPE Hermitian Lift

This CPU test checks whether a memory can read back a table entry after its position changes. It writes the bitwise exclusive OR (XOR) of each row and column number, then reads the cells in a different order. All three table sizes score 100.00% with position rotations on.

## Why the same key can look different

Rotary position encoding (RoPE) turns each pair of coordinates through an angle that depends on position. An earlier test scored 100% at fixed positions and 14.44% when positions changed. The memory multiplied neighbouring coordinates after rotating them. Those products mix frequencies at `theta_i +/- theta_j`, so the address oscillates as the same key moves. The 16 episodes below give 16.41% for that method on 8x8.

The lift builds a new address from groups of eight coordinates. Within each group, four two-dimensional vectors rotate at the same frequency. For two such vectors, the dot product `u.v` measures alignment and the signed area `u x v` records orientation. Both stay fixed when the vectors turn together. They form the real and imaginary parts of the Hermitian product `conj(u) * v`.

Each group contributes six dot products and two signed areas, giving 64 features in all. RoPE stays on. Only the memory address cancels the shared rotation. Linear attention can keep its usual frequencies.

## Measured accuracy and drift

The full run uses 16 episodes, seed 17, 64 dimensions and decay factors of 0.25, 0.70 and 0.96. Reads span positions 2049 to 4095 in the first three columns. Drift is the largest absolute change in any address coordinate from position zero, measured on the first two 8x8 episodes.

| Variant | `2x2` (`t=4095`) | `4x4` (`t=4095`) | `8x8` (`t=4095`) | `8x8` (`t=1e6`, no-decay) | Max Drift `t=4095 / 1e6` |
|---|---:|---:|---:|---:|---:|
| `linear_rope` | `46.88%` | `26.56%` | `14.06%` | `12.50%` | `9.54e-1 / 8.24e-1` |
| `naive_roll_rope` | `48.44%` | `32.03%` | `16.41%` | `11.13%` | `8.18e-1 / 8.45e-1` |
| `naive_roll_nope` | `100.00%` | `100.00%` | `100.00%` | `100.00%` | `0 / 0` |
| `hermitian_pair4_rope` (`32` feats) | `100.00%` | `100.00%` | `79.39%` | `79.39%` | `2.22e-16 / 2.22e-16` |
| `hermitian_sym_only_rope` (`16` `s_r`) | `100.00%` | `99.61%` | `46.00%` | `46.00%` | `2.22e-16 / 2.22e-16` |
| `hermitian_anti_only_rope` (`16` `a_r`) | `100.00%` | `100.00%` | `45.41%` | `45.61%` | `2.22e-16 / 2.22e-16` |
| **`hermitian_group8_64_rope` (`64` feats, RoPE ON)** | **`100.00%`** | **`100.00%`** | **`100.00%`** | **`100.00%`** | **`2.22e-16 / 2.22e-16`** |

## Does the answer follow the stored table?

A Latin square uses each label once per row and column. Replacing XOR with addition modulo the table size preserves those counts. Reading the stored table scores 100%. Scoring against the other table gives exactly the share of cells they have in common, 75% on 4x4 and 56.25% on 8x8.

An intercalate swap exchanges two labels in a 2x2 block while preserving the counts. One swap changes four answers and two disjoint swaps change eight. Agreement with the original falls to 75% and 50% on 4x4, and 93.75% and 87.5% on 8x8.

The verifier catches six planted faults. They change the frequencies, remove the products, reverse the sign of query areas, rescale the rotation, use keys from another episode or count two swaps as one.

## Limits

At one million positions, per-token decay underflows in double precision (`0.96^1000000 = 0`). This code counts steps of 64 positions. The slowest factor survives at step 15625, but its ridge penalty exceeds the `1e200` cutoff. The verifier skips that term and the faster factors have underflowed. Accuracy with decay is 0.00%. The far column disables decay to isolate rotation.

This is a CPU test on generated tables with no trained weights (`WEIGHTS=0`). It does not measure training, language prediction or GPU performance.

## Reproduce

Run from this directory with Python 3.14 and the standard library.

```sh
sha256sum -c SHA256SUMS
CUDA_VISIBLE_DEVICES="" python3 -I -B verify_paired_rope_hermitian.py --fast
CUDA_VISIBLE_DEVICES="" python3 -I -B verify_paired_rope_hermitian.py
```

Both modes run all 337 exact fraction checks and all six faults. Fast mode uses three episodes, reuses matrix decompositions and computes only the rows each read needs. The default runs all 419 checks across 16 episodes.
