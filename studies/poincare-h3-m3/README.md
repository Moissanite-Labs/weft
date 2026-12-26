# Causal Poincaré ball and M₃ memory edits

This NumPy study lets model developers test how quantisation changes a token state and how much a memory edit can change one output while preserving others. Both checks run on a CPU with synthetic inputs.

## Run from the repository root

```bash
export CUDA_VISIBLE_DEVICES="" HF_HUB_OFFLINE=1
study=studies/poincare-h3-m3
python3 -I -B "$study/verify.py"
python3 -B -m unittest discover -s "$study" -p 'test_*.py'
```

[The tests](test_poincare_m3.py) also run under pytest. They compare the JSON bytes from `-I -B`, `-I -O -B` and `-I -B -W error` on the same machine. CI generates Gaussian projections and needs no model cache. Its numerical results differ from the frozen projections below.

To match CI, use Python 3.12 with the packages pinned in [scripts/requirements-ci.txt](../../scripts/requirements-ci.txt). The checks allow FP64 depth-law error and anchor drift up to `1e-14` to account for rounding across NumPy and BLAS builds.

To reproduce the tables with local files, pass the first BF16 shard of `nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16` (revision `d6a003a0790b`) and the BF16 file of `google/gemma-4-E2B-it` (revision `4adf15748de9`).

[The verifier](verify.py) checks the hashes of the top left 256 × 256 entries of each matrix before running. It reads Dory layers 14, 15, 19 and 20 in order and Gemma down projections 4 to 19.

With `--shards`, it checks the measured crest, drift, reductions and recall against the table values at their displayed precision.

```bash
python3 -I -B "$study/verify.py" --shards "$DORY_SHARD" "$GEMMA_SHARD"
```

## Causal spinor updates in $\mathbb H^3$

[The ball update](poincare_h3.py) maps each triple $x$ to $x/\sqrt{1+\|x\|^2}$. A Cayley rotation followed by a Möbius translation along the field axis keeps it inside the unit ball. This conformal map preserves angles locally. The ball path never calls root mean square normalisation (RMSNorm). On the sphere the formula agrees with bounded Landau–Lifshitz–Gilbert damping (BoundedLLG).

Each step mixes the current token with the mean up to and including that token. All other operations act within a row, so changing a suffix leaves the prefix unchanged at each step. The A3 check compares the bit patterns of prefix values. None changed across 2,160 comparisons (five seeds, three methods, three precisions, eight steps and six cuts). The same check detected a planted read of the next token.

Each token has 85 triples. W8A8 and W4A8 round weights to eight or four bits per value and projection inputs and outputs to eight bits. Each row has its own symmetric scale. States stay in FP64. Crest is the mean ratio of peak absolute value to root mean square per token. Drift is the relative L2 error against each method's own FP64 run after eight steps (K8).

| Method | W8A8 crest | W8A8 drift | W4A8 crest | W4A8 drift |
| --- | ---: | ---: | ---: | ---: |
| RMSNorm | 3.681 | 0.010465 | 3.676 | 0.118445 |
| RMSNorm + BoundedLLG | 1.725 | 0.010635 | 1.726 | 0.143620 |
| `poincare_h3` | 2.073 | 0.008349 | 2.076 | 0.113428 |

| Ball comparison | Reduction |
| --- | ---: |
| W8A8 crest reduction against RMSNorm | 43.7% |
| W8A8 drift reduction against RMSNorm | 20.2% |
| W4A8 drift reduction against RMSNorm | 4.2% |
| W8A8 drift reduction against RMSNorm + BoundedLLG | 21.5% |
| W4A8 drift reduction against RMSNorm + BoundedLLG | 21.0% |

The BoundedLLG control based on #557 kept the lower crest at both precisions. End-to-end perplexity on a trained language model awaits Stage 2 GPU runs.

## How much can an edit recall?

[The injector](m3.py) adds the layer outputs with no downstream gain. Recall is one minus the relative error in the requested change, a unit vector $r$. The key $k$ has unit length. The orthonormal columns of $X$ are anchors whose outputs must stay fixed. Anchor drift is the largest L2 change among those outputs.

Write $P=I-XX^\top$ and let $\theta$ be the angle from the key to the orthogonal complement of the anchors. Then $\|Pk\|=\cos\theta$. Measuring the angle from the anchor span instead gives the sine of that angle. For any edit $A$ with $AX=0$ and Frobenius norm at most $\tau$,

$$
\|Ak\|=\|APk\|\leq \tau\|Pk\|.
$$

The rank-one edit $\tau r(Pk)^\top/\|Pk\|$ attains this bound. The FP64 implementation treats lengths up to $10^{-14}$ as zero. Aligning all changes with $r$ and scaling them together to avoid overshoot gives exact recall $\min(1,\tau\sum_\ell\|P_\ell k_\ell\|)$. For a fixed angle this is $\min(1,L\tau\cos\theta)$.

With $\tau=0.15$ and $\cos\theta=0.5$, the first depth with full recall is $L^*=14$. Across five seeds and 16, 64 or 128 anchors, the largest discrepancy from the law was $2.45\times10^{-15}$ or less. At depth 14 the maximum anchor drift was $2.39\times10^{-16}$.

| Depth | 1 | 4 | 8 | 12 | 14 | 16 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mean recall | 7.5% | 30% | 60% | 90% | 100% | 100% |

At depth 14, the naive low-rank adaptation (LoRA) follows the key with total anchor drift capped at 0.01. The random subspace lies orthogonal to the anchors. The optimised LoRA fits both factors under the projection constraint.

| Control | Mean recall at depth 14 |
| --- | ---: |
| Naive capped LoRA | 3.36% |
| Random 16-dimensional subspace | 30.69% |
| Optimised rank-16 LoRA | 99.89% |

## Why rotating only the key changes recall

Applying the same orthogonal $Q$ to the key and anchors gives $P'=I-(QX)(QX)^\top=QPQ^\top$. Hence $P'Qk=QPk$ and its length stays fixed. The shared rotation kept recall at 60% after eight layers in all 15 cases.

Four Householder reflections, stored in compact WY form $I-VTV^\top$, cycle the key through three extra directions orthogonal to the anchors and the tangent in the original key plane. The layer-local $O(5)$ construction leaves the anchors in place. The eight projected lengths are $1,1,1,\sqrt{3}/2,0.5,1,1,1$.

Their sum times 0.15 gives capacity 1.104904. All 15 cases reached 100% recall at depth eight with anchor drift below $1.19\times10^{-15}$. This construction changes the angle between the key and anchors. It assumes the key can be rotated independently in each layer.
