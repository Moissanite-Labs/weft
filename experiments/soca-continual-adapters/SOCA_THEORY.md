# Schur-Orthogonal Continual Adapters (SOCA) + Viterbi Layer Capacity Allocation

Theory companion to `README.md` (empirical results) and `verify_soca_exact_q.py` (exact-rational certificate, 47/47 checks PASS; three invocation modes bit-identical stdout SHA-256 `74fcc8ec56202923e1c73254e0a264837d57162a59834f773e3b683256793678`).

---

## Part I: Plain-English first principles

### Why neural networks forget when they learn a second skill

Suppose a neural network has already mastered Task A (say, Lean 4 proofs) and now trains on Task B (say, GSM8K arithmetic) without seeing Task A again. Inside every linear layer $y = W x$, the model has learned to map Task A's hidden activation patterns $x^{(A)}$ to the right next-layer features. When standard sequential LoRA adds a weight update $\Delta W$ for Task B, the layer output on Task A shifts by $\Delta W x^{(A)}$. Even a small shift at one layer scrambles downstream layers, destroying Task A.

### Why standard diagonal EWC fails on real activations

Elastic Weight Consolidation (EWC) tries to stop forgetting by putting a rubber band on individual weights that mattered for Task A, using only the **diagonal** of the curvature matrix. That fails whenever features are **correlated** (which is always true in Transformers). Imagine Task A always activates neurons 1 and 2 together in lockstep: $x^{(A)} \propto (1, 1)$. The diagonal sees equal activity on neuron 1 and neuron 2, so it treats every direction as equally dangerous. It cannot tell the difference between moving along $(1, 1)$ (which destroys Task A) and moving along $(1, -1)$ (which leaves Task A **completely untouched**, because $(1, -1) \cdot (1, 1) = 0$). As a result, diagonal EWC simultaneously leaks forgetting along $(1, 1)$ AND slows down safe learning along $(1, -1)$.

### What SOCA does instead: three geometric moves

