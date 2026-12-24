#!/usr/bin/env python3
"""Exact rational checks for SOCA-Muon, Hodge-Muon, and Muon Quintic Audit.

Strictly stdlib-only exact rational arithmetic (fractions.Fraction and int).
Zero floats, zero bare asserts, zero math/numpy imports, zero em dashes.
"""

import ast
import pathlib
import sys
from fractions import Fraction


# ---------------------------------------------------------------------------
# Exact Rational Matrix Primitives
# ---------------------------------------------------------------------------

def Q(n, d=1):
    return Fraction(n, d)


def mat_Q(rows):
    return [[Fraction(x) for x in row] for row in rows]


def mat_zero(m, n):
    return [[Fraction(0) for _ in range(n)] for _ in range(m)]


def mat_eye(n):
    return [[Fraction(1 if i == j else 0) for j in range(n)] for i in range(n)]


def mat_T(A):
    m = len(A)
    n = len(A[0])
    return [[A[i][j] for i in range(m)] for j in range(n)]


def mat_add(A, B):
    return [[A[i][j] + B[i][j] for j in range(len(A[0]))] for i in range(len(A))]


def mat_sub(A, B):
    return [[A[i][j] - B[i][j] for j in range(len(A[0]))] for i in range(len(A))]


def mat_scale(c, A):
    c = Fraction(c)
    return [[c * x for x in row] for row in A]


def mat_mul(A, B):
    m = len(A)
    k = len(A[0])
    n = len(B[0])
    if len(B) != k:
        raise ValueError("Matrix dimension mismatch in mat_mul")
    out = [[Fraction(0) for _ in range(n)] for _ in range(m)]
    for i in range(m):
        Ai = A[i]
        oi = out[i]
        for p in range(k):
            a_ip = Ai[p]
            if a_ip != 0:
                Bp = B[p]
                for j in range(n):
                    oi[j] += a_ip * Bp[j]
    return out


def mat_eq(A, B):
    if len(A) != len(B) or len(A[0]) != len(B[0]):
        return False
    for i in range(len(A)):
        for j in range(len(A[0])):
            if A[i][j] != B[i][j]:
                return False
    return True


def mat_is_zero(A):
    for row in A:
        for x in row:
            if x != 0:
                return False
    return True


def mat_trace(A):
    return sum((A[i][i] for i in range(len(A))), Fraction(0))


def mat_frob_inner(A, B):
    total = Fraction(0)
    for i in range(len(A)):
        for j in range(len(A[0])):
            total += A[i][j] * B[i][j]
    return total


def mat_frob_sq(A):
    return mat_frob_inner(A, A)


def mat_sym(A):
    return mat_scale(Fraction(1, 2), mat_add(A, mat_T(A)))


def mat_skew(A):
    return mat_scale(Fraction(1, 2), mat_sub(A, mat_T(A)))


def mat_inv(A):
    n = len(A)
    M = [list(A[i]) + [Fraction(1 if i == j else 0) for j in range(n)] for i in range(n)]
    for col in range(n):
        piv = None
        for r in range(col, n):
            if M[r][col] != 0:
                piv = r
                break
        if piv is None:
            raise ValueError("Singular matrix in mat_inv")
        if piv != col:
            M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        M[col] = [x / pv for x in M[col]]
        for r in range(n):
            if r != col and M[r][col] != 0:
                f = M[r][col]
                M[r] = [M[r][j] - f * M[col][j] for j in range(2 * n)]
    return [row[n:] for row in M]


def mat_det(A):
    n = len(A)
    M = [list(row) for row in A]
    det = Fraction(1)
    for col in range(n):
        piv = None
        for r in range(col, n):
            if M[r][col] != 0:
                piv = r
                break
        if piv is None:
            return Fraction(0)
        if piv != col:
            M[col], M[piv] = M[piv], M[col]
            det = -det
        pv = M[col][col]
        det *= pv
        for r in range(col + 1, n):
            if M[r][col] != 0:
                f = M[r][col] / pv
                for j in range(col, n):
                    M[r][j] -= f * M[col][j]
    return det


def is_spd_sylvester(A):
    n = len(A)
    if not mat_eq(A, mat_T(A)):
        return False
    for k in range(1, n + 1):
        sub = [[A[i][j] for j in range(k)] for i in range(k)]
        if mat_det(sub) <= 0:
            return False
    return True


def drift_A(Delta, C_A):
    return mat_trace(mat_mul(mat_mul(Delta, C_A), mat_T(Delta)))


# ---------------------------------------------------------------------------
# Odd Matrix Polynomials, Newton-Schulz, Halley, Cayley
# ---------------------------------------------------------------------------

MUON_A = Fraction(34445, 10000)
MUON_B = Fraction(-47750, 10000)
MUON_C = Fraction(20315, 10000)


def f_muon(x):
    x = Fraction(x)
    return MUON_A * x + MUON_B * (x ** 3) + MUON_C * (x ** 5)


def df_muon(x):
    x = Fraction(x)
    return MUON_A + 3 * MUON_B * (x ** 2) + 5 * MUON_C * (x ** 4)


def f_ns(x):
    x = Fraction(x)
    return Fraction(3, 2) * x - Fraction(1, 2) * (x ** 3)


def f_g5(x):
    x = Fraction(x)
    return Fraction(15, 8) * x - Fraction(10, 8) * (x ** 3) + Fraction(3, 8) * (x ** 5)


def f_halley(x):
    x = Fraction(x)
    return x * (3 + x * x) / (1 + 3 * x * x)


def odd_poly_mat(X, coeffs):
    """Evaluate p(X) = X * sum_{j=0}^d coeffs[j] * (X^T X)^j."""
    n = len(X[0])
    XtX = mat_mul(mat_T(X), X)
    acc = mat_scale(coeffs[0], mat_eye(n))
    pwr = mat_eye(n)
    for c in coeffs[1:]:
        pwr = mat_mul(pwr, XtX)
        acc = mat_add(acc, mat_scale(c, pwr))
    return mat_mul(X, acc)


def ns_muon_mat_step(X):
    return odd_poly_mat(X, [MUON_A, MUON_B, MUON_C])


def ns_classical_mat_step(X):
    return odd_poly_mat(X, [Fraction(3, 2), Fraction(-1, 2)])


def ns_g5_mat_step(X):
    return odd_poly_mat(X, [Fraction(15, 8), Fraction(-10, 8), Fraction(3, 8)])


def halley_mat_step_right(X):
    """X (3 I + X^T X) (I + 3 X^T X)^(-1)."""
    n = len(X[0])
    In = mat_eye(n)
    XtX = mat_mul(mat_T(X), X)
    num = mat_add(mat_scale(3, In), XtX)
    den = mat_add(In, mat_scale(3, XtX))
    return mat_mul(mat_mul(X, num), mat_inv(den))


def halley_mat_step_left(X):
    """(I + 3 X X^T)^(-1) (3 I + X X^T) X."""
    m = len(X)
    Im = mat_eye(m)
    XXt = mat_mul(X, mat_T(X))
    num = mat_add(mat_scale(3, Im), XXt)
    den = mat_add(Im, mat_scale(3, XXt))
    return mat_mul(mat_mul(mat_inv(den), num), X)


def cayley_exact(tau, J):
    """(I + tau J)^(-1) (I - tau J) for skew J."""
    n = len(J)
    In = mat_eye(n)
    return mat_mul(mat_inv(mat_add(In, mat_scale(tau, J))), mat_sub(In, mat_scale(tau, J)))


def cayley_rodrigues(tau, J):
    """Inversion-free I - (2 tau/(1+tau^2)) J + (2 tau^2/(1+tau^2)) J^2."""
    tau = Fraction(tau)
    n = len(J)
    In = mat_eye(n)
    denom = 1 + tau * tau
    s = (2 * tau) / denom
    one_minus_c = (2 * tau * tau) / denom
    J2 = mat_mul(J, J)
    return mat_add(mat_sub(In, mat_scale(s, J)), mat_scale(one_minus_c, J2))


def binomial_int(n, k):
    if k < 0 or k > n:
        return 0
    k = min(k, n - k)
    num = 1
    den = 1
    for i in range(k):
        num *= (n - i)
        den *= (i + 1)
    return num // den


