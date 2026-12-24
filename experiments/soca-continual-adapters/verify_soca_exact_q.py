#!/usr/bin/env python3
"""Exact rational checks for SOCA (Schur-Orthogonal Continual Adapters).

Zero-shared-code pure-rational verification of:
  S0: AST self-audit (zero bare asserts, zero float/complex constants, zero em/en dashes,
      zero random/numpy/torch imports).
  S1: Exact linear-layer representation drift, exact second-order interference identity,
      correlated-activation refutation of diagonal EWC, exact zero-drift SOCA hard
      projection, exact C_A-metric orthogonality (cos = 0), and AdamW diagonal
      preconditioner leakage counterwitness vs forward-reparameterized SOCA.
  S2: Exact Woodbury-Schur projector duality, dual task-subspace Schur complement identity,
      NeuralSplice 3/2 witness (H = [[2,1],[1,2]], det 3, Schur 3/2, char poly t^2-4t+3),
      4x4 block-coupled Schur determinant identity, AM-GM uniform soft Schur-Tikhonov drift
      bound (<= alpha/4 ||M||_F^2, tight at sigma = alpha), trace free-rank identity, and
      pre-training Schur capacity layer ranking.
  S3: Multi-layer nonlinear (ReLU) cascade obstruction counterwitness (Delta W_2 h_1 = 0 yet
      bilinear Term III Delta W_2 delta_1 != 0), exact 3-term pre-activation decomposition,
      exact l1-norm cascade perturbation bound, NeuralSplice 2-stage Viterbi isomorphism,
      and 6-layer budget-constrained SOCA Viterbi DP global optimality against exhaustive
      brute-force enumeration over all 4^6 = 4,096 rank schedules.
  S4: MemoryMosaics subspace-key routing vs linear nullspace dimension ceiling (T > d) and
      exact multiplicative error suppression when pairing SOCA with soft key routing.
  S5: Five planted-fault negative controls (sign-flipped projector, rank-deficient
      projector, diagonal-only EWC substitution, wrong-sign Schur complement, and
      coupling-blind Viterbi planner).

Stdlib only. Deterministic stdout. Safe under -I -B, -I -O -B, and -I -B -W error.
"""
from __future__ import annotations

import ast
import itertools
from fractions import Fraction
from pathlib import Path


CHECKS = 0


class VerificationError(Exception):
    pass


def F(n: int, d: int = 1) -> Fraction:
    return Fraction(n, d)


def check(cond: bool, label: str, detail: str = "") -> None:
    global CHECKS
    if not cond:
        raise VerificationError("FAIL " + label + (" | " + detail if detail else ""))
    CHECKS += 1
    print("PASS " + label + (" | " + detail if detail else ""))


# ---------------------------------------------------------------- Exact Q Linear Algebra
def mat_zeros(rows: int, cols: int) -> list[list[Fraction]]:
    return [[F(0) for _ in range(cols)] for _ in range(rows)]


def mat_eye(n: int) -> list[list[Fraction]]:
    return [[F(1) if i == j else F(0) for j in range(n)] for i in range(n)]


def mat_t(A: list[list[Fraction]]) -> list[list[Fraction]]:
    if not A:
        return []
    return [[A[r][c] for r in range(len(A))] for c in range(len(A[0]))]


def mat_add(A: list[list[Fraction]], B: list[list[Fraction]]) -> list[list[Fraction]]:
    return [[A[r][c] + B[r][c] for c in range(len(A[0]))] for r in range(len(A))]


def mat_sub(A: list[list[Fraction]], B: list[list[Fraction]]) -> list[list[Fraction]]:
    return [[A[r][c] - B[r][c] for c in range(len(A[0]))] for r in range(len(A))]


def mat_scale(s: Fraction, A: list[list[Fraction]]) -> list[list[Fraction]]:
    return [[s * A[r][c] for c in range(len(A[0]))] for r in range(len(A))]


def mat_mul(A: list[list[Fraction]], B: list[list[Fraction]]) -> list[list[Fraction]]:
    m, k = len(A), len(A[0])
    n = len(B[0])
    out = mat_zeros(m, n)
    for i in range(m):
        for p in range(k):
            aip = A[i][p]
            if aip != 0:
                for j in range(n):
                    out[i][j] += aip * B[p][j]
    return out


def mat_vec(A: list[list[Fraction]], v: list[Fraction]) -> list[Fraction]:
    return [sum(A[i][j] * v[j] for j in range(len(v))) for i in range(len(A))]


def mat_trace(A: list[list[Fraction]]) -> Fraction:
    return sum((A[i][i] for i in range(len(A))), F(0))


def mat_frob_sq(A: list[list[Fraction]]) -> Fraction:
    return sum((A[r][c] * A[r][c] for r in range(len(A)) for c in range(len(A[0]))), F(0))


def mat_inner(A: list[list[Fraction]], B: list[list[Fraction]]) -> Fraction:
    return sum((A[r][c] * B[r][c] for r in range(len(A)) for c in range(len(A[0]))), F(0))


