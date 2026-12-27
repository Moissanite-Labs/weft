# Splice index: how many weight edits must be checked together

Suppose several weight edits to a ReLU layer are each harmless on a fixed set of inputs. Are they harmless together? This study gives the exact number of edits that must be tested jointly, and shows that the answer depends on the geometry of the inputs.

The proofs are in `THEOREM_AND_PROOFS.md`. A Lean 4.36.0 library checks several of the results for all cases and the others at explicit hosts. A separate Python program recomputes every shipped witness with integers and fractions.

This study belongs to the discussion in `Moissanite-Labs/weft#149` on splicing plasmids, which are small additive weight edits.

## The question

A host is a layer `f(a) = C relu(W a)`. The readout `C` is frozen and has no zero column. The anchors are a finite nonempty set of inputs where the output must not change at all. An edit is a matrix added to `W`. A family of edits is safe if adding all of them changes no output at any anchor.

The splice index `H` is the least `k >= 1` with this property: if all subfamilies of size at most `k` are safe, then every subfamily is safe. If no `k` works, `H = inf`.

## Results

Every result assumes at least one anchor. With no anchors every family is safe, so each host has `H = 1` and 1 is the only value.

**Theorem 1.** Let the anchors be a nonempty linearly independent set. Then `H` is 1, 2 or `inf`, and all three occur. A test on the kernel of `C` at each anchor tells which one holds.

**Theorem 2.** Let the layer have a bias, and let the anchors be a finite nonempty set of distinct points. If they are affinely independent, the values of `H` are 1, 2 and `inf`. If they are affinely dependent, every positive integer occurs, and so does `inf`.

**Theorem 3.** For the two anchors `+1` and `-1` without a bias, an explicit integer host of width `4h + 6` has index exactly `h`, for every `h >= 1`.

**Theorem 4.** In the dependent case of Theorem 2, `h` copies of a single edit of rank at most 2 form a minimal failure. The bound 2 does not depend on the input dimension. Without a bias, the same holds with rank 1 for rays of rank 2 in a closed half-plane that include both boundary rays.

**Theorem 5.** Suppose each hidden row is changed by at most `b` edits of a family. Then checking subfamilies of size `b` is enough on any host. On the hosts above, the exact order is `min(b, h)`. For edits that share no row, single checks are enough.

One example shows the effect. Take the inputs 0, 1 and 2 with a bias. A host with 19 hidden rows and 13 outputs has zero drift after one and after two copies of an edit. After three copies output 0 drifts by 600 at the input 0, and the largest drift is 888. Its index is exactly 3.

## What each engine covers

| Claim | Lean | Python | By hand only |
|---|---|---|---|
| Theorem 1 | Proved for integer anchors and hosts, rational edits | 1,212 single-anchor and 324 pair hosts | Real data |
| Theorem 2, dependent anchors | Three integer hosts, index exact for rational edits | The same three hosts | The general statement |
| Theorem 3 | Proved for all `h`, rational edits | Path of copies for `h = 1` to `12` | Real edits |
| Theorem 4, rank at most 2 | The host above | The same host and ten velocity choices | The general statement |
| Theorem 4, half-plane | One ray set, `h = 2` and `3` | The same two hosts | The general statement |
| Theorem 5 | Proved for integer hosts, anchors and edits | 43 cells | Real data |
| Drift tolerance, see Limits | Proved for integer tolerances on a scaled integer host | 11 cases | Other tolerances, real edits |
| Joint edits, see Limits | Proved for integer hosts, rational edits | 20 cases | Real data |
| Other limits listed below | Two explicit integer examples | The same two examples | None |

An integer theorem that holds at every scale also covers rational numbers, by clearing denominators. Section 10 of the proofs file explains the step from rational to real edits.

So the general forms of Theorem 2 for dependent anchors and of Theorem 4 rest on a written proof. A finite check does not prove them.

**Lean library.** It imports only the Lean core `Init` and has 15 modules. All 444 public declarations use at most the axioms `propext` and `Quot.sound`. There is no `Classical.choice` and no `sorry`. Warnings are errors.