def poly_eval(coeffs, x):
    x = Fraction(x)
    acc = Fraction(0)
    pwr = Fraction(1)
    for c in coeffs:
        acc += Fraction(c) * pwr
        pwr *= x
    return acc


def bernstein_coeffs_exact(poly_coeffs, L, U):
    d = len(poly_coeffs) - 1
    L = Fraction(L)
    U = Fraction(U)
    h = U - L
    q = [Fraction(0)] * (d + 1)
    for k, pk in enumerate(poly_coeffs):
        pk = Fraction(pk)
        for j in range(k + 1):
            q[j] += pk * binomial_int(k, j) * (L ** (k - j)) * (h ** j)
    B = []
    for m in range(d + 1):
        val = Fraction(0)
        for j in range(m + 1):
            val += q[j] * Fraction(binomial_int(m, j), binomial_int(d, j))
        B.append(val)
    return B


def bernstein_eval(B, L, U, x):
    d = len(B) - 1
    t = (Fraction(x) - Fraction(L)) / (Fraction(U) - Fraction(L))
    one_m_t = 1 - t
    acc = Fraction(0)
    for k, bk in enumerate(B):
        acc += bk * binomial_int(d, k) * (t ** k) * (one_m_t ** (d - k))
    return acc


def poly_shift_exact(poly_coeffs, x0):
    """Expand sum_k poly_coeffs[k] * (x0 + u)^k in powers of u."""
    d = len(poly_coeffs) - 1
    x0 = Fraction(x0)
    out = [Fraction(0)] * (d + 1)
    for k, pk in enumerate(poly_coeffs):
        pk = Fraction(pk)
        for j in range(k + 1):
            out[j] += pk * binomial_int(k, j) * (x0 ** (k - j))
    return out


# ---------------------------------------------------------------------------
# Verification Harness (Zero bare asserts)
# ---------------------------------------------------------------------------

class Verifier:
    def __init__(self):
        self.passed = 0
        self.failed = 0
        self.records = []

    def check(self, name, cond, detail=""):
        if cond:
            self.passed += 1
            self.records.append(("PASS", name, detail))
        else:
            self.failed += 1
            self.records.append(("FAIL", name, detail))


# ---------------------------------------------------------------------------
# Pillar A Checks: Muon Orthogonality Obstruction & SOCA-Muon
# ---------------------------------------------------------------------------