def mat_diag(A: list[list[Fraction]]) -> list[list[Fraction]]:
    n = len(A)
    return [[A[i][i] if i == j else F(0) for j in range(n)] for i in range(n)]


def mat_diag_from_vec(d: list[Fraction]) -> list[list[Fraction]]:
    n = len(d)
    return [[d[i] if i == j else F(0) for j in range(n)] for i in range(n)]


def mat_inv_and_det(A: list[list[Fraction]]) -> tuple[list[list[Fraction]], Fraction]:
    """Exact Gauss-Jordan elimination over Q returning (A^{-1}, det(A))."""
    n = len(A)
    aug = [list(A[i]) + [F(1) if i == j else F(0) for j in range(n)] for i in range(n)]
    det = F(1)
    for col in range(n):
        pivot_row = None
        for r in range(col, n):
            if aug[r][col] != 0:
                pivot_row = r
                break
        if pivot_row is None:
            raise VerificationError("singular matrix in mat_inv_and_det")
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
            det = -det
        piv = aug[col][col]
        det *= piv
        inv_piv = F(1) / piv
        aug[col] = [x * inv_piv for x in aug[col]]
        for r in range(n):
            if r != col and aug[r][col] != 0:
                factor = aug[r][col]
                aug[r] = [aug[r][c] - factor * aug[col][c] for c in range(2 * n)]
    inv = [row[n:] for row in aug]
    return inv, det


def vec_l1(v: list[Fraction]) -> Fraction:
    return sum((abs(x) for x in v), F(0))


def mat_l1_op(A: list[list[Fraction]]) -> Fraction:
    """Exact induced l1 operator norm: max column sum of absolute entries."""
    cols = len(A[0])
    return max(sum((abs(A[r][c]) for r in range(len(A))), F(0)) for c in range(cols))


def vec_relu(v: list[Fraction]) -> list[Fraction]:
    return [x if x > 0 else F(0) for x in v]


def drift_metric(dW: list[list[Fraction]], C: list[list[Fraction]]) -> Fraction:
    return mat_trace(mat_mul(mat_mul(dW, C), mat_t(dW)))


def schur_free_projector(Phi: list[list[Fraction]], alpha: Fraction) -> list[list[Fraction]]:
    """S_free(alpha) = I_d - Phi^T (Phi Phi^T + alpha I_k)^{-1} Phi."""
    k = len(Phi)
    d = len(Phi[0])
    G = mat_mul(Phi, mat_t(Phi))
    G_reg = mat_add(G, mat_scale(alpha, mat_eye(k)))
    G_inv, _ = mat_inv_and_det(G_reg)
    proj_term = mat_mul(mat_mul(mat_t(Phi), G_inv), Phi)
    return mat_sub(mat_eye(d), proj_term)


# ---------------------------------------------------------------- Part S0: AST Self-Audit
def part_s0_self_audit() -> None:
    src = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            raise VerificationError("bare assert found at line " + str(node.lineno))
        if isinstance(node, ast.Constant) and isinstance(node.value, (float, complex)):
            raise VerificationError("float/complex constant at line " + str(node.lineno))
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in ("random", "numpy", "torch", "scipy"):
                    raise VerificationError("forbidden import " + alias.name)
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in ("random", "numpy", "torch", "scipy"):
                raise VerificationError("forbidden import-from " + node.module)
    for bad in ("\u2014", "\u2013"):
        if bad in src:
            raise VerificationError("em/en dash found in source")
    check(True, "S0_ast_self_audit", "0 asserts, 0 floats, 0 em/en dashes, stdlib only")