1. **Remember the shape of past activations, not the data (zero-replay sketch):** After finishing each task, each layer saves a compact low-rank summary (top-$k$ directions and strengths, plus the average strength of the discarded tail) of the input activations that task used. Zero old training examples are kept.
2. **Project new adapters into the Schur-orthogonal free subspace, inside the forward pass:** When learning Task B with a LoRA adapter $\Delta W = B A$, SOCA multiplies the right factor $A$ by an exact **Schur-Tikhonov projector** $P_{\perp}(\alpha)$ *inside the forward pass itself*: $A_{\text{eff}} = A P_{\perp}(\alpha)$. Directions heavily used by prior tasks are compressed to near-zero; unused directions remain open at full strength. Putting $P_{\perp}$ inside the forward pass (rather than only projecting gradients) closes a subtle trap: AdamW's per-coordinate momentum rescaling breaks gradient-only projection and leaks back into old tasks, whereas forward reparameterization keeps leakage identically zero. After training Task B, $B A_{\text{eff}}$ is **merged directly into the base weight $W$**, meaning **zero task ID, zero router overhead, and 1.0x inference speed** at deployment.
3. **Predict where free room lives BEFORE training and allocate rank with Viterbi DP:** Even if Layer 2 is 100% orthogonal to unperturbed Task-A activations, any tiny leftover leak from Layer 1 passes through a nonlinearity (ReLU/SiLU) and gets pushed right into Layer 2's active Task-B adapter. Early-layer errors amplify exponentially with remaining depth, and modifying two adjacent leaky layers creates a bilinear cross-layer collision. Using the exact **Schur complement** of the joint old/new activation Gram matrix, SOCA measures each layer's **free capacity** $\kappa_\ell \in [0, 1]$ *before training a single step of Task B*, and runs a budget-constrained **Viterbi dynamic program** (adapted from `NeuralSplice`'s shortest-path layer planner) to move adapter rank out of colliding early layers and into free upper layers, at the **exact same total parameter count and FLOPs** as uniform LoRA.

---

## Part II: Exact mathematical operators of SOCA

### Operator 1: Zero-replay curvature-metric subspace sketch (Tikhonov activation Gram)

For each linear map $y = W_\ell x$ ($W_\ell \in \mathbb{R}^{d_{\text{out}} \times d_{\text{in}}}$) and completed task $\tau$, define the empirical second-moment activation Gram matrix on $N_\tau$ calibration tokens $X_\ell^{(\tau)} \in \mathbb{R}^{N_\tau \times d_{\text{in}}}$:
$$C_\ell^{(\tau)} := \frac{1}{N_\tau} (X_\ell^{(\tau)})^\top X_\ell^{(\tau)} \succeq 0.$$
Across tasks $1, \dots, t-1$, the accumulated Tikhonov curvature metric is:
$$G_\ell^{(<t)} := C_\ell^{(<t)} + \lambda_\ell I_{d_{\text{in}}}, \qquad C_\ell^{(<t)} = \sum_{\tau=1}^{t-1} C_\ell^{(\tau)}, \qquad \lambda_\ell = a \bar{h}_\ell^{(<t)}, \quad \bar{h}_\ell^{(<t)} := \frac{1}{d_{\text{in}}} \operatorname{tr}\!\left(C_\ell^{(<t)}\right).$$

**Zero-replay rank-$k$ eigen-sketch with exact trace conservation:**
Instead of retaining raw activations $X_\ell^{(\tau)}$, each unique input tap stores only $(U_\ell, \Lambda_\ell, \rho_\ell, \bar{h}_\ell)$ where $U_\ell \in \mathbb{R}^{d_{\text{in}} \times k}$ ($U_\ell^\top U_\ell = I_k$), $\Lambda_\ell = \operatorname{diag}(\sigma_1, \dots, \sigma_k)$ holds the top-$k$ eigenvalues, and
$$\rho_\ell := \frac{1}{d_{\text{in}} - k} \sum_{j=k+1}^{d_{\text{in}}} \sigma_j \ge 0$$
tracks the exact mean tail eigenvalue. The reconstructed sketched covariance
$$\widehat{C}_\ell^{(<t)} := U_\ell (\Lambda_\ell - \rho_\ell I_k) U_\ell^\top + \rho_\ell I_{d_{\text{in}}}$$
satisfies two exact invariants:
1. **Exact trace preservation:** $\operatorname{tr}(\widehat{C}_\ell^{(<t)}) = \operatorname{tr}(C_\ell^{(<t)})$ identically.
2. **Exactness in low-rank regime:** Whenever $\operatorname{rank}(C_\ell^{(<t)}) \le k$, $\rho_\ell = 0$ and $\widehat{C}_\ell^{(<t)} = C_\ell^{(<t)}$ identically.

**Structural parameter-tap sharing in Transformers:** In Qwen2/Llama architectures, `q_proj`, `k_proj`, and `v_proj` share the exact same input vector (post-`input_layernorm`), and `gate_proj` and `up_proj` share the exact same input vector (post-`post_attention_layernorm`). Targeting `{q_proj, v_proj, o_proj, gate_proj, up_proj}` on `Qwen2.5-0.5B` requires only **3 unique $896$-dim taps per layer** ($< 35\text{ MB}$ total across all 24 layers at $k=192$).

---

### Operator 2: Exact Schur-complement forgetting predictor and non-interference capacity certificate

#### Theorem 2.1 (Exact representation drift and generalized interference identity)

For any linear layer update $\Delta W_\ell \in \mathbb{R}^{d_{\text{out}} \times d_{\text{in}}}$, the exact mean-squared representation drift on Task $A$ is:
$$\mathcal{D}_\ell^{(A)}(\Delta W_\ell) := \frac{1}{N_A} \left\|\Delta W_\ell (X_\ell^{(A)})^\top\right\|_F^2 = \operatorname{tr}\!\left(\Delta W_\ell C_\ell^{(A)} \Delta W_\ell^\top\right).$$
For a quadratic Task-$A$ loss $\mathcal{L}_A(W) = \frac{1}{2N_A} \|(W - W_A^*) X_A^\top\|_F^2$, any step $\Delta W$ from any point $W$ (optimal or non-optimal) satisfies the exact curvature-metric identity:
$$\Delta \mathcal{L}_A(\Delta W) = \langle \nabla_W \mathcal{L}_A(W), \Delta W \rangle_F + \frac{1}{2} \operatorname{tr}\!\left(\Delta W C_A \Delta W^\top\right).$$
Moreover, for **ANY** smooth downstream loss $\mathcal{L}_A(f(W X_A^\top))$, by the chain rule $\nabla_W \mathcal{L}_A = \frac{1}{N_A} E_A X_A$ has row-space strictly inside $\operatorname{row}(X_A) = \operatorname{im}(C_A)$. Consequently, if $\Delta W C_A = 0$, then **BOTH** first-order interference $\langle \nabla_W \mathcal{L}_A, \Delta W \rangle_F = 0$ **AND** all higher-order drifts vanish identically ($\Delta \mathcal{L}_A = 0$ exactly), and $\cos_{C_A}(\Delta W_A, \Delta W) = 0$ identically. (Verified in exact $\mathbb{Q}$: `S1_second_order_interference_identity`, `S1_soca_zero_loss_change_even_nonoptimal`, `S1_exact_orthogonal_cosine_zero`.)

#### Theorem 2.2 (Woodbury-Schur duality and dual task-subspace Schur complement)

Let $\Phi_A \in \mathbb{R}^{k_A \times d}$ factor the prior covariance $C_A = \Phi_A^\top \Phi_A$ (e.g. $\Phi_A = \Lambda_A^{1/2} U_A^\top$), and let $\Phi_B \in \mathbb{R}^{k_B \times d}$ factor Task $B$'s calibration covariance $C_B = \Phi_B^\top \Phi_B$. Consider the augmented block-coupled curvature matrix:
$$\mathcal{K}(\alpha) = \begin{pmatrix} \alpha I_{k_A} + \Phi_A \Phi_A^\top & \Phi_A \\ \Phi_A^\top & I_d \end{pmatrix}, \qquad \alpha > 0.$$
Its exact Schur complement with respect to the top-left prior block is the **Schur-Tikhonov free projector**:
$$S_{\text{free}}(\alpha) := I_d - \Phi_A^\top (\Phi_A \Phi_A^\top + \alpha I_{k_A})^{-1} \Phi_A = \alpha (C_A + \alpha I_d)^{-1}.$$
Now form the joint old/new task Gram matrix:
$$H = \begin{pmatrix} G_{AA} & G_{AB} \\ G_{BA} & G_{BB} \end{pmatrix} := \begin{pmatrix} \Phi_A \Phi_A^\top & \Phi_A \Phi_B^\top \\ \Phi_B \Phi_A^\top & \Phi_B \Phi_B^\top \end{pmatrix}.$$
Then projecting Task $B$'s features through $S_{\text{free}}(\alpha)$ equals the **exact conditional Schur complement $S_{B|A}(\alpha)$ of $H$**:
$$\Phi_B \, S_{\text{free}}(\alpha) \, \Phi_B^\top = G_{BB} - G_{BA} (G_{AA} + \alpha I_{k_A})^{-1} G_{AB} =: S_{B|A}(\alpha) \succeq 0.$$

**Exact structural corollaries (all certified in `verify_soca_exact_q.py` Part S2):**
1. **Exact effective free-rank partition:**
   $$\operatorname{effrank}_{\text{free}}(\alpha) + d_{\text{eff}}(C_A; \alpha) := \operatorname{tr}\!\left(S_{\text{free}}(\alpha)\right) + \operatorname{tr}\!\left(C_A (C_A + \alpha I_d)^{-1}\right) = d.$$
2. **Pre-training Schur free-capacity score $\kappa_\ell^{(t)}$:**
   $$\kappa_\ell^{(t)}(\alpha) := \frac{\operatorname{tr}\!\left(S_{B|A,\ell}(\alpha)\right)}{\operatorname{tr}(G_{BB,\ell})} = \frac{\operatorname{tr}\!\left(S_{\text{free},\ell}(\alpha) C_\ell^{(t)}\right)}{\operatorname{tr}(C_\ell^{(t)})} = 1 - \frac{\sum_{i=1}^k \frac{\sigma_i}{\sigma_i + \alpha} \, u_i^\top C_\ell^{(t)} u_i}{\operatorname{tr}(C_\ell^{(t)})} \in [0, 1].$$
   $\kappa_\ell^{(t)}$ measures **BEFORE training Task $t$** the exact fraction of Task $t$'s activation energy at layer $\ell$ lying in the non-interfering orthogonal complement of prior tasks.
3. **Exact `NeuralSplice` `3/2` isomorphism witness over $\mathbb{Q}$:**
   Taking $\phi_A = (1, 1, 0)$ and $\phi_B = (1, 0, 1)$ in $\mathbb{Q}^3$ gives $H = \begin{pmatrix} 2 & 1 \\ 1 & 2 \end{pmatrix}$, $\det H = 3$, $\operatorname{charpoly}(H) = t^2 - 4t + 3$, exact Schur complement $S_{B|A}(0) = 2 - \frac{1}{2} = \frac{3}{2} = \|\phi_B P_{\perp,A}\|_2^2$, and $\kappa = \frac{3}{4}$ (`S2_neuralsplice_3_2_schur_witness`).
4. **Block determinant contraction:** For general full-rank coupled blocks, $\det(H) = \det(G_{AA})\det(S_{B|A}(0))$ and $0 \prec S_{B|A}(0) \prec G_{BB}$ strictly whenever $G_{AB} \neq 0$ (`S2_block_coupled_schur_det_identity`: $\det H_4 = 9 = 4 \cdot \frac{9}{4}$, $\operatorname{tr}(S) = \frac{7}{2} < \operatorname{tr}(G_{BB}) = 9$).

#### Theorem 2.3 (Exact AM-GM uniform drift ceiling for soft Schur-Tikhonov projection)

For **ANY** raw update matrix $M \in \mathbb{R}^{d_{\text{out}} \times d_{\text{in}}}$, **ANY** PSD activation covariance $C_A = \sum_{i=1}^d \sigma_i u_i u_i^\top \succeq 0$, and **ANY** ridge $\alpha > 0$, applying $S_{\text{free}}(\alpha) = \alpha(C_A + \alpha I)^{-1}$ guarantees:
$$\mathcal{D}_A\!\left(M S_{\text{free}}(\alpha)\right) = \sum_{i=1}^d \frac{\sigma_i \alpha^2}{(\sigma_i + \alpha)^2} \|M u_i\|_2^2 \le \frac{\alpha}{4} \|M\|_F^2,$$
with **exact equality** iff $M$ is supported on the critical eigenspace $\sigma_i = \alpha$ (since $(\sigma_i + \alpha)^2 - 4\sigma_i\alpha = (\sigma_i - \alpha)^2 \ge 0$).
For a **rank-$k$ sketch** with unsketched tail eigenvalues $\sigma_{k+1} \ge \dots \ge \sigma_d \ge 0$:
$$\mathcal{D}_A\!\left(M S_{\text{free},k}(\alpha)\right) \le \max\!\left(\frac{\alpha}{4},\; \sigma_{k+1}\right) \|M\|_F^2.$$
(Verified in `S2_amgm_soft_schur_drift_bound`: $5033/324 \le 79/4$; tightness witness `S2_amgm_bound_exact_tightness`: $9 = 9$ at $\sigma = \alpha = 1$.)

---

### Operator 3: Forward-reparameterized SOCA adapter (zero AdamW leakage, zero task ID)

For Task $t$ at layer $\ell$ with Viterbi-allocated rank $r_\ell \in \mathcal{R}$ (with $r_\ell = 0$ skipping layer $\ell$ entirely), SOCA parameterizes the adapter as:
$$\Delta W_\ell^{(t)} = \frac{\gamma}{\sqrt{r_\ell}} \, B_\ell^{(t)} \Big(\widetilde{A}_\ell^{(t)} P_{\perp,\ell}^{(<t)}(\alpha_\ell)\Big), \qquad A_{\text{eff},\ell} = \widetilde{A}_\ell - (\widetilde{A}_\ell U_\ell) \operatorname{diag}\!\left(\frac{\sigma_i}{\sigma_i + \alpha_\ell}\right) U_\ell^\top,$$
where $\alpha_\ell = a \bar{h}_\ell^{(<t)}$ is scale-invariant across layers and $\frac{\gamma}{\sqrt{r_\ell}}$ (rsLoRA scaling) keeps gradient magnitude invariant across heterogeneous Viterbi ranks $r_\ell \in \{4, 8, 12, 16\}$.

**Why forward reparameterization beats gradient projection (exact counterwitness):**
Suppose a gradient projector zeroes the forbidden component: $g_{\text{proj}} = G_B P_{\perp}$, so $\mathcal{D}_A(g_{\text{proj}}) = 0$. Under AdamW, the parameter update scales each coordinate by an adaptive diagonal preconditioner $D_{\text{Adam}}^{-1} = \operatorname{diag}(1/(\sqrt{v_j}+\epsilon))$. Because non-uniform diagonal matrices do **not** commute with non-diagonal orthogonal projections ($D_{\text{Adam}}^{-1} P_{\perp} \neq P_{\perp} D_{\text{Adam}}^{-1}$), the AdamW step **leaks back into $\operatorname{im}(C_A)$**.
In `verify_soca_exact_q.py` (`S1_adamw_grad_projection_leaks`), with $D_{\text{Adam}}^{-1} = \operatorname{diag}(1, 1/2, 1, 1/4)$, gradient projection leaks exact drift $\frac{13}{8} > 0$, whereas forward-reparameterized SOCA keeps drift **identically $0$** (`S1_forward_reparam_soca_zero_leak`) at EVERY step and after exact weight merge $W_\ell \leftarrow W_\ell + \Delta W_\ell^{(t)}$.
Moreover, computing $A_{\text{eff}}$ costs only $O(r_\ell d_{\text{in}} k)$ FLOPs **once per forward pass** (independent of batch size and sequence length, $< 0.1\%$ overhead).

---

### Operator 4: Exact multi-layer nonlinear cascade obstruction and Viterbi layer capacity allocation

#### Theorem 2.4 (Multi-layer nonlinear cascade decomposition and depth-exponential bound)

Consider a depth-$L$ network $h_\ell = \phi_\ell(h_{\ell-1}; W_\ell)$ (for residual blocks $h_\ell = h_{\ell-1} + \sigma_\ell(W_\ell h_{\ell-1})$, or feedforward $h_\ell = \sigma_\ell(W_\ell h_{\ell-1})$) with $L_{\sigma,\ell}$-Lipschitz activation $\sigma_\ell$. Let $\delta_\ell := \tilde{h}_\ell^{(A)} - h_\ell^{(A)}$ be the Task-$A$ representation perturbation induced by adapter updates $(\Delta W_1, \dots, \Delta W_L)$, with $\delta_0 = 0$.
The pre-activation perturbation at layer $\ell$ decomposes into **three exact terms**:
$$\Delta z_\ell = (W_\ell + \Delta W_\ell)(h_{\ell-1}^{(A)} + \delta_{\ell-1}) - W_\ell h_{\ell-1}^{(A)} = \underbrace{\Delta W_\ell h_{\ell-1}^{(A)}}_{\text{(I) Direct Task-A drift}} + \underbrace{W_\ell \delta_{\ell-1}}_{\text{(II) Linear cascade}} + \underbrace{\Delta W_\ell \delta_{\ell-1}}_{\text{(III) Bilinear cross-layer cascade}}.$$

**Fundamental multi-layer obstruction:** Even if layer $\ell$ satisfies **EXACT zero direct drift** ($\Delta W_\ell h_{\ell-1}^{(A)} = 0$, Term I $= 0$), ANY nonzero upstream residual $\delta_{\ell-1} \neq 0$ (from finite $\alpha$, tail eigenvalues $\sigma_{k+1} > 0$, or early-layer noise) passes through $\sigma_{\ell-1}$ and generically lands **outside** $\operatorname{span}(h_{\ell-1}^{(A)})$, directly inside $\ker(C_\ell^{(A)})$, where $\Delta W_\ell$ lives. Hence **Term III ($\Delta W_\ell \delta_{\ell-1}$) fires purely inside the nullspace.**
(Exact $\mathbb{Q}$ ReLU counterwitness in `S3_three_term_cascade_decomposition`: $\Delta W_2 h_1^{(A)} = [0, 0]$, yet $\delta_1 = [0, 1] \in \ker(C_2^{(A)})$ triggers Term II $= [1, 1]$ and Term III $= [2, 1] \neq 0$.)

Unrolling $\|\delta_\ell\| \le g_\ell \|\delta_{\ell-1}\| + L_{\sigma,\ell} \varepsilon_\ell$ with $\varepsilon_\ell := \|\Delta W_\ell h_{\ell-1}^{(A)}\|$ and amplification factor $g_\ell := c_{\text{res}} + L_{\sigma,\ell}(\|W_\ell\|_{\mathrm{op}} + \|\Delta W_\ell\|_{\mathrm{op}})$ ($c_{\text{res}} = 1$ residual, $0$ plain MLP) yields the **exact multi-layer cascade perturbation bound**:
$$\|\delta_L\| \le \sum_{\ell=1}^{L} \underbrace{\left(\prod_{j=\ell+1}^{L} g_j\right) L_{\sigma,\ell}}_{\text{Depth multiplier } M_\ell} \varepsilon_\ell.$$
(Verified with exact tightness in $\ell_1$ operator norm over $\mathbb{Q}$: `S3_exact_l1_cascade_bound`, $\|\delta_2\|_1 = 5 = \|W_2+\Delta W_2\|_1 \|\delta_1\|_1 \le 10$.)

#### Exact budget-constrained Viterbi dynamic program

Given $L$ layers, discrete rank alphabet $\mathcal{R} = \{0, r_1, \dots, r_m\}$, and exact total rank budget $R_{\text{tot}} = L \bar{r}$ (guaranteeing **bit-exact integer parameter and FLOP parity** with uniform rank-$\bar{r}$ baselines), note a critical physical separation from Theorem 2.3:
- Under SOCA projection $P_{\perp,\ell}(\alpha_\ell)$, the blocked $(1 - \kappa_\ell^{(t)})$ energy is **already suppressed** by $P_{\perp,\ell}$; what actually leaks into downstream layers is the **Theorem 2.3 residual leakage floor** $\mu_\ell^{\text{leak}} := \max(\alpha_\ell / 4, \rho_\ell) / \bar{h}_\ell$.
- Conversely, $\kappa_\ell^{(t)}$ governs **usable plasticity yield** per unit rank (putting rank into a saturated layer where $\kappa_\ell \approx 0$ wastes parameters).
Using scale-normalized relative Schur free capacity $\tilde{\kappa}_\ell = \kappa_\ell^{(t)} / \bar{\kappa}^{(t)}$ and relative leakage $\tilde{\mu}_\ell = \mu_\ell^{\text{leak}} / \bar{\mu}^{\text{leak}}$ (or exact unnormalized rational tables in the exact-$\mathbb{Q}$ witness), define:
- Stage local cost (depth-amplified cascade leakage risk minus concave Schur-weighted plasticity utility):
  $$\ell_{\text{stage}}(\ell, r) = w_{\text{risk}} M_\ell \tilde{\mu}_\ell \frac{r}{\bar{r}} - \tilde{\kappa}_\ell \psi(r),$$
- Adjacent cross-layer bilinear transition cost (directly penalizing Term III $\Delta W_\ell \delta_{\ell-1}$ from upstream leakage):
  $$T_\ell(r_{\ell-1}, r_\ell) = w_{\text{cpl}} M_\ell \tilde{\mu}_{\ell-1} \phi(r_{\ell-1}, r_\ell).$$
The Viterbi recurrence over state $(\ell, b, r)$ (cumulative budget $b \le R_{\text{tot}}$, current rank $r \in \mathcal{R}$):
$$V_\ell(b, r) = \ell_{\text{stage}}(\ell, r) + \min_{r' \in \mathcal{R}} \Big[ V_{\ell-1}(b - r, r') + T_\ell(r', r) \Big]$$
finds the **provably globally optimal** schedule $r^* \in \mathcal{R}^L$ in $O(L R_{\text{tot}} |\mathcal{R}|^2)$ time ($< 1\text{ ms}$ on CPU).
(Certified against exhaustive brute-force enumeration of ALL $4^6 = 4,096$ schedules in `S3_viterbi_exact_global_optimality`: Viterbi finds `(0, 0, 2, 0, 2, 2)` at exact cost `-199`, staggering Layer 3 to `0` to sever the bilinear cascade bridge, strictly beating uniform `(1,1,1,1,1,1)` at `-64` AND strictly beating coupling-blind DP `(0, 0, 1, 1, 2, 2)` at `-197`.)

---

### Operator 5: Task-ID-free merged SOCA vs subspace-key routing

1. **Linear superposition dimension ceiling:** Pure merged linear nullspace projection exhausts exact zero-drift directions once cumulative prior task rank reaches ambient width $d_{\text{in}}$ ($\sum_{\tau < t} \operatorname{rank}(C^{(\tau)}) \ge d_{\text{in}} \implies \operatorname{tr}(S_{\text{free}}(0)) = 0$; verified in `S4_linear_nullspace_dimension_ceiling` for $d=2, T=3$).
2. **Subspace-key router:** Retaining each task's lightweight input key basis $U_{\text{key}}^{(t)}$ (still **zero oracle task ID**) and routing via normalized cosine-squared subspace energy $s_t(x) = \|U_{\text{key}}^{(t)\top} x\|_2^2 / \|x\|_2^2$ breaks the linear dimension ceiling (`S4_subspace_key_router_breaks_ceiling`), at the cost of $O(T)$ adapter storage and routing compute.
3. **Multiplicative error suppression:** Pairing SOCA orthogonal adapters with soft subspace-key routing multiplies their protections: a soft router leak weight $w_B(x_A)$ times a soft SOCA contraction $\frac{\alpha}{\sigma_A + \alpha}$ yields error $w_B \cdot \frac{\alpha}{\sigma_A + \alpha} \ll \min(w_B, \frac{\alpha}{\sigma_A + \alpha})$ (`S4_multiplicative_error_suppression`: $\frac{1}{5} \cdot \frac{1}{9} = \frac{1}{45}$).
4. **Benchmark discipline:** `SOCA-Merged` (`soca_viterbi`) is the **primary** target (strictly harder: zero task ID, zero router, single merged weight tensor, 1.0x inference speed). A routed variant is tracked explicitly as a separate unmerged upper-bound ablation.

---

## Part III: False-bedrock audit

Each row states a plausible simpler approach, why it fails, and the exact witness that refutes it. All witnesses are checked in exact rational arithmetic in `verify_soca_exact_q.py`.

| Simpler claim | Why it fails | Exact witness | Verdict |
|---|---|---|---|
| Diagonal EWC protects prior tasks | The diagonal erases off-diagonal correlations and cannot distinguish $\operatorname{im}(C_A)$ from $\ker(C_A)$ | `S1_diag_ewc_fails_correlated`: drift $5/8 > 0$ and $2\times$ weaker safe plasticity vs SOCA ($0$ drift, $2\times$ progress); `S5_fault3` | REFUTED (exact) |
| Hard full-rank nullspace works unconditionally | Real spectra have heavy tails; $k \to d$ kills plasticity, $k \ll d$ leaves tail $\sigma_{k+1}$ | `S4_linear_nullspace_dimension_ceiling` ($d=2, T=3$); cured by the AM-GM soft bound $\max(\alpha/4, \sigma_{k+1})$ | REFUTED, then CURED |
| Gradient projection suffices under AdamW | The coordinate-wise $D_{\text{Adam}}^{-1}$ does not commute with $P_\perp$, re-injecting $\operatorname{im}(C_A)$ drift | `S1_adamw_grad_projection_leaks`: drift $13/8 > 0$ vs forward reparameterization $0$ | REFUTED, then CURED |
| Per-layer zero drift stops multi-layer forgetting | Any layer-1 residual $\delta_1$ crosses a nonlinearity into $\ker(C_2^{(A)})$, firing Term III $\Delta W_2 \delta_1$ | `S3_three_term_cascade_decomposition`: $\Delta W_2 h_1 = 0$, Term III $= [2,1] \neq 0$, $\|\delta_2\|_1 = 5$ | REFUTED, then BOUNDED |
| Uniform rank LoRA is optimal at fixed params | Early layers have exponential depth multiplier $M_\ell$ and lower free capacity $\kappa_\ell$; adjacent updates couple via Term III | `S3_viterbi_beats_uniform_budget` (`-199` vs `-64`) and `S3_viterbi_beats_coupling_blind` (`-199` vs `-197`); `S5_fault5` | REFUTED, then OPTIMAL DP |

---

## Part IV: Proof meter and honesty ledger

- **Classical (reproduced here):** Woodbury push-through identity, Schur determinant factorization, AM-GM inequality, the `NeuralSplice` 2-stage Viterbi recurrence ($3$ vs $5$) and the $H = \begin{pmatrix} 2 & 1 \\ 1 & 2 \end{pmatrix}$ Schur witness ($3/2$).
- **New exact theory (47/47 exact-$\mathbb{Q}$ checks, zero floats, zero shared code):**
  - Unified Woodbury-Schur duality connecting feature-space projectors $S_{\text{free}}(\alpha)$ with dual task-subspace Schur complements $S_{B|A}(\alpha)$ and the pre-training free-capacity ratio $\kappa_\ell^{(t)}$.
  - Exact AM-GM uniform drift ceiling $\mathcal{D}_A(M S_{\text{free}}(\alpha)) \le \frac{\alpha}{4}\|M\|_F^2$ with exact tightness witness.
  - Exact AdamW diagonal-preconditioner leakage counterwitness vs zero-leakage forward reparameterization.
  - Exact 3-term multi-layer nonlinear cascade decomposition, tight $\ell_1$ bound, and global optimality of the budget-constrained Viterbi DP over all $4^6 = 4,096$ schedules (including cascade-breaking staggering).
  - Exact multiplicative error suppression of SOCA plus subspace-key routing, plus 5/5 planted-fault negative controls caught cleanly.
  - Verification receipt: `-I -B`, `-I -O -B`, `-I -B -W error` all exit 0, 0 bytes stderr, bit-identical stdout SHA-256 `74fcc8ec56202923e1c73254e0a264837d57162a59834f773e3b683256793678`.
- **Empirical status:** the GPU benchmark results for both tracks, including all gate outcomes and the overall FAIL verdicts, are reported in `README.md` and `RESULTS.json`. No empirical claim in this document goes beyond those recorded runs.