def run_pillar_a(V):
    # A1: Non-diagonal exact-Q 2x2 orthogonality-leak witness (r=2, M=7 -> cos = 3/5)
    U = mat_Q([[Q(3, 5), Q(-4, 5)], [Q(4, 5), Q(3, 5)]])
    Vorth = mat_Q([[Q(5, 13), Q(-12, 13)], [Q(12, 13), Q(5, 13)]])
    V.check("A1_U_V_exact_orthogonal",
            mat_eq(mat_mul(mat_T(U), U), mat_eye(2)) and mat_eq(mat_mul(mat_T(Vorth), Vorth), mat_eye(2)),
            "U, V in O(2, Q)")

    Sig_B = mat_Q([[7, 0], [0, 1]])
    Sig_A = mat_Q([[-1, 0], [0, 7]])
    G_B = mat_mul(mat_mul(U, Sig_B), mat_T(Vorth))
    G_A = mat_mul(mat_mul(U, Sig_A), mat_T(Vorth))
    P_B = mat_mul(U, mat_T(Vorth))
    S_pos = mat_mul(mat_mul(Vorth, Sig_B), mat_T(Vorth))

    V.check("A1_GB_polar_factorization_exact",
            mat_eq(mat_mul(P_B, S_pos), G_B)
            and mat_eq(mat_mul(mat_T(P_B), P_B), mat_eye(2))
            and is_spd_sylvester(S_pos),
            "G_B = P_B * S_pos with P_B in O(2) and S_pos SPD")
    V.check("A1_GB_nondiagonal", G_B[0][1] != 0 and G_B[1][0] != 0,
            f"G_B[0,1]={G_B[0][1]}, G_B[1,0]={G_B[1][0]}")
    V.check("A1_exact_frobenius_orthogonality",
            mat_frob_inner(G_A, G_B) == 0,
            "<G_A, G_B>_F = 0")

    inner_leak = mat_frob_inner(G_A, P_B)
    cos2_leak = (inner_leak * inner_leak) / (mat_frob_sq(G_A) * mat_frob_sq(P_B))
    S1_B = Fraction(7 + 1)
    S2_B = Fraction(49 + 1)
    formula_cos2 = 1 - (S1_B * S1_B) / (2 * S2_B)
    V.check("A1_exact_cosine_leak_3_over_5",
            inner_leak == 6 and cos2_leak == Q(9, 25) and cos2_leak == formula_cos2 and cos2_leak < Q(1, 2),
            f"inner={inner_leak}, cos^2={cos2_leak} = (3/5)^2 < 1/2")

    # A2: General sharp supremum sqrt(1 - 1/r) and spiked family approach to 1
    # r=4, M=45 -> exact rational cos = 11/13 (cos^2 = 121/169 < 3/4)
    sig_r4 = [Fraction(45), Fraction(1), Fraction(1), Fraction(1)]
    a_r4 = [Fraction(-1), Fraction(15), Fraction(15), Fraction(15)]
    dot_orth_r4 = sum(a * s for a, s in zip(a_r4, sig_r4))
    dot_pol_r4 = sum(a_r4)
    norm2_a_r4 = sum(a * a for a in a_r4)
    cos2_r4 = (dot_pol_r4 * dot_pol_r4) / (norm2_a_r4 * 4)
    S1_r4 = sum(sig_r4)
    S2_r4 = sum(s * s for s in sig_r4)
    V.check("A2_rank4_exact_cos_11_over_13",
            dot_orth_r4 == 0 and cos2_r4 == Q(121, 169) and cos2_r4 == 1 - S1_r4 * S1_r4 / (4 * S2_r4) and cos2_r4 < Q(3, 4),
            f"r=4 M=45 cos^2={cos2_r4} = (11/13)^2 < 3/4")

    # Spiked family across ranks r in {1, 2, 3, 4, 8, 16, 100}
    spiked_ok = True
    for r, M in [(1, 7), (2, 7), (3, 10), (4, 45), (8, 100), (16, 200), (100, 1000)]:
        S1 = Fraction(M + (r - 1))
        S2 = Fraction(M * M + (r - 1))
        lhs = 1 - (S1 * S1) / (r * S2)
        rhs = Fraction((r - 1) * (M - 1) * (M - 1), r * (M * M + r - 1))
        strict_bound = (lhs == 0) if r == 1 else (lhs < Fraction(r - 1, r))
        if lhs != rhs or not strict_bound:
            spiked_ok = False
    cos2_r100 = Fraction(99 * 999 * 999, 100 * (1000 * 1000 + 99))
    V.check("A2_sharp_rank_r_supremum_and_limit_to_1",
            spiked_ok and cos2_r100 > Q(98, 100),
            f"r=100 M=1000 cos^2={cos2_r100} > 98/100; strict bound < (r-1)/r for r >= 2, equality for r=1")

    # Isotropic zero-leak check: sigma = (5, 5, 5)
    S1_iso = Fraction(15)
    S2_iso = Fraction(75)
    V.check("A2_isotropic_zero_leak",
            1 - (S1_iso * S1_iso) / (3 * S2_iso) == 0,
            "kappa=1 => max cos^2 = 0")

    # A3: Exact odd-polynomial right-nullspace and left-nullspace preservation
    # Non-diagonal rank-1 old subspace v_old = (1, 2, -1)^T, ||v_old||^2 = 6
    v_old = [[Q(1)], [Q(2)], [Q(-1)]]
    C_old = mat_mul(v_old, mat_T(v_old))
    P_old = mat_scale(Q(1, 6), C_old)
    P_perp = mat_sub(mat_eye(3), P_old)
    V.check("A3_projector_idempotent_symmetric_orthogonal",
            mat_eq(mat_mul(P_perp, P_perp), P_perp)
            and mat_eq(P_perp, mat_T(P_perp))
            and mat_is_zero(mat_mul(P_perp, v_old)),
            "P_perp^2 = P_perp = P_perp^T, P_perp v_old = 0")

    G_raw = mat_Q([[2, -1, 3], [1, 4, -2], [-3, 2, 1]])
    X_right = mat_scale(Q(1, 10), mat_mul(G_raw, P_perp))
    X_left = mat_scale(Q(1, 10), mat_mul(P_perp, G_raw))

    # Check exact right-nullspace invariance across 3 Muon quintic steps, 3 Classical NS steps,
    # 2 g5 steps, and 2 Halley rational steps (plus left==right Halley identity!)
    right_ok = True
    Xk = X_right
    for _ in range(3):
        Xk = ns_muon_mat_step(Xk)
        if not mat_is_zero(mat_mul(Xk, v_old)) or drift_A(Xk, C_old) != 0:
            right_ok = False
    Xk_ns = X_right
    for _ in range(3):
        Xk_ns = ns_classical_mat_step(Xk_ns)
        if not mat_is_zero(mat_mul(Xk_ns, v_old)):
            right_ok = False
    Xk_g5 = ns_g5_mat_step(ns_g5_mat_step(X_right))
    if not mat_is_zero(mat_mul(Xk_g5, v_old)):
        right_ok = False
    Xh_r = halley_mat_step_right(X_right)
    Xh_l = halley_mat_step_left(X_right)
    if not mat_eq(Xh_r, Xh_l) or not mat_is_zero(mat_mul(Xh_r, v_old)):
        right_ok = False
    V.check("A3_odd_poly_and_halley_right_nullspace_exact_zero",
            right_ok,
            "Every Muon/NS/g5/Halley iterate preserves X v_old = 0 and drift = 0 identically")

    # Left-nullspace invariance
    left_ok = True
    Yk = X_left
    for _ in range(3):
        Yk = ns_muon_mat_step(Yk)
        if not mat_is_zero(mat_mul(mat_T(v_old), Yk)):
            left_ok = False
    Yh = halley_mat_step_right(X_left)
    if not mat_is_zero(mat_mul(mat_T(v_old), Yh)):
        left_ok = False
    V.check("A3_odd_poly_and_halley_left_nullspace_exact_zero",
            left_ok,
            "Every Muon/Halley iterate preserves v_old^T Y = 0 identically")

    # A4: Direct comparison AdamW(G P_perp) vs SOCA-Muon(G P_perp) on the exact same G P_perp
    G_proj = mat_mul(G_raw, P_perp)
    # Non-uniform coordinate-wise adaptive inverse-sqrt preconditioner D_inv (entrywise)
    D_inv = mat_Q([[1, Q(1, 2), Q(1, 4)], [Q(1, 2), 1, Q(1, 3)], [Q(1, 4), Q(1, 3), 1]])
    Delta_adamw = [[D_inv[i][j] * G_proj[i][j] for j in range(3)] for i in range(3)]
    drift_adamw = drift_A(Delta_adamw, C_old)
    Delta_soca_muon_1 = ns_muon_mat_step(X_right)
    drift_soca_muon = drift_A(Delta_soca_muon_1, C_old)
    V.check("A4_adamw_on_projected_grad_leaks_while_soca_muon_zero",
            drift_adamw > 0 and drift_soca_muon == 0,
            f"AdamW(G P_perp) drift={drift_adamw} > 0 vs SOCA-Muon drift={drift_soca_muon}")

    # A5: Pre-Projected (SOCA-Muon) vs Post-Projected Muon on 2x3 Pythagorean witness
    # V_23^T = (1/3) [[2, 2, 1], [-1, 2, -2]], Sigma = diag(1, 14), P_perp_3 = diag(1, 1, 0)
    V_23T = mat_Q([[Q(2, 3), Q(2, 3), Q(1, 3)], [Q(-1, 3), Q(2, 3), Q(-2, 3)]])
    Sig_2 = mat_Q([[1, 0], [0, 14]])
    G_23 = mat_mul(Sig_2, V_23T)
    P_perp_3 = mat_Q([[1, 0, 0], [0, 1, 0], [0, 0, 0]])
    C_A3 = mat_Q([[0, 0, 0], [0, 0, 0], [0, 0, 1]])

    # Exact polar(G_23) = V_23T (since V_23T V_23 = I_2 and Sig_2 SPD)
    polar_G23 = V_23T
    V.check("A5_polar_G23_exact",
            mat_eq(mat_mul(polar_G23, mat_T(polar_G23)), mat_eye(2))
            and mat_eq(mat_mul(Sig_2, polar_G23), G_23),
            "polar(G_23) = V_23^T exact")

    Delta_post = mat_mul(polar_G23, P_perp_3)
    GP = mat_mul(G_23, P_perp_3)
    # Exact polar(G_23 P_perp_3) = (1/17) [[15, 8, 0], [-8, 15, 0]]
    Delta_pre = mat_Q([[Q(15, 17), Q(8, 17), 0], [Q(-8, 17), Q(15, 17), 0]])
    S_left_pre = mat_mul(GP, mat_T(Delta_pre))  # GP = S_left_pre * Delta_pre => Delta_pre = polar(GP)
    V.check("A5_polar_GP_exact_rational",
            mat_eq(mat_mul(Delta_pre, mat_T(Delta_pre)), mat_eye(2))
            and is_spd_sylvester(S_left_pre)
            and mat_eq(mat_mul(S_left_pre, Delta_pre), GP),
            "polar(G P_perp) exact rational Stiefel")

    defect_post = mat_frob_sq(mat_sub(mat_mul(Delta_post, mat_T(Delta_post)), mat_eye(2)))
    defect_pre = mat_frob_sq(mat_sub(mat_mul(Delta_pre, mat_T(Delta_pre)), mat_eye(2)))
    # Check eigenvalues of Delta_post Delta_post^T = (1/9)[[8, 2], [2, 5]] are 1 and 4/9 (sv = 1, 2/3)
    M_post = mat_mul(Delta_post, mat_T(Delta_post))
    tr_post = mat_trace(M_post)
    det_post = mat_det(M_post)
    descent_pre = mat_frob_inner(G_23, Delta_pre)
    descent_post = mat_frob_inner(G_23, Delta_post)
    V.check("A5_pre_beats_post_stiefel_and_descent",
            drift_A(Delta_pre, C_A3) == 0
            and drift_A(Delta_post, C_A3) == 0
            and defect_pre == 0
            and defect_post == Q(25, 81)
            and tr_post == Q(13, 9) and det_post == Q(4, 9)
            and descent_pre == Q(34, 3) and descent_post == Q(26, 3)
            and descent_pre / descent_post == Q(17, 13),
            f"defect pre={defect_pre} vs post={defect_post}; sv(post)={{1, 2/3}}; descent {descent_pre} vs {descent_post} (17/13x)")

    # A6: Soft Schur-Polar (Soft SOCA-Muon) double-Pythagorean witness + exact conservation law
    # G = [[35, 12], [0, 0]], C_A = diag(48, 0), alpha = 1 -> S = diag(1/49, 1), S^(1/2) = diag(1/7, 1)
    G_soft = mat_Q([[35, 12], [0, 0]])
    C_soft = mat_Q([[48, 0], [0, 0]])
    alpha = Fraction(1)
    S_half = mat_Q([[Q(1, 7), 0], [0, 1]])
    S_full = mat_Q([[Q(1, 49), 0], [0, 1]])
    V.check("A6_S_free_identity",
            mat_eq(mat_mul(S_half, S_half), S_full)
            and mat_eq(mat_mul(S_full, mat_add(C_soft, mat_scale(alpha, mat_eye(2)))), mat_scale(alpha, mat_eye(2))),
            "S_free(1) = (C_A + I)^(-1) = diag(1/49, 1), S^(1/2) = diag(1/7, 1)")

    # Bare Muon: polar(G_soft) = (1/37)[[35, 12], [0, 0]]
    Delta_bare_s = mat_Q([[Q(35, 37), Q(12, 37)], [0, 0]])
    # Post-Soft: polar(G_soft) S^(1/2) = [[5/37, 12/37], [0, 0]]
    Delta_post_s = mat_mul(Delta_bare_s, S_half)
    # Sandwich p=1/2: polar(G S^(1/2)) S^(1/2); G S^(1/2) = [[5, 12], [0, 0]], norm = 13
    polar_GSh = mat_Q([[Q(5, 13), Q(12, 13)], [0, 0]])
    Delta_half_s = mat_mul(polar_GSh, S_half)  # [[5/91, 12/13], [0, 0]]
    # Hard SOCA-Muon: [[0, 1], [0, 0]]
    Delta_hard_s = mat_Q([[0, 1], [0, 0]])

    d_bare = drift_A(Delta_bare_s, C_soft)
    d_post = drift_A(Delta_post_s, C_soft)
    d_half = drift_A(Delta_half_s, C_soft)
    # Super-damped p=1: G S = [[5/7, 12], [0, 0]], ||G S||^2 = 25/49 + 144 = 7081/49
    # drift(polar(G S) S) = 48 * ( (5/7)/||GS|| * (1/49) )^2 = 48 * (25/49) / (7081/49) * (1/49^2)
    GS_mat = mat_mul(G_soft, S_full)
    gs_norm_sq = mat_frob_sq(GS_mat)
    # Since rank-1, Delta_1 = (1/||GS||) (GS) S, so drift = (1/||GS||^2) * drift((GS) S, C_soft)
    d_one = drift_A(mat_mul(GS_mat, S_full), C_soft) / gs_norm_sq
    d_hard = drift_A(Delta_hard_s, C_soft)

    cons_r1 = d_half + alpha * mat_frob_sq(Delta_half_s)
    desc_post_s = mat_frob_inner(G_soft, Delta_post_s)
    desc_half_s = mat_frob_inner(G_soft, Delta_half_s)
    V.check("A6_soft_soca_muon_drift_hierarchy_and_conservation",
            d_bare == Q(58800, 1369)
            and d_post == Q(1200, 1369)
            and d_half == Q(1200, 8281)
            and d_one == Q(1200, 17001481)
            and d_hard == 0
            and d_bare > d_post > d_half > d_one > d_hard
            and cons_r1 == alpha * 1
            and desc_half_s == 13 and desc_post_s == Q(319, 37) and desc_half_s > desc_post_s,
            f"drift bare={d_bare} > post={d_post} > p1/2={d_half} > p1={d_one} > hard=0; D+a||Delta||^2={cons_r1}; desc {desc_half_s}>{desc_post_s}")

    # Full-rank r=2 exact conservation law and AM-GM bound check on C_A = diag(99, 1), alpha = 1
    # S = diag(1/100, 1/2), S^(1/2) = diag(1/10, 1/sqrt(2)) -> pick C_A = diag(99, 3), alpha = 1 so S^(1/2) = diag(1/10, 1/2)
    C_r2 = mat_Q([[99, 0], [0, 3]])
    Sh_r2 = mat_Q([[Q(1, 10), 0], [0, Q(1, 2)]])
    Sf_r2 = mat_Q([[Q(1, 100), 0], [0, Q(1, 4)]])
    # Any orthogonal tilde_Delta = U in O(2, Q):
    Delta_half_r2 = mat_mul(U, Sh_r2)
    Delta_one_r2 = mat_mul(U, Sf_r2)
    # Exact matrix conservation law: Delta (C + alpha I) Delta^T = alpha * U U^T = alpha I_2
    mat_cons_lhs = mat_mul(mat_mul(Delta_half_r2, mat_add(C_r2, mat_eye(2))), mat_T(Delta_half_r2))
    tr_cons_r2 = drift_A(Delta_half_r2, C_r2) + mat_frob_sq(Delta_half_r2)
    d_half_r2 = drift_A(Delta_half_r2, C_r2)
    d_one_r2 = drift_A(Delta_one_r2, C_r2)
    d_eff_r2 = Q(99, 100) + Q(3, 4)
    # Exact AM-GM tightness at C = diag(1, 1), alpha = 1 -> S = diag(1/2, 1/2) -> drift(Delta_1) = 2 * (1/4) = 1/2 = (alpha/4)*r
    C_tight = mat_eye(2)
    Sf_tight = mat_scale(Q(1, 2), mat_eye(2))
    d_one_tight = drift_A(mat_mul(U, Sf_tight), C_tight)
    V.check("A6_fullrank_conservation_and_amgm_ceiling_tight",
            mat_eq(mat_cons_lhs, mat_eye(2))
            and tr_cons_r2 == 2
            and d_half_r2 == d_eff_r2 and d_half_r2 <= 2
            and d_one_r2 == Q(99, 10000) + Q(3, 16) and d_one_r2 <= Q(1, 2)
            and d_one_tight == Q(1, 2),
            f"r=2 cons={tr_cons_r2}, d_half={d_half_r2}, d_one={d_one_r2} <= 1/2, tight={d_one_tight}")