# ---------------------------------------------------------------- Part S1: Drift & EWC Refutation
def part_s1_drift_and_ewc_refutation() -> dict[str, object]:
    # Correlated Task-A activations (4 samples x 4 features), rank 2, isotropic diagonal C_A.
    X_A = [
        [F(1), F(1), F(1), F(1)],
        [F(1), F(1), F(-1), F(-1)],
        [F(-1), F(-1), F(-1), F(-1)],
        [F(-1), F(-1), F(1), F(1)],
    ]
    N_A = F(len(X_A))
    C_A = mat_scale(F(1) / N_A, mat_mul(mat_t(X_A), X_A))
    Phi_A = [
        [F(1), F(1), F(0), F(0)],
        [F(0), F(0), F(1), F(1)],
    ]
    check(mat_mul(mat_t(Phi_A), Phi_A) == C_A, "S1_exact_gram_factor", "Phi_A^T Phi_A == C_A")
    check(mat_diag(C_A) == mat_eye(4), "S1_isotropic_diagonal_trap", "diag(C_A) == I_4 despite rank-2 correlation")

    # Exact hard SOCA projector P_perp = I - Phi_A^T (Phi_A Phi_A^T)^{-1} Phi_A
    P_perp = schur_free_projector(Phi_A, F(0))
    check(mat_mul(P_perp, P_perp) == P_perp, "S1_projector_idempotent", "P_perp^2 == P_perp")
    check(P_perp == mat_t(P_perp), "S1_projector_symmetric", "P_perp^T == P_perp")
    check(mat_mul(P_perp, C_A) == mat_zeros(4, 4), "S1_projector_annihilates_C_A", "P_perp C_A == 0")

    # Verify exact quadratic interference identity at a non-optimal W != W_A^*
    W_star = [
        [F(2), F(-1), F(1), F(0)],
        [F(0), F(1), F(-2), F(3)],
    ]
    W_cur = [
        [F(1), F(0), F(1), F(1)],
        [F(1), F(1), F(-1), F(2)],
    ]

    def loss_A(W: list[list[Fraction]]) -> Fraction:
        diff = mat_sub(W, W_star)
        out = mat_mul(diff, mat_t(X_A))
        return mat_frob_sq(out) / (F(2) * N_A)

    grad_A = mat_mul(mat_sub(W_cur, W_star), C_A)
    G_B = [
        [F(3), F(1), F(2), F(0)],
        [F(1), F(3), F(0), F(2)],
    ]
    eta = F(1, 4)
    dW_naive = mat_scale(-eta, G_B)
    # Exact second-order interference identity at BOTH non-optimal W_cur and optimal W_star
    lhs_delta = loss_A(mat_add(W_cur, dW_naive)) - loss_A(W_cur)
    rhs_delta = mat_inner(grad_A, dW_naive) + F(1, 2) * drift_metric(dW_naive, C_A)
    check(lhs_delta == rhs_delta, "S1_second_order_interference_identity", f"Delta L_A(W_cur) = {lhs_delta}")
    lhs_opt = loss_A(mat_add(W_star, dW_naive)) - loss_A(W_star)
    rhs_opt = F(1, 2) * drift_metric(dW_naive, C_A)
    check(
        lhs_opt == rhs_opt and lhs_opt == F(5, 4),
        "S1_optimal_start_forgetting_positive",
        f"Delta L_A(W_star, naive) = {lhs_opt} == (1/2) D_A",
    )

    # Direct sample-space drift identity: (1/N) ||dW X_A^T||_F^2 == tr(dW C_A dW^T)
    drift_naive = drift_metric(dW_naive, C_A)
    sample_drift_naive = mat_frob_sq(mat_mul(dW_naive, mat_t(X_A))) / N_A
    check(
        drift_naive == sample_drift_naive and drift_naive == F(5, 2),
        "S1_naive_catastrophic_drift",
        f"D_A(naive) = {drift_naive}",
    )

    # Diagonal EWC proximal step: min <G_B, dW> + 1/(2*eta)||dW||^2 + (lam/2) tr(dW diag(C_A) dW^T)
    lam_ewc = F(4)
    scale_ewc = eta / (F(1) + eta * lam_ewc)
    dW_ewc = mat_scale(-scale_ewc, G_B)
    drift_ewc = drift_metric(dW_ewc, C_A)
    check(drift_ewc == F(5, 8) and drift_ewc > 0, "S1_diag_ewc_fails_correlated", f"D_A(ewc_diag) = {drift_ewc} > 0")

    # SOCA hard-projected step: dW_soca = dW_naive P_perp
    dW_soca = mat_mul(dW_naive, P_perp)
    drift_soca = drift_metric(dW_soca, C_A)
    delta_L_soca = loss_A(mat_add(W_cur, dW_soca)) - loss_A(W_cur)
    check(drift_soca == 0, "S1_soca_exact_zero_drift", f"D_A(soca) = {drift_soca}")
    check(delta_L_soca == 0, "S1_soca_zero_loss_change_even_nonoptimal", f"Delta L_A(soca) = {delta_L_soca}")

    # Compare safe orthogonal Task-B progress: -<G_B P_perp, dW>
    G_B_safe = mat_mul(G_B, P_perp)
    prog_soca = -mat_inner(G_B_safe, dW_soca)
    prog_ewc = -mat_inner(G_B_safe, dW_ewc)
    check(
        prog_soca == F(2) and prog_ewc == F(1) and prog_soca == F(2) * prog_ewc,
        "S1_soca_preserves_safe_plasticity",
        f"safe_progress soca={prog_soca} vs ewc_diag={prog_ewc} (2x gain, 0 drift)",
    )

    # Exact C_A-metric and Euclidean orthogonality between Task-A update (in im(C_A)) and dW_soca
    dW_A = mat_mul(mat_sub(W_star, W_cur), C_A)
    c_metric_inner = mat_trace(mat_mul(mat_mul(dW_A, C_A), mat_t(dW_soca)))
    frob_inner = mat_inner(dW_A, dW_soca)
    check(
        c_metric_inner == 0 and frob_inner == 0,
        "S1_exact_orthogonal_cosine_zero",
        f"<dW_A, dW_soca>_CA = {c_metric_inner}, <dW_A, dW_soca>_F = {frob_inner}",
    )

    # AdamW diagonal-preconditioner leakage counterwitness vs forward-reparameterized SOCA
    D_adam_inv = mat_diag_from_vec([F(1), F(1, 2), F(1), F(1, 4)])
    g_proj = mat_mul(G_B, P_perp)
    check(drift_metric(g_proj, C_A) == 0, "S1_projected_grad_clean", "D_A(G_B P_perp) = 0")
    step_grad_proj_adam = mat_mul(g_proj, D_adam_inv)
    drift_adam_leak = drift_metric(step_grad_proj_adam, C_A)
    check(
        drift_adam_leak == F(13, 8) and drift_adam_leak > 0,
        "S1_adamw_grad_projection_leaks",
        f"D_A((G_B P_perp) D_adam^-1) = {drift_adam_leak} > 0",
    )
    # Forward reparameterization A_eff = A_tilde P_perp annihilates AdamW leakage identically
    step_fwd_reparam_soca = mat_mul(step_grad_proj_adam, P_perp)
    drift_fwd_reparam = drift_metric(step_fwd_reparam_soca, C_A)
    check(
        drift_fwd_reparam == 0,
        "S1_forward_reparam_soca_zero_leak",
        f"D_A((A_tilde) P_perp) = {drift_fwd_reparam}",
    )

    return {"X_A": X_A, "C_A": C_A, "Phi_A": Phi_A, "P_perp": P_perp, "dW_naive": dW_naive}