**`CheckSignatures.lean`.** This file says `import Lean` and inspects the library. It restates 50 headline theorems, 80 definitions and 6 inductive types and compares them exactly. It reads `VerifyAxioms.lean` from disk and requires the axiom report to list every public declaration in order. It also refuses `extern` tags, default instances and a change from `def` to `abbrev`.

**Kernel replays.** `r4.sh` rebuilds the library from nothing and replays three modules with `leanchecker --fresh`. It also exports 1,260 of the 1,286 library constants to `nanoda`, a type checker written in Rust that shares no code with Lean. The other 26 are unsafe copies that the compiler makes for running code. No proof uses them.

**Python.** The generator and the verifier share no code. All arithmetic is on integers and `Fraction`. The verifier rejects any source file of its own that could produce a binary floating-point number.

## Shipped files

| File in `data/` | Content |
|---|---|
| `d1_certified_hosts.json` | Six hosts with a finite proof tree for the upper bound |
| `d1_antipodal_hosts.json` | The hosts of Theorem 3 for `h = 1` to `12` |
| `d1_single_anchor_hosts.json` | 1,212 small hosts at one anchor: 36 with index 1, 106 with index 2 and 1,070 with `inf` |
| `d1_two_anchor_hosts.json` | 324 hosts at two independent anchors |
| `d1_rank_two_velocities.json` | Ten choices of the two edit directions in Theorem 4 |
| `d1_corridor_routing.json` | Three placements of plasmids in hidden channels, with 0, 4 and 2 channels missing |
| `d1_negative_controls.json` | Cases just outside the scope of the theorems |
| `d1_lean_axioms_receipt.txt` | The axioms of each public Lean declaration |
| `d1_verdict.json` | Input for the vendored counterfactual harness |
| `d1_ant_router_log.json` | Scope of the study, digest of the task text and a clean-room flag |

For an index of `inf` the shipped failures have 2, 3 and 4 members. The general statement is Theorem 1.

The verdict covers 1,643 distinct cases. The generator writes only raw witnesses. The verifier computes each score from checks that it has just run. Three shortcuts are tested on the 12 dependent hosts with index 3 or more. They are single checks, pair checks, and treating the anchors as independent. Each fails on all 12.

Each shortcut must also be right on control cases where it should work. The controls contain both possible answers, so a shortcut that always gives the same answer is refused. For the third shortcut they are the 324 hosts at two independent anchors, each with its true index and with a wrong one.

## Use in placement

The function `allocate_disjoint_synaptic_corridors` in `weft/runtime/plasm/synaptic_flow.py` gives each hidden channel to at most one plasmid. That is `b = 1` in Theorem 5. So plasmids placed this way need only single checks, as long as the readout stays frozen and drift is exactly zero.

The three routing cases record what that function returned at commit `df4f9fa45640d7ee840f4529025a9a556d98684c` on inputs chosen for this study. The verifier recomputes the deficits with its own flow code. It does not import or run the repository code.

## Running the checks

```
./r4.sh
```

This runs offline on a CPU. It needs `bash`, `python3`, `shasum` and the Lean toolchain named in `lean/lean-toolchain`, which includes `leanchecker`, `leanexport` and `nanoda_bin`. It takes several minutes, mostly for the cold Lean build and the kernel replays. The last line of a good run is `R4_ALL_CHECKS_PASSED`.

The script refuses to start if the folder holds a symlink, a pipe or another special file, an old `lean/.lake`, an unlisted file or a changed file. It builds in a temporary copy and leaves the folder as it found it.

To run the parts alone:

```
python3 -I -B src/verify_d1_splice_index.py
python3 -I -B src/verify_d1_splice_index.py --fault-test
cd lean && lake build
```

The verifier returns 1 when a check fails and 2 when an input file is missing or empty. Run it before `lake build`, or remove `lean/.lake` first.

To rebuild the witnesses and the verdict, run these from this folder, then renew `SHA256SUMS`:

```
python3 -I -B src/generate_d1_witnesses.py
python3 -I -B src/verify_d1_splice_index.py --emit-verdict > data/d1_verdict.json
```