# ---------------------------------------------------------------------------
# Pillar B Checks: Hodge-Muon, Polar Mixing Obstruction, Cayley-Polar and contraction
# ---------------------------------------------------------------------------

def run_pillar_b(V):
    # B1: Odd-polynomial symmetry & skew-symmetry invariance across n=2, 3, 4
    S3 = mat_Q([[Q(1, 4), Q(-1, 5), Q(1, 10)], [Q(-1, 5), Q(3, 10), Q(1, 8)], [Q(1, 10), Q(1, 8), Q(-1, 5)]])
    K3 = mat_Q([[0, Q(1, 4), Q(-1, 5)], [Q(-1, 4), 0, Q(3, 10)], [Q(1, 5), Q(-3, 10), 0]])
    S4 = mat_Q([[Q(1, 5), Q(1, 10), 0, Q(-1, 8)],
                [Q(1, 10), Q(-1, 4), Q(1, 6), 0],
                [0, Q(1, 6), Q(1, 5), Q(1, 10)],
                [Q(-1, 8), 0, Q(1, 10), Q(1, 4)]])
    K4 = mat_Q([[0, Q(1, 5), Q(-1, 8), Q(1, 10)],
                [Q(-1, 5), 0, Q(1, 6), Q(-1, 9)],
                [Q(1, 8), Q(-1, 6), 0, Q(1, 7)],
                [Q(-1, 10), Q(1, 9), Q(-1, 7), 0]])

    sym_ok = True
    skew_ok = True
    for S_init, K_init in [(S3, K3), (S4, K4)]:
        Sk = S_init
        Kk = K_init
        for _ in range(3):
            Sk = ns_muon_mat_step(Sk)
            Kk = ns_muon_mat_step(Kk)
            if not mat_eq(Sk, mat_T(Sk)):
                sym_ok = False
            if not mat_eq(Kk, mat_scale(-1, mat_T(Kk))):
                skew_ok = False
        Sh = halley_mat_step_right(S_init)
        Kh = halley_mat_step_right(K_init)
        if not mat_eq(Sh, mat_T(Sh)):
            sym_ok = False
        if not mat_eq(Kh, mat_scale(-1, mat_T(Kh))):
            skew_ok = False
    V.check("B1_odd_poly_and_halley_preserve_sym_and_skew",
            sym_ok and skew_ok,
            "All Muon NS and Halley iterates stay in Sym(n) and so(n) for n=3,4")

    # B2: Exact complex/symplectic polar structure Q_K^2 = -P_{im(K)} (n=3 rank-2 & n=4 full-rank)
    # n=3: K = [[0, -3, 4], [3, 0, 0], [-4, 0, 0]] has nonzero singular values 5, 5, 0!
    K_r2 = mat_Q([[0, -3, 4], [3, 0, 0], [-4, 0, 0]])
    Q_K3 = mat_scale(Q(1, 5), K_r2)
    P_im3 = mat_mul(mat_T(Q_K3), Q_K3)
    # Verify K_r2 = Q_K3 * (5 * P_im3), P_im3^2 = P_im3 = P_im3^T, Q_K3^2 = -P_im3
    V.check("B2_skew_polar_symplectic_n3_rank2",
            mat_eq(Q_K3, mat_scale(-1, mat_T(Q_K3)))
            and mat_eq(mat_mul(P_im3, P_im3), P_im3)
            and mat_eq(P_im3, mat_T(P_im3))
            and mat_trace(P_im3) == 2
            and mat_eq(mat_mul(Q_K3, Q_K3), mat_scale(-1, P_im3))
            and mat_eq(mat_mul(Q_K3, mat_scale(5, P_im3)), K_r2),
            "Q_K^T = -Q_K, Q_K^2 = -P_im(K) (rank 2 projector in R^3)")

    # n=4 full-rank skew K = block_diag([[0,-3],[3,0]], [[0,-7],[7,0]]) rotated by O(4, Q)
    H4 = mat_scale(Q(1, 2), mat_Q([[1, 1, 1, 1], [1, -1, 1, -1], [1, 1, -1, -1], [1, -1, -1, 1]]))
    K4_diag = mat_Q([[0, -3, 0, 0], [3, 0, 0, 0], [0, 0, 0, -7], [0, 0, 7, 0]])
    J4_diag = mat_Q([[0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 0, -1], [0, 0, 1, 0]])
    P4_diag = mat_Q([[3, 0, 0, 0], [0, 3, 0, 0], [0, 0, 7, 0], [0, 0, 0, 7]])
    K4_rot = mat_mul(mat_mul(H4, K4_diag), mat_T(H4))
    Q_K4 = mat_mul(mat_mul(H4, J4_diag), mat_T(H4))
    P_K4 = mat_mul(mat_mul(H4, P4_diag), mat_T(H4))
    V.check("B2_skew_polar_complex_structure_n4_fullrank",
            mat_eq(mat_mul(H4, mat_T(H4)), mat_eye(4))
            and mat_eq(Q_K4, mat_scale(-1, mat_T(Q_K4)))
            and mat_eq(mat_mul(Q_K4, Q_K4), mat_scale(-1, mat_eye(4)))
            and is_spd_sylvester(P_K4)
            and mat_eq(mat_mul(Q_K4, P_K4), K4_rot),
            "Full-rank n=4 rotated skew polar factor satisfies Q_K^2 = -I_4")

    # B3: Exact 2x2 100% Hodge-Channel Censoring Phase Transition & Potential-to-Curl Leakage
    J2 = mat_Q([[0, 1], [-1, 0]])
    P_spd = mat_Q([[4, 3], [3, 4]])
    # Witness 1: Potential completely censored (s=3 < k=4, det=+7 > 0)
    G_S1 = mat_Q([[3, 0], [0, -3]])
    G_K1 = mat_scale(4, J2)
    G1 = mat_add(G_S1, G_K1)
    Q1 = J2  # pure skew!
    V.check("B3_2x2_total_potential_censoring",
            mat_det(G1) == 7
            and is_spd_sylvester(P_spd)
            and mat_eq(mat_mul(Q1, P_spd), G1)
            and mat_is_zero(mat_sym(Q1))
            and mat_frob_inner(G_S1, Q1) == 0
            and mat_frob_inner(G_S1, mat_Q([[1, 0], [0, -1]])) == 6,
            "s=3, k=4: polar(G_S+G_K) = J2 => 100% of G_S censored (<G_S, polar(G)> = 0 vs 6)")

    # Witness 2: Curl completely censored (s=4 > k=3, det=-7 < 0)
    G_S2 = mat_Q([[4, 0], [0, -4]])
    G_K2 = mat_scale(3, J2)
    G2 = mat_add(G_S2, G_K2)
    Q2 = mat_Q([[1, 0], [0, -1]])  # pure symmetric!
    V.check("B3_2x2_total_curl_censoring",
            mat_det(G2) == -7
            and mat_eq(mat_mul(Q2, P_spd), G2)
            and mat_is_zero(mat_skew(Q2))
            and mat_frob_inner(G_K2, Q2) == 0
            and mat_frob_inner(G_K2, J2) == 6,
            "s=4, k=3: polar(G_S+G_K) = diag(1,-1) => 100% of G_K censored (<G_K, polar(G)> = 0 vs 6)")

    # Witness 3: Pure potential change alters curl amplitude (3 I + 4 J -> 4/5 J vs 15/2 I + 4 J -> 8/17 J)
    G3a = mat_add(mat_scale(3, mat_eye(2)), mat_scale(4, J2))
    Q3a = mat_add(mat_scale(Q(3, 5), mat_eye(2)), mat_scale(Q(4, 5), J2))
    P3a = mat_scale(5, mat_eye(2))
    G3b = mat_add(mat_scale(Q(15, 2), mat_eye(2)), mat_scale(4, J2))
    Q3b = mat_add(mat_scale(Q(15, 17), mat_eye(2)), mat_scale(Q(8, 17), J2))
    P3b = mat_scale(Q(17, 2), mat_eye(2))
    V.check("B3_2x2_potential_to_curl_amplitude_leak",
            mat_eq(mat_mul(Q3a, P3a), G3a)
            and mat_eq(mat_mul(Q3b, P3b), G3b)
            and mat_eq(mat_mul(mat_T(Q3a), Q3a), mat_eye(2))
            and mat_eq(mat_mul(mat_T(Q3b), Q3b), mat_eye(2))
            and mat_skew(Q3a)[0][1] == Q(4, 5)
            and mat_skew(Q3b)[0][1] == Q(8, 17),
            "Pure symmetric delta G_S = (9/2)I shifts curl polar amplitude 4/5 -> 8/17")

    # B4: Exact cubic Hodge-coupling identity + 3x3 Spurious Orthogonal Curl-Axis Injection
    X3 = mat_add(S3, K3)
    cubic_X3 = mat_mul(mat_mul(X3, mat_T(X3)), X3)
    S3_2 = mat_mul(S3, S3)
    S3_3 = mat_mul(S3_2, S3)
    K3_2 = mat_mul(K3, K3)
    K3_3 = mat_mul(K3_2, K3)
    rhs_sym = mat_sub(S3_3, mat_sub(mat_add(mat_mul(S3, K3_2), mat_mul(K3_2, S3)), mat_mul(mat_mul(K3, S3), K3)))
    rhs_skew = mat_add(mat_scale(-1, K3_3),
                       mat_sub(mat_add(mat_mul(S3_2, K3), mat_mul(K3, S3_2)), mat_mul(mat_mul(S3, K3), S3)))
    V.check("B4_exact_cubic_hodge_coupling_identity",
            mat_eq(mat_sym(cubic_X3), rhs_sym) and mat_eq(mat_skew(cubic_X3), rhs_skew),
            "sym(X X^T X) = S^3-(SK^2+K^2S-KSK), skew(X X^T X) = -K^3+(S^2K+KS^2-SKS)")

    # 3x3 exact polar spurious orthogonal curl-axis witness
    Q_33 = mat_scale(Q(1, 25), mat_Q([[16, -15, -12], [12, 20, -9], [15, 0, 20]]))
    P_33 = mat_Q([[4, 0, 3], [0, 4, 0], [3, 0, 4]])
    G_33 = mat_mul(Q_33, P_33)
    G_33_S = mat_sym(G_33)
    G_33_K = mat_skew(G_33)
    Q_33_skew = mat_skew(Q_33)
    S, K = G_33_S, G_33_K
    S2 = mat_mul(S, S)
    mixed = mat_sub(mat_add(mat_mul(S2, K), mat_mul(K, S2)), mat_mul(mat_mul(S, K), S))
    S_cubed = mat_mul(S2, S)
    K_cubed = mat_mul(mat_mul(K, K), K)
    # Check Hodge-Muon NS on G_33_K (scaled so small enough for exact rational check) keeps (2,3) = 0
    K_33_scaled = mat_scale(Q(1, 10), G_33_K)
    K_33_ns1 = ns_muon_mat_step(K_33_scaled)
    K_33_ns2 = ns_muon_mat_step(K_33_ns1)
    K_33_h = halley_mat_step_right(K_33_scaled)
    V.check("B4_3x3_spurious_orthogonal_curl_axis_injection",
            mat_eq(mat_mul(mat_T(Q_33), Q_33), mat_eye(3))
            and mat_det(Q_33) == 1
            and is_spd_sylvester(P_33)
            and G_33[1][2] == 0 and G_33[2][1] == 0
            and G_33_S[1][2] == 0 and G_33_K[1][2] == 0
            and Q_33_skew[1][2] == Q(-9, 50)
            and mixed[1][2] == Q(252, 25)
            and S_cubed[1][2] == Q(-54522, 3125)
            and K_cubed[1][2] == 0
            and K_33_ns1[1][2] == 0 and K_33_ns2[1][2] == 0 and K_33_h[1][2] == 0,
            f"G[1,2]=G[2,1]=0 yet skew(polar(G))[1,2]={Q_33_skew[1][2]}; mixed cubic 252/25, split skew 0, symmetric cube -54522/3125")

    # B5: Exact Cayley-Polar Retraction & Inversion-Free Cayley-Rodrigues Theorem
    tau = Q(1, 2)
    # General skew (unconverged NS iterate) -> exact Cayley is exact SO(3)
    K3_ns = ns_muon_mat_step(K3)
    C_gen = cayley_exact(tau, K3_ns)
    V.check("B5_exact_cayley_general_skew_in_SO3",
            mat_eq(mat_mul(mat_T(C_gen), C_gen), mat_eye(3)) and mat_det(C_gen) == 1,
            "Exact Cayley of finite NS skew iterate has C^T C = I and det = 1")

    # Polar skew Q_K3 (Q_K3^2 = -P_im3) & Q_K4 (Q_K4^2 = -I_4) -> Rodrigues == Exact Cayley identically!
    C_pol3 = cayley_exact(tau, Q_K3)
    R_pol3 = cayley_rodrigues(tau, Q_K3)
    C_pol4 = cayley_exact(tau, Q_K4)
    R_pol4 = cayley_rodrigues(tau, Q_K4)
    V.check("B5_cayley_rodrigues_exact_no_inverse_for_polar_skew",
            mat_eq(C_pol3, R_pol3)
            and mat_eq(mat_mul(mat_T(R_pol3), R_pol3), mat_eye(3))
            and mat_eq(C_pol4, R_pol4)
            and mat_eq(mat_mul(mat_T(R_pol4), R_pol4), mat_eye(4)),
            "For polar skew J (J^2=-P), inversion-free Rodrigues equals exact Cayley identically")

    # Unpolished Rodrigues orthogonality defect identity: R(tau, sig J2)^T R = (1 - 4 tau^4 sig^2 (1-sig^2)/(1+tau^2)^2) I_2
    defect_id_ok = True
    for sig in [Q(68, 100), Q(701, 1000), Q(986, 1000), Q(1, 1)]:
        R_sig = cayley_rodrigues(tau, mat_scale(sig, J2))
        RtR = mat_mul(mat_T(R_sig), R_sig)
        expected_diag = 1 - (4 * (tau ** 4) * (sig ** 2) * (1 - sig ** 2)) / ((1 + tau ** 2) ** 2)
        R3 = cayley_rodrigues(tau, mat_scale(sig, Q_K3))
        expected3 = mat_sub(mat_eye(3), mat_scale(1 - expected_diag, P_im3))
        if not mat_eq(mat_mul(mat_T(R3), R3), expected3):
            defect_id_ok = False
        if not mat_eq(RtR, mat_scale(expected_diag, mat_eye(2))):
            defect_id_ok = False
    V.check("B5_rodrigues_unpolished_orthogonality_defect_identity",
            defect_id_ok,
            "Exact R^T R = I - c P on rank-two examples in dimensions 2 and 3")

    # B6: contraction stability bridge: h(m^2 + m rho + beta^2) <= 2m
    # Let h = 1, m = 1/2, rho = 1/2 => beta_max^2 = 2m/h - m^2 - m*rho = 1 - 1/4 - 1/4 = 1/2
    # S = diag(1/2, 1), K_safe = (7/10) J2 => beta^2 = 49/100 <= 1/2 -> T = I - (S + K_safe) contractive!
    # K_leak = (4/5) J2 => beta^2 = 64/100 > 1/2 -> check ||T v||^2 > ||v||^2 on worst-case v!
    # For T = [[1/2, -b], [b, 0]], T^T T = [[1/4 + b^2, -b/2], [-b/2, b^2]].
    # At b = 7/10: trace = 1/4 + 98/100 = 123/100, det = (1/4)(49/100) + 49/100*49/100 - 49/400 = (49/100)^2
    S_guard = mat_Q([[Q(1, 2), 0], [0, 1]])
    T_safe = mat_sub(mat_eye(2), mat_add(S_guard, mat_scale(Q(7, 10), J2)))
    M_safe = mat_sub(mat_eye(2), mat_mul(mat_T(T_safe), T_safe))
    # For K_leak = (4/5) J2 (from unguarded curl step pushing beta^2 = 16/25 > 1/2):
    # T_leak v = [13/10, 4/5], ||T_leak v||^2 = 169/100 + 64/100 = 233/100 > 2 = ||v||^2 !!
    T_leak = mat_sub(mat_eye(2), mat_add(S_guard, mat_scale(Q(4, 5), J2)))
    v_test = [[Q(1)], [Q(-1)]]
    Tv_leak = mat_mul(T_leak, v_test)
    norm_sq_v = mat_frob_sq(v_test)
    norm_sq_Tv_leak = mat_frob_sq(Tv_leak)
    Tv_safe = mat_mul(T_safe, v_test)
    norm_sq_Tv_safe = mat_frob_sq(Tv_safe)
    V.check("B6_contraction_guard_exact_separation",
            is_spd_sylvester(M_safe)
            and norm_sq_Tv_safe < norm_sq_v
            and norm_sq_Tv_leak == Q(233, 100) and norm_sq_Tv_leak > norm_sq_v,
            f"Safe b=7/10 (b^2=49/100<=1/2): I-T^T T SPD; Leak b=4/5 (16/25>1/2): ||Tv||^2={norm_sq_Tv_leak} > {norm_sq_v}")

    # B7: SOCA-Hodge-Muon Unification (two-sided congruence P_perp G_S P_perp & P_perp G_K P_perp)
    v_old = [[Q(1)], [Q(2)], [Q(-1)]]
    P_perp = mat_sub(mat_eye(3), mat_scale(Q(1, 6), mat_mul(v_old, mat_T(v_old))))
    GS_cong = mat_mul(mat_mul(P_perp, S3), P_perp)
    GK_cong = mat_mul(mat_mul(P_perp, K3), P_perp)
    GS_ns = ns_muon_mat_step(ns_muon_mat_step(GS_cong))
    GK_ns = ns_muon_mat_step(ns_muon_mat_step(GK_cong))
    C_soca_hodge = cayley_exact(tau, GK_ns)
    V.check("B7_soca_hodge_muon_unification_pointwise_fixation",
            mat_eq(GS_ns, mat_T(GS_ns))
            and mat_eq(GK_ns, mat_scale(-1, mat_T(GK_ns)))
            and mat_is_zero(mat_mul(GS_ns, v_old))
            and mat_is_zero(mat_mul(GK_ns, v_old))
            and mat_eq(mat_mul(mat_T(C_soca_hodge), C_soca_hodge), mat_eye(3))
            and mat_eq(mat_mul(C_soca_hodge, v_old), v_old),
            "SOCA-Hodge-Muon preserves Sym/so(n), zero drift, and Cayley fixes v_old pointwise")