# ---------------------------------------------------------------- Part S2: Schur Capacity
def part_s2_schur_complement_and_amgm(s1: dict[str, object]) -> None:
    C_A = s1["C_A"]
    Phi_A = s1["Phi_A"]
    assert_not_used = None  # placeholder; zero bare asserts enforced
    del assert_not_used

    # 1. Exact Woodbury-Schur duality across multiple alpha values
    for alpha in (F(1, 4), F(1), F(3, 2)):
        S_woodbury = schur_free_projector(Phi_A, alpha)
        inv_C_reg, _ = mat_inv_and_det(mat_add(C_A, mat_scale(alpha, mat_eye(4))))
        S_direct = mat_scale(alpha, inv_C_reg)
        check(
            S_woodbury == S_direct,
            f"S2_woodbury_schur_duality_alpha_{alpha.numerator}_{alpha.denominator}",
            f"alpha*(C_A+alpha*I)^-1 == I - Phi^T(Phi Phi^T+alpha*I)^-1 Phi",
        )
        # Exact trace free-rank identity: tr(S_free(alpha)) + tr(C_A (C_A+alpha*I)^-1) == d
        d_free = mat_trace(S_direct)
        d_eff = mat_trace(mat_mul(C_A, inv_C_reg))
        check(
            d_free + d_eff == F(4),
            f"S2_trace_free_rank_alpha_{alpha.numerator}_{alpha.denominator}",
            f"effrank_free={d_free} + d_eff={d_eff} == 4",
        )

    # 2. Exact dual task-subspace Schur identity: Phi_B S_free(alpha) Phi_B^T == S_{B|A}(alpha)
    Phi_B = [
        [F(1), F(0), F(1), F(-1)],
        [F(2), F(1), F(0), F(1)],
    ]
    G_AA = mat_mul(Phi_A, mat_t(Phi_A))
    G_AB = mat_mul(Phi_A, mat_t(Phi_B))
    G_BA = mat_t(G_AB)
    G_BB = mat_mul(Phi_B, mat_t(Phi_B))
    for alpha in (F(0), F(1, 2), F(2)):
        S_free = schur_free_projector(Phi_A, alpha)
        lhs = mat_mul(mat_mul(Phi_B, S_free), mat_t(Phi_B))
        G_AA_reg_inv, _ = mat_inv_and_det(mat_add(G_AA, mat_scale(alpha, mat_eye(len(G_AA)))))
        rhs = mat_sub(G_BB, mat_mul(mat_mul(G_BA, G_AA_reg_inv), G_AB))
        check(
            lhs == rhs,
            f"S2_dual_task_schur_alpha_{alpha.numerator}_{alpha.denominator}",
            f"tr(S_B|A) = {mat_trace(rhs)} / tr(G_BB) = {mat_trace(G_BB)}",
        )

    # 3. NeuralSplice exact 3/2 Schur complement witness over pure Q
    phi_A_ns = [[F(1), F(1), F(0)]]
    phi_B_ns = [[F(1), F(0), F(1)]]
    H_ns = [
        [mat_mul(phi_A_ns, mat_t(phi_A_ns))[0][0], mat_mul(phi_A_ns, mat_t(phi_B_ns))[0][0]],
        [mat_mul(phi_B_ns, mat_t(phi_A_ns))[0][0], mat_mul(phi_B_ns, mat_t(phi_B_ns))[0][0]],
    ]
    _, det_H_ns = mat_inv_and_det(H_ns)
    tr_H_ns = mat_trace(H_ns)
    # char poly: t^2 - tr*t + det = t^2 - 4t + 3, roots t=1 and t=3
    p_at_1 = F(1) * F(1) - tr_H_ns * F(1) + det_H_ns
    p_at_3 = F(3) * F(3) - tr_H_ns * F(3) + det_H_ns
    S_ns = H_ns[1][1] - H_ns[1][0] * (F(1) / H_ns[0][0]) * H_ns[0][1]
    P_ns = schur_free_projector(phi_A_ns, F(0))
    proj_B_norm_sq = mat_frob_sq(mat_mul(phi_B_ns, P_ns))
    kappa_ns = S_ns / H_ns[1][1]
    check(
        H_ns == [[F(2), F(1)], [F(1), F(2)]]
        and det_H_ns == F(3)
        and tr_H_ns == F(4)
        and p_at_1 == 0
        and p_at_3 == 0
        and S_ns == F(3, 2)
        and proj_B_norm_sq == F(3, 2)
        and kappa_ns == F(3, 4),
        "S2_neuralsplice_3_2_schur_witness",
        f"H=[[2,1],[1,2]], det={det_H_ns}, Schur={S_ns}, ||phi_B P||^2={proj_B_norm_sq}, kappa={kappa_ns}",
    )

    # 4. 4x4 Block-coupled Schur determinant identity: det(H) == det(G_AA) * det(S_{B|A})
    H_4 = [
        [G_AA[0][0], G_AA[0][1], G_AB[0][0], G_AB[0][1]],
        [G_AA[1][0], G_AA[1][1], G_AB[1][0], G_AB[1][1]],
        [G_BA[0][0], G_BA[0][1], G_BB[0][0], G_BB[0][1]],
        [G_BA[1][0], G_BA[1][1], G_BB[1][0], G_BB[1][1]],
    ]
    _, det_H4 = mat_inv_and_det(H_4)
    G_AA_inv, det_GAA = mat_inv_and_det(G_AA)
    S_BA_0 = mat_sub(G_BB, mat_mul(mat_mul(G_BA, G_AA_inv), G_AB))
    _, det_SBA = mat_inv_and_det(S_BA_0)
    check(
        det_H4 == det_GAA * det_SBA and mat_trace(S_BA_0) < mat_trace(G_BB),
        "S2_block_coupled_schur_det_identity",
        f"det(H4)={det_H4} == det(G_AA)={det_GAA} * det(S)={det_SBA}, tr(S)={mat_trace(S_BA_0)} < tr(G_BB)={mat_trace(G_BB)}",
    )

    # 5. Exact AM-GM Soft Schur-Tikhonov Drift Bound: D(M S(alpha)) <= (alpha/4) ||M||_F^2
    sigmas = [F(0), F(1, 8), F(1, 2), F(1), F(2), F(8)]
    alpha_t = F(1)
    C_spec = mat_diag_from_vec(sigmas)
    S_spec = mat_diag_from_vec([alpha_t / (s + alpha_t) for s in sigmas])
    # Arbitrary non-trivial update M (2 x 6)
    M_gen = [
        [F(1), F(-2), F(3), F(4), F(-1), F(2)],
        [F(2), F(1), F(-1), F(3), F(5), F(-2)],
    ]
    d_gen = drift_metric(mat_mul(M_gen, S_spec), C_spec)
    bound_gen = (alpha_t / F(4)) * mat_frob_sq(M_gen)
    check(
        d_gen <= bound_gen,
        "S2_amgm_soft_schur_drift_bound",
        f"D(M S(alpha))={d_gen} <= (alpha/4)||M||_F^2={bound_gen}",
    )
    # Exact tightness witness supported strictly on sigma = alpha (index 3)
    M_tight = [[F(0), F(0), F(0), F(6), F(0), F(0)]]
    d_tight = drift_metric(mat_mul(M_tight, S_spec), C_spec)
    bound_tight = (alpha_t / F(4)) * mat_frob_sq(M_tight)
    check(
        d_tight == bound_tight and d_tight == F(9),
        "S2_amgm_bound_exact_tightness",
        f"at sigma=alpha=1: D={d_tight} == (alpha/4)||M||_F^2={bound_tight}",
    )

    # 6. Pre-training Schur Free-Capacity Layer Ranking (3 layers: colliding, partial, orthogonal)
    # Prior task spans (1,1,0) in all 3 layers; Task B differs across layers
    layers_B = [
        [[F(2), F(2), F(0)]],  # Layer 0: fully parallel to prior (colliding)
        [[F(1), F(0), F(1)]],  # Layer 1: partially coupled (NeuralSplice 3/2)
        [[F(1), F(-1), F(2)]], # Layer 2: orthogonal to prior (fully free)
    ]
    kappas = []
    for phi_b in layers_B:
        proj_e = mat_frob_sq(mat_mul(phi_b, P_ns))
        tot_e = mat_frob_sq(phi_b)
        kappas.append(proj_e / tot_e)
    check(
        kappas == [F(0), F(3, 4), F(1)],
        "S2_pretraining_schur_layer_ranking",
        f"kappas = {[str(k) for k in kappas]} (0 < 3/4 < 1)",
    )