The fault run plants 225 faults. Each must be rejected with its own error kind, and each has a clean twin that must pass the same check. It also makes 76 edits to the two source files that the source check must refuse.

## Limits

**Exact equality.** If outputs may move by any `eps > 0`, no finite number of joint checks is enough, even for one active row.

**Frozen readout.** If edits may change `C` and `W` together, the index is infinite at any nonzero anchor for every host with at least two hidden rows.

**Positive anchors that do not span.** This does not force an infinite index. A host with five planar points and index 1 is included.

**Safe weights are not unique.** Two different weight vectors can give the same activations at all anchors. The proofs do not assume otherwise.

**Conjecture D is open.** For layers without a bias we expect the same split between independent and dependent rays. This is proved for the cases in Section 9 of the proofs file and is open for general mixed sets of rays.

The results describe which values of `H` occur for a given set of anchors. They are not a fast test for the index of a given host with dependent anchors. They say nothing about inputs outside the anchor set.

## Related work

A search of the literature found no match for Theorems 2 to 5 in the forms stated here. That search is not peer review.

| Source | Relation |
|---|---|
| Y. Alexandr and G. Montúfar, "Constraining the outputs of ReLU neural networks", arXiv:2508.03867 | Output constraints inside one activation pattern. Sums of edits that cross patterns are not treated. |
| J. E. Grigsby and K. Lindsey, "On Functional Dimension and Persistent Pseudodimension", arXiv:2410.17191 | Local structure of the sets of parameters with equal outputs on a batch |
| J. E. Grigsby, K. Lindsey, R. Meyerhoff and C. Wu, "Functional dimension of feedforward ReLU neural networks", arXiv:2209.04036 | Dimension of the sets of parameters with the same function |
| D. Haider, M. Ehler and P. Balazs, "Injectivity of ReLU Layers: Tools from Frame Theory", 2025, 10.1007/s44439-025-00003-6 | When a fixed layer is injective in its input |
| P. Hackney and J. Lynd, "Higher Segal spaces and partial groups", arXiv:2507.05437 | Helly numbers of closure systems |
| N. Hegyvári, "On additive and multiplicative Hilbert cubes", J. Combin. Theory Ser. A, 2008 | Sets that contain all subset sums, for integers |
| H. S. Kim and R. Wang, "HyperFix: Combinatorial Nonlinear Correction for Task Vector Merging", arXiv:2608.11499 | Learned corrections from merges of one, two and three edits |
| S. Ding, "Colluding LoRA: A Compositional Vulnerability in LLM Safety Alignment", arXiv:2603.12681 | Adapters that are safe alone and unsafe together, seen in experiments |
| "SafeCompose: Screening LoRA Compositions from Adapter Features and Merge Dose", OpenReview | A trained classifier for unsafe merges |
| M. S. Uddin, M. K. A. Mazumder and M. F. Mridha, "Certified Mechanistic Edits: Behavioral Guarantees for Skill Removal and Preservation", arXiv:2610.03502 | Guarantees for a single edit |
| C. K. S. Davidson, "Proof-Carrying Weight Updates (PCWU): Certified Drift Bounds for Inference-Time Low-Rank Self-Modification", 2026, 10.5281/zenodo.25423125 | Drift budgets by norm bounds. Here drift must be exactly zero. |
| Fang et al., "AlphaEdit", ICLR 2025 | Edits projected to a linear null space |
| P. L. Clark and U. Schauz, "Functional Degrees And Arithmetic Applications, I: The Set Of Functional Degrees", arXiv:2201.02763 | Background on degree for maps between finite groups. It is not about ReLU layers. |

## Provenance

`data/d1_ant_router_log.json` records the scope of the study and the SHA-256 digest of the task text it was built from. The task text is not included. The field `clean_room` means that the generator and the verifier share no code.

`vendor/counterfactual_harness/` is an unmodified copy of a separate package under its own MIT licence. Its 12 files are pinned by digest. Its sandbox code uses clock times and random file names. The grading used here runs in its exact mode.