# ---------------------------------------------------------------------------
# Pillar C Checks: Exact-Q Muon Quintic Audit & Hybrid Polish
# ---------------------------------------------------------------------------

def run_pillar_c(V):
    # C1: Non-fixed point at x=1, fixed-point quadratic, rational bracket & zero-calculus repelling proof
    disc = MUON_B * MUON_B - 4 * MUON_C * (MUON_A - 1)
    V.check("C1_muon_non_fixed_at_1_and_discriminant",
            f_muon(1) == Q(701, 1000)
            and df_muon(1) == Q(-723, 1000)
            and disc == Q(1468309, 500000)
            # Fraction is reduced. A nonsquare denominator excludes rational
            # roots of the quadratic in x^2, hence nonzero rational fixed points.
            and 707**2 < disc.denominator < 708**2,
            f"fM(1)={f_muon(1)}, fM'(1)={df_muon(1)}, disc={disc}")

    f86_gap = f_muon(Q(86, 100)) - Q(86, 100)
    f87_gap = f_muon(Q(87, 100)) - Q(87, 100)
    f868_gap = f_muon(Q(868, 1000)) - Q(868, 1000)
    f869_gap = f_muon(Q(869, 1000)) - Q(869, 1000)
    # Zero-calculus repelling divided-difference upper bound on [86/100, 87/100] and [868/1000, 869/1000]:
    # (fM(x)-fM(y))/(x-y) = a + b(x^2+xy+y^2) + c(x^4+x^3y+x^2y^2+xy^3+y^4)
    # <= a + 3 b L^2 + 5 c U^4 (since b < 0, c > 0)
    dd_upper_wide = MUON_A + 3 * MUON_B * (Q(86, 100) ** 2) + 5 * MUON_C * (Q(87, 100) ** 4)
    dd_upper_tight = MUON_A + 3 * MUON_B * (Q(868, 1000) ** 2) + 5 * MUON_C * (Q(869, 1000) ** 4)
    # Plus exact 5-coefficient Bernstein certificate of (-fM'(x) - 3/2) > 0 on [86/100, 87/100]
    P_repel = [-MUON_A - Q(3, 2), Q(0), -3 * MUON_B, Q(0), -5 * MUON_C]
    B_repel = bernstein_coeffs_exact(P_repel, Q(86, 100), Q(87, 100))
    # Verify exact polynomial equality of Bernstein expansion at 6 distinct points (degree 4 => uniquely determined!)
    repel_eq = all(
        bernstein_eval(B_repel, Q(86, 100), Q(87, 100), Q(860 + k, 1000))
        == (-df_muon(Q(860 + k, 1000)) - Q(3, 2))
        for k in range(6)
    )
    V.check("C1_unique_interior_fixed_point_strictly_repelling",
            f86_gap > 0 and f87_gap < 0
            and f868_gap > 0 and f869_gap < 0
            and dd_upper_wide < Q(-13, 10)
            and dd_upper_tight < Q(-3, 2)
            and all(bk > 0 for bk in B_repel)
            and repel_eq,
            f"irrational x_- in (868/1000, 869/1000); div-diff <= {dd_upper_wide} < -13/10 on [86/100,87/100], < -3/2 on tight bracket; all 5 Bernstein coeffs > 0")

    # C2: Zero-calculus invariant oscillation band fM([17/25, 57/50]) subset (17/25, 57/50)
    L_band = Q(17, 25)
    U_band = Q(57, 50)
    P_low = [-L_band, MUON_A, Q(0), MUON_B, Q(0), MUON_C]
    P_high = [U_band, -MUON_A, Q(0), -MUON_B, Q(0), -MUON_C]

    # Lower bound certificate: Taylor shift at x0 = 21/20, split 3*t^2 + d1*t + r0 + t^2 * g(t)
    # where g(-2/5 + u) has all 4 positive coefficients!
    x0 = Q(21, 20)
    r0, d1, d2, d3, d4, d5 = poly_shift_exact(P_low, x0)
    g_u = poly_shift_exact([d2 - 3, d3, d4, d5], Q(-2, 5))
    # Verify exact algebraic identity at 7 points (degree 5 => exact polynomial identity in Q[x]!)
    low_id_ok = True
    for idx in range(7):
        xv = Q(13, 20) + Q(idx, 10)
        t = xv - x0
        u = xv - Q(13, 20)
        lhs = f_muon(xv) - L_band
        rhs = (3 * (t + d1 / 6) ** 2 + (r0 - d1 * d1 / 12)) + (t * t) * poly_eval(g_u, u)
        if lhs != rhs:
            low_id_ok = False
    V.check("C2_invariant_band_lower_bound_taylor_sos_exact",
            low_id_ok and (r0 - d1 * d1 / 12) > 0 and all(c > 0 for c in g_u),
            "Exact SOS identity proves fM(x) > 17/25 for ALL x >= 13/20 (zero calculus)")

    # Upper bound certificate: single-segment 6-coeff Bernstein certificate of U_band - fM(x) on [17/25, 57/50]
    B_high = bernstein_coeffs_exact(P_high, L_band, U_band)
    high_id_ok = all(
        bernstein_eval(B_high, L_band, U_band, L_band + Q(k, 10) * (U_band - L_band))
        == (U_band - f_muon(L_band + Q(k, 10) * (U_band - L_band)))
        for k in range(7)
    )
    V.check("C2_invariant_band_upper_bound_bernstein_exact",
            high_id_ok and all(bk > 0 for bk in B_high),
            "All 6 Bernstein coeffs of (57/50 - fM(x)) > 0 on [17/25, 57/50] (zero calculus)")

    # Escape for all x >= 13/10: all 6 shifted coeffs of fM(13/10 + u) - (13/10 + u) > 0
    P_esc = [Q(0), MUON_A - 1, Q(0), MUON_B, Q(0), MUON_C]
    esc_u = poly_shift_exact(P_esc, Q(13, 10))
    esc_id_ok = all(
        f_muon(Q(13, 10) + Q(k, 5)) - (Q(13, 10) + Q(k, 5)) == poly_eval(esc_u, Q(k, 5))
        for k in range(7)
    )
    V.check("C2_upper_escape_blowup_certificate_x_ge_13_over_10",
            esc_id_ok and all(c > 0 for c in esc_u) and esc_u[0] > Q(1, 5),
            "All 6 shift coeffs at x=13/10 strictly positive (min drift > 1/5 per step => diverges to +inf)")

    # Check only the first eight iterates here.
    orb = [Fraction(1)]
    for _ in range(8):
        orb.append(f_muon(orb[-1]))
    V.check("C2_orbit_from_1_trapped_in_oscillation_band",
            all(L_band < x < U_band for x in orb[1:])
            and orb[1] == Q(701, 1000)
            and orb[2] > 1 and orb[3] < 1 and orb[4] > 1 and orb[5] < 1,
            "First eight iterates in band, first five alternate across 1")

    # C3: Exact algebraic error factorizations + zero-calculus strict monotonicity of Halley
    test_pts = [Q(1, 100), Q(1, 10), Q(17, 25), Q(9, 10), Q(1, 1), Q(57, 50), Q(3, 1)]
    ns_id = all(1 - f_ns(x) == Q(1, 2) * ((1 - x) ** 2) * (2 + x) for x in test_pts)
    g5_id = all(1 - f_g5(x) == Q(1, 8) * ((1 - x) ** 3) * (8 + 9 * x + 3 * x * x) for x in test_pts)
    h_id = all(1 - f_halley(x) == ((1 - x) ** 3) / (1 + 3 * x * x) for x in test_pts)
    h_mono_id = True
    for i in range(len(test_pts)):
        for j in range(i + 1, len(test_pts)):
            x, y = test_pts[i], test_pts[j]
            lhs = f_halley(y) - f_halley(x)
            rhs = (y - x) * (3 * ((1 - x * y) ** 2) + (x - y) ** 2) / ((1 + 3 * x * x) * (1 + 3 * y * y))
            if lhs != rhs or lhs <= 0:
                h_mono_id = False
    # Exact global convergence of Halley on x > 1: x - h(x) = 2 x (x^2 - 1) / (1 + 3 x^2) > 0
    h_above1_ok = all(
        x - f_halley(x) == (2 * x * (x * x - 1)) / (1 + 3 * x * x) and f_halley(x) > 1 and f_halley(x) < x
        for x in [Q(57, 50), Q(13, 10), Q(2, 1), Q(10, 1)]
    )
    V.check("C3_exact_error_factorizations_and_halley_zero_calc_monotonicity",
            ns_id and g5_id and h_id and h_mono_id and h_above1_ok,
            "Exact NS/g5/Halley cubic identities + 1-line Halley strict monotonicity & global convergence")

    # Exact Halley band-collapse bounds on [17/25, 57/50]
    err_h_L = 1 - f_halley(L_band)
    err_h_U = f_halley(U_band) - 1
    err_hh_L = 1 - f_halley(f_halley(L_band))
    err_ns_L = 1 - f_ns(L_band)
    err_ns_U = 1 - f_ns(U_band)
    V.check("C3_exact_band_collapse_bounds",
            err_h_L == Q(128, 9325) and err_h_L < Q(1, 72)
            and err_h_U == Q(343, 612350) and err_h_U < Q(1, 1700)
            and err_hh_L < Q(1, 1000000)
            and err_ns_L > 0 and err_ns_U > 0 and err_ns_L < Q(14, 100) and err_ns_U < Q(1, 30),
            f"1-h(17/25)={err_h_L} < 1/72; h(57/50)-1={err_h_U} < 1/1700; 1-h(h(17/25)) < 10^-6")

    # C4: Exact rational convergence comparison at sigma = 1/10, 1/100, 1/1000
    def apply_ops(x, ops):
        for fn in ops:
            x = fn(x)
        return x

    def abs_err(y):
        return (1 - y) if y <= 1 else (y - 1)

    ops_5M = [f_muon] * 5
    ops_5NS = [f_ns] * 5
    ops_5H = [f_halley] * 5
    ops_4M1NS = [f_muon] * 4 + [f_ns]
    ops_4M1g5 = [f_muon] * 4 + [f_g5]
    ops_4M1H = [f_muon] * 4 + [f_halley]
    ops_3M2H = [f_muon] * 3 + [f_halley] * 2
    ops_5M1H = [f_muon] * 5 + [f_halley]

    # sigma = 1/10
    s10 = Q(1, 10)
    e10_5M = abs_err(apply_ops(s10, ops_5M))
    e10_5NS = abs_err(apply_ops(s10, ops_5NS))
    e10_5H = abs_err(apply_ops(s10, ops_5H))
    e10_4M1NS = abs_err(apply_ops(s10, ops_4M1NS))
    e10_4M1g5 = abs_err(apply_ops(s10, ops_4M1g5))
    e10_4M1H = abs_err(apply_ops(s10, ops_4M1H))
    e10_3M2H = abs_err(apply_ops(s10, ops_3M2H))
    V.check("C4_exact_Q_convergence_sigma_1_over_10",
            e10_5M > Q(28, 100)
            and e10_5NS > Q(34, 100)
            and e10_4M1NS < Q(18, 1000)
            and e10_4M1g5 < Q(4, 1000)
            and e10_4M1H < Q(3, 10000)
            and e10_3M2H < Q(1, 1000000)
            and e10_5H < Q(1, 1000000000),
            "sigma=1/10: 5M>0.28, 4M+1NS<0.018, 4M+1g5<0.004, 4M+1H<3e-4, 3M+2H<1e-6")

    # sigma = 1/100
    s100 = Q(1, 100)
    e100_5M = abs_err(apply_ops(s100, ops_5M))
    e100_5NS = abs_err(apply_ops(s100, ops_5NS))
    e100_5H = abs_err(apply_ops(s100, ops_5H))
    e100_4M1NS = abs_err(apply_ops(s100, ops_4M1NS))
    e100_4M1g5 = abs_err(apply_ops(s100, ops_4M1g5))
    e100_4M1H = abs_err(apply_ops(s100, ops_4M1H))
    e100_3M2H = abs_err(apply_ops(s100, ops_3M2H))
    V.check("C4_exact_Q_convergence_sigma_1_over_100",
            e100_5M > Q(30, 100)
            and e100_5NS > Q(92, 100)
            and e100_5H < Q(16, 1000)
            and e100_4M1NS < Q(14, 1000)
            and e100_4M1g5 < Q(3, 1000)
            and e100_4M1H < Q(2, 10000)
            and e100_3M2H < Q(1, 1000)
            and e100_4M1H < e100_5H,
            "sigma=1/100: 5M>0.30, 5NS>0.92, 5H<0.016, 4M+1NS<0.014, 4M+1g5<0.003, 4M+1H<2e-4 (<5H!)")

    # sigma = 1/1000
    s1000 = Q(1, 1000)
    e1000_5M = abs_err(apply_ops(s1000, ops_5M))
    e1000_5NS = abs_err(apply_ops(s1000, ops_5NS))
    e1000_5H = abs_err(apply_ops(s1000, ops_5H))
    e1000_5M1H = abs_err(apply_ops(s1000, ops_5M1H))
    V.check("C4_exact_Q_convergence_sigma_1_over_1000",
            e1000_5NS > Q(99, 100)
            and e1000_5H > Q(76, 100)
            and e1000_5M > Q(52, 100)
            and e1000_5M1H < Q(9, 100)
            and e1000_5M1H < e1000_5M / 5,
            "sigma=1/1000: 5NS>0.99, 5H>0.76, 5M>0.52, 5M+1H<0.09 (>5x tighter than 5M)")