# ---------------------------------------------------------------- Part S3: Cascade & Viterbi
def part_s3_cascade_and_viterbi() -> dict[str, object]:
    # 1. Multi-layer nonlinear (ReLU) cascade counterwitness (2 layers, d=2)
    x_A = [F(1), F(1)]
    W1 = [[F(1), F(0)], [F(0), F(-1)]]
    W2 = [[F(1), F(1)], [F(0), F(1)]]
    z1_A = mat_vec(W1, x_A)
    h1_A = vec_relu(z1_A)  # [1, 0]
    z2_A = mat_vec(W2, h1_A)
    h2_A = vec_relu(z2_A)  # [1, 0]

    # Layer-2 adapter strictly in ker(h1_A^T): column 0 is zero!
    dW2 = [[F(0), F(2)], [F(0), F(1)]]
    term1_direct = mat_vec(dW2, h1_A)
    check(term1_direct == [F(0), F(0)], "S3_layer2_exact_zero_direct_drift", "Delta W_2 h_1^(A) == [0, 0]")

    # Case A: exact zero layer-1 drift -> exact zero output drift
    dW1_safe = [[F(1), F(-1)], [F(2), F(-2)]]
    h1_safe = vec_relu(mat_vec(mat_add(W1, dW1_safe), x_A))
    h2_safe = vec_relu(mat_vec(mat_add(W2, dW2), h1_safe))
    check(
        h1_safe == h1_A and h2_safe == h2_A,
        "S3_zero_l1_drift_implies_zero_cascade",
        "delta_1 == 0 and Delta W_2 h_1 == 0 => delta_2 == 0",
    )

    # Case B: nonzero layer-1 residual drift crosses ReLU kink into ker(C_2^(A))
    dW1_leak = [[F(0), F(0)], [F(1), F(1)]]
    eps1 = vec_l1(mat_vec(dW1_leak, x_A))  # |[0, 2]|_1 = 2
    eps2 = vec_l1(term1_direct)            # 0
    z1_tilde = mat_vec(mat_add(W1, dW1_leak), x_A)  # [1, 1]
    h1_tilde = vec_relu(z1_tilde)                   # [1, 1]
    delta1 = [h1_tilde[i] - h1_A[i] for i in range(2)]  # [0, 1]

    z2_tilde = mat_vec(mat_add(W2, dW2), h1_tilde)
    h2_tilde = vec_relu(z2_tilde)
    delta_z2 = [z2_tilde[i] - z2_A[i] for i in range(2)]
    delta2 = [h2_tilde[i] - h2_A[i] for i in range(2)]

    term2_linear = mat_vec(W2, delta1)
    term3_bilinear = mat_vec(dW2, delta1)
    decomp_sum = [term1_direct[i] + term2_linear[i] + term3_bilinear[i] for i in range(2)]
    check(
        delta_z2 == decomp_sum and term3_bilinear == [F(2), F(1)],
        "S3_three_term_cascade_decomposition",
        f"Term1={[str(x) for x in term1_direct]}, Term2={[str(x) for x in term2_linear]}, Term3={[str(x) for x in term3_bilinear]} != 0",
    )

    # Exact l1 cascade perturbation bound: ||delta_2||_1 <= (||W2||_1 + ||dW2||_1)*eps1 + eps2
    g2 = mat_l1_op(W2) + mat_l1_op(dW2)
    g2_tight = mat_l1_op(mat_add(W2, dW2))
    l1_d2 = vec_l1(delta2)
    l1_d1 = vec_l1(delta1)
    bound_unrolled = g2 * eps1 + eps2
    bound_tight_step = g2_tight * l1_d1 + eps2
    check(
        l1_d2 == F(5) and l1_d2 <= bound_unrolled and l1_d2 == bound_tight_step,
        "S3_exact_l1_cascade_bound",
        f"||delta_2||_1={l1_d2} == tight_step={bound_tight_step} <= unrolled={bound_unrolled}",
    )

    # 2. NeuralSplice exact 2-stage Viterbi isomorphism witness: costs (1,4),(4,1), unit switch
    stage_ns = [[F(1), F(4)], [F(4), F(1)]]
    D_ns = list(stage_ns[0])
    for i in range(1, 2):
        D_ns = [
            stage_ns[i][e] + min(D_ns[f] + (F(0) if f == e else F(1)) for f in range(2))
            for e in range(2)
        ]
    opt_ns = min(D_ns)
    single_ns = min(stage_ns[0][e] + stage_ns[1][e] for e in range(2))
    check(
        opt_ns == F(3) and single_ns == F(5),
        "S3_neuralsplice_viterbi_isomorphism",
        f"2-stage Viterbi={opt_ns} vs single-engine={single_ns}",
    )

    # 3. 6-layer Budget-Constrained SOCA Viterbi DP vs Brute-Force Enumeration (4^6 = 4,096)
    L = 6
    ranks = (0, 1, 2, 3)
    budget = 6
    kappas = [F(1, 4), F(5, 8), F(3, 4), F(3, 4), F(3, 4), F(1)]
    M_depth = [F(1 << (L - 1 - ell)) for ell in range(L)]  # [32, 16, 8, 4, 2, 1]
    psi = {0: F(0), 1: F(4), 2: F(7), 3: F(9)}             # strictly concave utility
    beta = F(12)
    tau = F(6)

    def stage_cost(ell: int, r: int) -> Fraction:
        return M_depth[ell] * (F(1) - kappas[ell]) * F(r) - beta * kappas[ell] * psi[r]

    def trans_cost(ell: int, r_prev: int, r_cur: int) -> Fraction:
        # Adjacent bilinear cross-layer coupling from Term III (ell >= 1)
        return tau * M_depth[ell] * (F(1) - kappas[ell - 1]) * F(r_prev * r_cur)

    def total_obj(sched: tuple[int, ...], include_trans: bool = True) -> Fraction:
        val = sum((stage_cost(ell, sched[ell]) for ell in range(L)), F(0))
        if include_trans:
            val += sum((trans_cost(ell, sched[ell - 1], sched[ell]) for ell in range(1, L)), F(0))
        return val

    def solve_viterbi(include_trans: bool = True) -> tuple[Fraction, tuple[int, ...]]:
        dp: list[dict[tuple[int, int], Fraction]] = [{} for _ in range(L)]
        parent: list[dict[tuple[int, int], int]] = [{} for _ in range(L)]
        for r in ranks:
            if r <= budget:
                dp[0][(r, r)] = stage_cost(0, r)
        for ell in range(1, L):
            for (b_prev, r_prev), prev_val in dp[ell - 1].items():
                for r in ranks:
                    b_new = b_prev + r
                    if b_new > budget:
                        continue
                    t_c = trans_cost(ell, r_prev, r) if include_trans else F(0)
                    cand = prev_val + t_c + stage_cost(ell, r)
                    key = (b_new, r)
                    if key not in dp[ell] or cand < dp[ell][key]:
                        dp[ell][key] = cand
                        parent[ell][key] = r_prev
        best_r = None
        best_val = None
        for r in ranks:
            key = (budget, r)
            if key in dp[L - 1]:
                if best_val is None or dp[L - 1][key] < best_val:
                    best_val = dp[L - 1][key]
                    best_r = r
        if best_val is None or best_r is None:
            raise VerificationError("infeasible Viterbi budget")
        sched = [0] * L
        cur_b, cur_r = budget, best_r
        for ell in range(L - 1, -1, -1):
            sched[ell] = cur_r
            if ell > 0:
                prev_r = parent[ell][(cur_b, cur_r)]
                cur_b -= cur_r
                cur_r = prev_r
        return best_val, tuple(sched)

    vit_val, vit_sched = solve_viterbi(include_trans=True)

    # Brute-force enumeration over ALL 4^6 = 4,096 rank tuples
    brute_checked = 0
    valid_checked = 0
    brute_best_val = None
    brute_best_scheds: list[tuple[int, ...]] = []
    for sched in itertools.product(ranks, repeat=L):
        brute_checked += 1
        if sum(sched) != budget:
            continue
        valid_checked += 1
        val = total_obj(sched, include_trans=True)
        if brute_best_val is None or val < brute_best_val:
            brute_best_val = val
            brute_best_scheds = [sched]
        elif val == brute_best_val:
            brute_best_scheds.append(sched)

    check(
        brute_checked == 4096 and vit_val == brute_best_val and vit_sched in brute_best_scheds,
        "S3_viterbi_exact_global_optimality",
        f"checked {brute_checked} ({valid_checked} budget-feasible), opt={vit_val}, sched={vit_sched}",
    )

    uniform_sched = (1, 1, 1, 1, 1, 1)
    uniform_val = total_obj(uniform_sched, include_trans=True)
    check(
        vit_val < uniform_val,
        "S3_viterbi_beats_uniform_budget",
        f"viterbi={vit_val} < uniform={uniform_val} (gain={uniform_val - vit_val})",
    )

    # Verify coupling-blind DP (T == 0) is strictly suboptimal under true coupled objective
    _, blind_sched = solve_viterbi(include_trans=False)
    blind_true_val = total_obj(blind_sched, include_trans=True)
    check(
        vit_val < blind_true_val,
        "S3_viterbi_beats_coupling_blind",
        f"coupled={vit_val} ({vit_sched}) < blind={blind_true_val} ({blind_sched})",
    )

    return {
        "solve_viterbi": solve_viterbi,
        "total_obj": total_obj,
        "vit_val": vit_val,
        "vit_sched": vit_sched,
        "blind_sched": blind_sched,
        "blind_true_val": blind_true_val,
    }


# ---------------------------------------------------------------- Part S4: MemoryMosaics Routing
def part_s4_memorymosaics_routing() -> None:
    # 1. Dimension ceiling obstruction: d = 2, 3 distinct 1D tasks (T = 3 > d = 2)
    keys = [
        [F(1), F(0)],
        [F(0), F(1)],
        [F(1), F(1)],
    ]
    Phi_12 = [keys[0], keys[1]]
    P_after_2 = schur_free_projector(Phi_12, F(0))
    check(
        mat_trace(P_after_2) == 0,
        "S4_linear_nullspace_dimension_ceiling",
        "d=2 after 2 orthogonal tasks: tr(S_free(0)) == 0 (exhausted)",
    )

    # Normalized subspace-key score s_t(x) = (k_t . x)^2 / (||k_t||^2 ||x||^2)
    def key_score(k: list[Fraction], x: list[Fraction]) -> Fraction:
        dot = sum(k[i] * x[i] for i in range(len(k)))
        kn2 = sum(k[i] * k[i] for i in range(len(k)))
        xn2 = sum(x[i] * x[i] for i in range(len(x)))
        return (dot * dot) / (kn2 * xn2)

    all_strictly_identified = True
    for t in range(3):
        own = key_score(keys[t], keys[t])
        others = [key_score(keys[j], keys[t]) for j in range(3) if j != t]
        if not (own == F(1) and all(o < own for o in others)):
            all_strictly_identified = False
    check(
        all_strictly_identified,
        "S4_subspace_key_router_breaks_ceiling",
        "all 3 tasks in R^2 strictly identified by cosine-squared key score (own=1 > others)",
    )

    # 2. Multiplicative error suppression: soft router leak w_B * soft SOCA contraction
    sigma_A = F(2)
    alpha_s = F(1, 4)
    soca_factor = alpha_s / (sigma_A + alpha_s)  # (1/4)/(9/4) = 1/9
    w_B_leak = F(1, 5)
    raw_err = F(1)
    unproj_routed = w_B_leak * raw_err
    unrouted_soca = soca_factor * raw_err
    paired_soca_routed = w_B_leak * soca_factor * raw_err
    check(
        paired_soca_routed == F(1, 45)
        and paired_soca_routed < unproj_routed
        and paired_soca_routed < unrouted_soca,
        "S4_multiplicative_error_suppression",
        f"paired={paired_soca_routed} < min(routed={unproj_routed}, soca={unrouted_soca})",
    )