# ---------------------------------------------------------------------------
# Part D: Planted-Fault Self-Checks & AST Hygiene Audit
# ---------------------------------------------------------------------------

def run_planted_faults_and_ast_audit(V):
    # Fault 1: Claiming rank-2 cosine leak can reach or exceed sqrt(1/2)
    V.check("D1_planted_fault_rank2_bound_caught",
            not (Q(9, 25) >= Q(1, 2)),
            "Planted false claim cos^2 >= 1/2 for r=2 cleanly rejected")

    # Fault 2: Claiming AdamW on G P_perp preserves zero Task-A drift
    v_old = [[Q(1)], [Q(2)], [Q(-1)]]
    C_old = mat_mul(v_old, mat_T(v_old))
    P_perp = mat_sub(mat_eye(3), mat_scale(Q(1, 6), C_old))
    G_raw = mat_Q([[2, -1, 3], [1, 4, -2], [-3, 2, 1]])
    G_proj = mat_mul(G_raw, P_perp)
    D_inv = mat_Q([[1, Q(1, 2), Q(1, 4)], [Q(1, 2), 1, Q(1, 3)], [Q(1, 4), Q(1, 3), 1]])
    Delta_adamw = [[D_inv[i][j] * G_proj[i][j] for j in range(3)] for i in range(3)]
    V.check("D2_planted_fault_adamw_zero_leak_caught",
            not (drift_A(Delta_adamw, C_old) == 0),
            "Planted false claim AdamW(G P_perp) has zero drift cleanly rejected")

    # Fault 3: Claiming polar(G_S + G_K) == polar(G_S) + polar(G_K)
    J2 = mat_Q([[0, 1], [-1, 0]])
    pol_sum = mat_add(mat_Q([[1, 0], [0, -1]]), J2)
    V.check("D3_planted_fault_polar_additivity_caught",
            not mat_eq(J2, pol_sum),
            "Planted false claim polar(G_S+G_K) == polar(G_S)+polar(G_K) cleanly rejected")

    # Fault 4: Claiming Muon quintic fixes x = 1
    V.check("D4_planted_fault_muon_fixes_1_caught",
            not (f_muon(1) == 1),
            "Planted false claim fM(1) == 1 cleanly rejected")

    # Fault 5: Perturbing upper band to 113/100 (too tight!) must fail Bernstein positivity
    P_tight = [Q(113, 100), -MUON_A, Q(0), -MUON_B, Q(0), -MUON_C]
    B_tight = bernstein_coeffs_exact(P_tight, Q(17, 25), Q(113, 100))
    V.check("D5_planted_fault_overtight_band_caught",
            not all(bk > 0 for bk in B_tight) and f_muon(Q(17, 25)) > Q(113, 100),
            "Planted too-tight upper band 113/100 rejected by direct evaluation at 17/25")

    # Fault 6: Claiming Muon stays bounded above x = 13/10
    V.check("D6_planted_fault_muon_bounded_at_13_over_10_caught",
            not (f_muon(Q(13, 10)) <= Q(13, 10)),
            "Planted false claim fM(13/10) <= 13/10 cleanly rejected")

    # AST self-audit of this file
    src = pathlib.Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    bare_asserts = 0
    float_literals = 0
    float_calls = 0
    forbidden_imports = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            bare_asserts += 1
        elif isinstance(node, ast.Constant) and isinstance(node.value, float):
            float_literals += 1
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "float":
            float_calls += 1
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ("math", "numpy", "torch", "random", "decimal"):
                    forbidden_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module in ("math", "numpy", "torch", "random", "decimal"):
                forbidden_imports.append(node.module)
    em_dashes = src.count("\u2014")
    en_dashes = src.count("\u2013")
    V.check("D7_ast_hygiene_zero_floats_asserts_dashes",
            bare_asserts == 0
            and float_literals == 0
            and float_calls == 0
            and len(forbidden_imports) == 0
            and em_dashes == 0
            and en_dashes == 0,
            f"asserts={bare_asserts}, float_lit={float_literals}, float_call={float_calls}, forb_imp={forbidden_imports}, em={em_dashes}, en={en_dashes}")


def main():
    V = Verifier()
    run_pillar_a(V)
    run_pillar_b(V)
    run_pillar_c(V)
    run_planted_faults_and_ast_audit(V)

    print("=== EXACT-Q VERIFIER (SOCA-MUON & HODGE-MUON) ===")
    for status, name, detail in V.records:
        print(f"[{status}] {name}: {detail}")
    total = V.passed + V.failed
    print(f"SUMMARY: {V.passed}/{total} checks PASS, {V.failed} FAIL")
    if V.failed != 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