# ---------------------------------------------------------------- Part S5: Planted-Fault Controls
def part_s5_planted_faults(s1: dict[str, object], s3: dict[str, object]) -> None:
    C_A = s1["C_A"]
    Phi_A = s1["Phi_A"]
    dW_naive = s1["dW_naive"]

    # Fault 1: Sign-flipped projector P_bad = I + Phi^T (Phi Phi^T)^{-1} Phi
    G = mat_mul(Phi_A, mat_t(Phi_A))
    G_inv, _ = mat_inv_and_det(G)
    P_flip = mat_add(mat_eye(4), mat_mul(mat_mul(mat_t(Phi_A), G_inv), Phi_A))
    idemp_ok = mat_mul(P_flip, P_flip) == P_flip
    drift_flip = drift_metric(mat_mul(dW_naive, P_flip), C_A)
    check(
        (not idemp_ok) and drift_flip == F(10) and drift_flip > drift_metric(dW_naive, C_A),
        "S5_fault1_sign_flipped_projector_caught",
        f"idempotent={idemp_ok}, drift={drift_flip} (4x worse than naive 5/2)",
    )

    # Fault 2: Rank-deficient projector dropping second principal direction of Phi_A
    Phi_drop = [Phi_A[0]]
    P_drop = schur_free_projector(Phi_drop, F(0))
    drift_drop = drift_metric(mat_mul(dW_naive, P_drop), C_A)
    check(
        drift_drop == F(1, 2) and drift_drop > 0,
        "S5_fault2_rank_deficient_projector_caught",
        f"dropped 1 direction => residual drift={drift_drop} > 0",
    )

    # Fault 3: Diagonal-only EWC substitution on correlated C_A
    dW_diag_sub = mat_scale(F(1, 2), dW_naive)
    drift_diag_sub = drift_metric(dW_diag_sub, C_A)
    check(
        drift_diag_sub == F(5, 8) and drift_diag_sub > 0,
        "S5_fault3_diagonal_ewc_substitution_caught",
        f"diagonal approximation fails zero-drift cert: drift={drift_diag_sub} > 0",
    )

    # Fault 4: Wrong Schur sign S_bad = G_BB + G_BA G_AA^{-1} G_AB on NeuralSplice H=[[2,1],[1,2]]
    H_ns = [[F(2), F(1)], [F(1), F(2)]]
    _, det_H = mat_inv_and_det(H_ns)
    S_bad = H_ns[1][1] + H_ns[1][0] * (F(1) / H_ns[0][0]) * H_ns[0][1]  # 5/2
    det_check_ok = (H_ns[0][0] * S_bad == det_H)
    check(
        S_bad == F(5, 2) and (not det_check_ok) and S_bad > H_ns[1][1],
        "S5_fault4_wrong_schur_sign_caught",
        f"S_bad={S_bad} > G_BB=2 and det(G_AA)*S_bad={H_ns[0][0]*S_bad} != det(H)={det_H}",
    )

    # Fault 5: Corrupted Viterbi dropping transition penalty T_ell
    vit_val = s3["vit_val"]
    blind_true_val = s3["blind_true_val"]
    check(
        blind_true_val > vit_val,
        "S5_fault5_coupling_blind_viterbi_caught",
        f"blind true obj={blind_true_val} > optimal={vit_val}",
    )


def main() -> None:
    part_s0_self_audit()
    s1 = part_s1_drift_and_ewc_refutation()
    part_s2_schur_complement_and_amgm(s1)
    s3 = part_s3_cascade_and_viterbi()
    part_s4_memorymosaics_routing()
    part_s5_planted_faults(s1, s3)
    print(f"VERDICT PASS | checks={CHECKS}/{CHECKS} | exact_Q_zero_float_R4")


if __name__ == "__main__":
    main()
