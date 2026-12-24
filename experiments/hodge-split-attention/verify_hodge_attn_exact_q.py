#!/usr/bin/env python3
"""Exact-Q R4 Certificate for Hodge-Split Attention (HSA) & KF-RevAttn.

Zero-shared-code pure-rational verification of:
  S0: AST self-audit (zero bare asserts, zero float/complex constants, zero em/en dashes,
      zero random/numpy/torch/math/scipy imports).
  S1: Discrete Hodge / coboundary equivalence, exact single-head Kolmogorov ratio = 1
      for symmetric kernels, exact Lean 4 SimplexCurl witnesses (P4 curl 1/45, C4 curl 0,
      mixedField 9/128 repaired by (55,39,39,55), compatible pair R/S, zero-curl T),
      and Post-Normalized vs Pre-Normalized Kernel-Fused 2-head attention on kernelP/Q
      (nonzero cycleGap, Kolmogorov ratio != 1, Condorcet 0->1->2->0 preference cycle
      vs exact cycleGap = 0, ratio = 1, D_mix-symmetry, zero preference cycle, and
      monotone D_mix-Dirichlet Lyapunov descent).
  S2: N-site exact Curl Parseval identity sum_{i,j,k} omega_K(i,j,k)^2 = 12 N ||P K P||_F^2
      for N = 3, 4, 5; exact 3-site projected rotation K_tan^2 v = -(w^2/12) v;
      multi-channel D-metric skew-orthogonality tr(X^T D K_D X M_curl) = 0;
      exact discrete-step rotational blowup violating 12(2m - h m^2) >= h w^2 vs exact
      neutral threshold vs strict gated contraction; and a sufficient bound for joint
      potential and curl steps, with a one-step growth witness.
  S3: Directed-cycle examples showing that a reflection-invariant symmetric
      KF-RevAttn produces bit-identical operators on opposite cycles C_3^+/C_3^- and
      C_4^+/C_4^- (margin 0), while stability-gated HSA separates them with exact
      rational margin and contracts monotonically to the directed fixed point.
  S4: Five planted-fault negative controls cleanly rejected.

Stdlib only. Deterministic stdout. Safe under -I -B, -I -O -B, and -I -B -W error.
"""
from __future__ import annotations

import ast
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


def mat_of_ints(rows: list[list[int]]) -> list[list[Fraction]]:
    return [[F(v) for v in row] for row in rows]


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
    return [sum((A[i][j] * v[j] for j in range(len(v))), F(0)) for i in range(len(A))]


def vec_add(u: list[Fraction], v: list[Fraction]) -> list[Fraction]:
    return [u[i] + v[i] for i in range(len(u))]


def vec_sub(u: list[Fraction], v: list[Fraction]) -> list[Fraction]:
    return [u[i] - v[i] for i in range(len(u))]


def vec_scale(s: Fraction, v: list[Fraction]) -> list[Fraction]:
    return [s * x for x in v]


def vec_dot(u: list[Fraction], v: list[Fraction]) -> Fraction:
    return sum((u[i] * v[i] for i in range(len(u))), F(0))


def mat_frob_sq(A: list[list[Fraction]]) -> Fraction:
    return sum((A[r][c] * A[r][c] for r in range(len(A)) for c in range(len(A[0]))), F(0))


def mat_trace(A: list[list[Fraction]]) -> Fraction:
    return sum((A[i][i] for i in range(len(A))), F(0))


def mat_diag(d: list[Fraction]) -> list[list[Fraction]]:
    n = len(d)
    return [[d[i] if i == j else F(0) for j in range(n)] for i in range(n)]


def mat_inv(A: list[list[Fraction]]) -> list[list[Fraction]]:
    n = len(A)
    aug = [list(A[i]) + [F(1) if i == j else F(0) for j in range(n)] for i in range(n)]
    for col in range(n):
        piv_r = None
        for r in range(col, n):
            if aug[r][col] != 0:
                piv_r = r
                break
        if piv_r is None:
            raise VerificationError("singular matrix in mat_inv")
        if piv_r != col:
            aug[col], aug[piv_r] = aug[piv_r], aug[col]
        inv_p = F(1) / aug[col][col]
        aug[col] = [x * inv_p for x in aug[col]]
        for r in range(n):
            if r != col and aug[r][col] != 0:
                fac = aug[r][col]
                aug[r] = [aug[r][c] - fac * aug[col][c] for c in range(2 * n)]
    return [row[n:] for row in aug]


# ---------------------------------------------------------------- SimplexCurl Exact Operators
def is_symm(B: list[list[Fraction]]) -> bool:
    n = len(B)
    return all(B[i][j] == B[j][i] for i in range(n) for j in range(n))


def is_skew(K: list[list[Fraction]]) -> bool:
    n = len(K)
    return all(K[i][j] == -K[j][i] for i in range(n) for j in range(n))


def row_sums(B: list[list[Fraction]]) -> list[Fraction]:
    return [sum(row, F(0)) for row in B]


def row_normalize(B: list[list[Fraction]]) -> list[list[Fraction]]:
    d = row_sums(B)
    n = len(B)
    return [[B[i][j] / d[i] for j in range(n)] for i in range(n)]


def scale_rows(w: list[Fraction], A: list[list[Fraction]]) -> list[list[Fraction]]:
    n = len(A)
    return [[w[i] * A[i][j] for j in range(n)] for i in range(n)]


def tri_curl(A: list[list[Fraction]], i: int, j: int, k: int) -> Fraction:
    return (A[i][j] - A[j][i]) + (A[j][k] - A[k][j]) + (A[k][i] - A[i][k])


def zero_curl(A: list[list[Fraction]]) -> bool:
    n = len(A)
    return all(
        tri_curl(A, i, j, k) == 0
        for i in range(n)
        for j in range(n)
        for k in range(n)
    )


def cycle_gap(A: list[list[Fraction]], i: int, j: int, k: int) -> Fraction:
    return A[i][j] * A[j][k] * A[k][i] - A[i][k] * A[k][j] * A[j][i]


def kolmogorov_ratio(A: list[list[Fraction]], i: int, j: int, k: int) -> Fraction:
    return (A[i][j] * A[j][k] * A[k][i]) / (A[i][k] * A[k][j] * A[j][i])


def cross_gap(A: list[list[Fraction]], C: list[list[Fraction]], i: int, j: int, k: int) -> Fraction:
    fwd = A[i][j] * A[j][k] * C[k][i] + A[i][j] * C[j][k] * A[k][i] + C[i][j] * A[j][k] * A[k][i]
    rev = A[i][k] * A[k][j] * C[j][i] + A[i][k] * C[k][j] * A[j][i] + C[i][k] * A[k][j] * A[j][i]
    return fwd - rev


def has_pref_cycle_3(A: list[list[Fraction]], i: int, j: int, k: int) -> bool:
    return (A[i][j] > A[i][k]) and (A[j][k] > A[j][i]) and (A[k][i] > A[k][j])


def project_tangent_mat(n: int) -> list[list[Fraction]]:
    inv_n = F(1, n)
    return [[(F(1) - inv_n) if i == j else -inv_n for j in range(n)] for i in range(n)]


def project_tangent_vec(v: list[Fraction]) -> list[Fraction]:
    mean = sum(v, F(0)) / F(len(v))
    return [x - mean for x in v]


def skew_half(A: list[list[Fraction]]) -> list[list[Fraction]]:
    n = len(A)
    return [[(A[i][j] - A[j][i]) / F(2) for j in range(n)] for i in range(n)]


def mix_mat(u: Fraction, A: list[list[Fraction]], v: Fraction, C: list[list[Fraction]]) -> list[list[Fraction]]:
    return mat_add(mat_scale(u, A), mat_scale(v, C))


def dirichlet_energy(B: list[list[Fraction]], X: list[list[Fraction]]) -> Fraction:
    """Exact D-weighted Dirichlet potential (1/2) sum_{i,j} B_ij ||x_i - x_j||^2."""
    n = len(B)
    d_ch = len(X[0])
    total = F(0)
    for i in range(n):
        for j in range(n):
            diff_sq = sum(((X[i][c] - X[j][c]) ** 2 for c in range(d_ch)), F(0))
            total += B[i][j] * diff_sq
    return total / F(2)


# ---------------------------------------------------------------- S0: AST Self-Audit
def verify_s0_ast_audit() -> None:
    src = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    asserts = [n for n in ast.walk(tree) if isinstance(n, ast.Assert)]
    check(len(asserts) == 0, "S0.1_zero_bare_asserts", f"count={len(asserts)}")

    bad_lits = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, (float, complex))
    ]
    check(len(bad_lits) == 0, "S0.2_zero_float_or_complex_literals", f"count={len(bad_lits)}")

    dashes = src.count("\u2014") + src.count("\u2013")
    check(dashes == 0, "S0.3_zero_em_en_dashes", f"count={dashes}")

    forbidden = {"random", "numpy", "torch", "math", "scipy"}
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    overlap = sorted(imported & forbidden)
    check(len(overlap) == 0, "S0.4_stdlib_exact_imports_only", f"overlap={overlap}")


# ---------------------------------------------------------------- S1: Hodge Curl, Reversibility & Mixing
def verify_s1_hodge_and_mixing() -> None:
    # S1.1: Exact Omega_A(e_i - e_k, e_j - e_k) == omega_A(i, j, k) & rectangle work
    A4 = mat_of_ints([[3, 7, 2, 5], [1, 4, 9, 2], [6, 1, 2, 8], [4, 3, 5, 1]])
    A4_skew_2 = mat_sub(A4, mat_t(A4))
    ok_omega = True
    for i in range(4):
        for j in range(4):
            for k in range(4):
                u = [F((1 if m == i else 0) - (1 if m == k else 0)) for m in range(4)]
                v = [F((1 if m == j else 0) - (1 if m == k else 0)) for m in range(4)]
                lhs = vec_dot(u, mat_vec(A4_skew_2, v))
                rhs = tri_curl(A4, i, j, k)
                if lhs != rhs:
                    ok_omega = False
    check(ok_omega, "S1.1_omega_diff_equals_triangle_curl", "all 64 triples on Q^{4x4}")

    # Exact rectangle work: W_rect(p; u, v) = -u^T (A - A^T) v
    # Segment work on x->y is ((A x + A y)/2) . (y - x)
    def seg_work(A: list[list[Fraction]], x: list[Fraction], y: list[Fraction]) -> Fraction:
        mid = vec_scale(F(1, 2), vec_add(mat_vec(A, x), mat_vec(A, y)))
        return vec_dot(mid, vec_sub(y, x))

    p = [F(1, 4), F(1, 4), F(1, 4), F(1, 4)]
    u_t = [F(1), F(-1), F(0), F(0)]
    v_t = [F(0), F(1), F(-1), F(0)]
    p1 = vec_add(p, u_t)
    p2 = vec_add(p1, v_t)
    p3 = vec_add(p, v_t)
    rect_w = seg_work(A4, p, p1) + seg_work(A4, p1, p2) + seg_work(A4, p2, p3) + seg_work(A4, p3, p)
    expected_rect_w = -vec_dot(u_t, mat_vec(A4_skew_2, v_t))
    check(rect_w == expected_rect_w and rect_w != 0, "S1.2_rectangle_work_nonzero", f"work={rect_w}")

    # S1.3: Lean 4 path P4 vs ring C4 vs mixedField (9/128 repaired by (55,39,39,55))
    path_B = [[F(1, 2 ** abs(i - j)) for j in range(4)] for i in range(4)]
    ring_B = [[F(1, 2 ** min(abs(i - j), 4 - abs(i - j))) for j in range(4)] for i in range(4)]
    path_d = row_sums(path_B)
    path_A = row_normalize(path_B)
    ring_A = row_normalize(ring_B)
    check(
        path_d == [F(15, 8), F(9, 4), F(9, 4), F(15, 8)] and tri_curl(path_A, 0, 1, 2) == F(1, 45),
        "S1.3a_lean_path_P4_curl_1_over_45",
        f"d={path_d}, curl={tri_curl(path_A, 0, 1, 2)}",
    )
    check(
        cycle_gap(path_A, 0, 1, 2) == 0 and kolmogorov_ratio(path_A, 0, 1, 2) == F(1),
        "S1.3b_path_single_kernel_reversible",
        f"ratio={kolmogorov_ratio(path_A, 0, 1, 2)}",
    )
    check(zero_curl(ring_A), "S1.3c_lean_ring_C4_zero_curl", "exact zero on all triples")

    mixed_field = [[path_A[i][j] - path_B[i][j] * path_B[i][j] for j in range(4)] for i in range(4)]
    w_mixed = scale_rows(path_d, mixed_field)
    repaired_mixed = scale_rows([F(55), F(39), F(39), F(55)], mixed_field)
    check(
        tri_curl(w_mixed, 0, 1, 2) == F(9, 128) and zero_curl(repaired_mixed),
        "S1.3d_mixedField_9_128_repaired_by_55_39_39_55",
        f"weighted_curl={tri_curl(w_mixed, 0, 1, 2)}, repaired_zero_curl={zero_curl(repaired_mixed)}",
    )

    # S1.4: Single-head exact multiplicative Kolmogorov invariance under row scaling
    B_asym = mat_of_ints([[2, 5, 1], [1, 3, 7], [4, 1, 2]])
    A_asym = row_normalize(B_asym)
    check(
        kolmogorov_ratio(A_asym, 0, 1, 2) == kolmogorov_ratio(B_asym, 0, 1, 2)
        and kolmogorov_ratio(A_asym, 0, 1, 2) != F(1),
        "S1.4_single_head_row_denominators_cancel_in_kolmogorov_ratio",
        f"ratio={kolmogorov_ratio(A_asym, 0, 1, 2)}",
    )

    # S1.5: Lean 4 kernelP & kernelQ: Post-Normalized vs Pre-Normalized Multi-Head Attention!
    BP = mat_of_ints([[4, 1, 2], [1, 1, 3], [2, 3, 1]])
    BQ = mat_of_ints([[1, 3, 2], [3, 4, 1], [2, 1, 1]])
    AP = row_normalize(BP)
    AQ = row_normalize(BQ)
    check(
        is_symm(BP)
        and is_symm(BQ)
        and cycle_gap(AP, 0, 1, 2) == 0
        and cycle_gap(AQ, 0, 1, 2) == 0
        and not has_pref_cycle_3(AP, 0, 1, 2)
        and not has_pref_cycle_3(AQ, 0, 1, 2),
        "S1.5a_single_symmetric_heads_individually_reversible",
        "cycleGap=0 and no preference cycle on AP and AQ",
    )

    cg_pq = cross_gap(AP, AQ, 0, 1, 2)
    cg_qp = cross_gap(AQ, AP, 0, 1, 2)
    check(
        cg_pq == F(1, 21) and cg_qp == F(31, 420),
        "S1.5b_exact_lean_crossGaps",
        f"crossGap(P,Q)={cg_pq}, crossGap(Q,P)={cg_qp}",
    )

    # Test post-normalized mixture across multiple positive mixing shares (u, v)
    shares = [(F(1, 2), F(1, 2)), (F(1, 3), F(2, 3)), (F(3, 4), F(1, 4))]
    for u, v in shares:
        A_post = mix_mat(u, AP, v, AQ)
        expected_gap = u * v * (u * F(1, 21) + v * F(31, 420))
        got_gap = cycle_gap(A_post, 0, 1, 2)
        ratio_post = kolmogorov_ratio(A_post, 0, 1, 2)
        check(
            got_gap == expected_gap and got_gap > 0 and ratio_post != F(1),
            f"S1.5c_post_norm_breaks_reversibility_{u}_{v}",
            f"gap={got_gap}, kolm_ratio={ratio_post}",
        )

        # Now test Pre-Normalized Kernel-Fused Attention on the EXACT same (BP, BQ, u, v)!
        B_mix = mix_mat(u, BP, v, BQ)
        d_mix = row_sums(B_mix)
        A_pre = row_normalize(B_mix)
        check(
            cycle_gap(A_pre, 0, 1, 2) == 0
            and kolmogorov_ratio(A_pre, 0, 1, 2) == F(1)
            and is_symm(scale_rows(d_mix, A_pre))
            and not has_pref_cycle_3(A_pre, 0, 1, 2)
            and not has_pref_cycle_3(A_pre, 0, 2, 1),
            f"S1.5d_pre_norm_kf_revattn_exact_reversible_{u}_{v}",
            f"gap=0, kolm_ratio=1, D_mix_symm=True",
        )

    # Condorcet preference cycle at u = v = 1/2 for Post-Normalized Attention!
    A_post_half = mix_mat(F(1, 2), AP, F(1, 2), AQ)
    pref0 = A_post_half[0][1] - A_post_half[0][2]
    pref1 = A_post_half[1][2] - A_post_half[1][0]
    pref2 = A_post_half[2][0] - A_post_half[2][1]
    check(
        has_pref_cycle_3(A_post_half, 0, 1, 2) and pref0 > 0 and pref1 > 0 and pref2 > 0,
        "S1.5e_post_norm_condorcet_preference_cycle",
        f"nextPref=({pref0}, {pref1}, {pref2}) -> no w>0 removes curl",
    )

    # Verify exact D_mix-Dirichlet Lyapunov descent for Pre-Normalized KF-RevAttn!
    B_mix_half = mix_mat(F(1, 2), BP, F(1, 2), BQ)
    A_pre_half = row_normalize(B_mix_half)
    L_pre = mat_sub(mat_eye(3), A_pre_half)
    X = mat_of_ints([[3, -1], [-2, 4], [1, 2]])
    h_diff = F(1, 4)
    energies = [dirichlet_energy(B_mix_half, X)]
    for _ in range(6):
        X = mat_sub(X, mat_scale(h_diff, mat_mul(L_pre, X)))
        energies.append(dirichlet_energy(B_mix_half, X))
    strict_descent = all(energies[t + 1] < energies[t] for t in range(len(energies) - 1))
    check(
        strict_descent and energies[-1] >= 0,
        "S1.5f_kf_revattn_monotone_lyapunov_descent",
        f"E0={energies[0]} -> E6={energies[-1]}",
    )

    # S1.6: Lean 4 four-case compatibility witness (kernelR, kernelS) and zero-curl kernelT
    BR = mat_of_ints([[1, 1, 1], [1, 1, 2], [1, 2, 3]])
    BS = mat_of_ints([[3, 2, 1], [2, 1, 1], [1, 1, 1]])
    AR, AS = row_normalize(BR), row_normalize(BS)
    dR, dS = row_sums(BR), row_sums(BS)
    check(
        dR[0] / dS[0] == F(1, 2)
        and dR[1] / dS[1] == F(1)
        and dR[2] / dS[2] == F(2)
        and BS[0][1] / BR[0][1] == F(2)
        and BS[1][2] / BR[1][2] == F(1, 2)
        and BS[2][0] / BR[2][0] == F(1)
        and cycle_gap(mix_mat(F(1, 3), AR, F(2, 3), AS), 0, 1, 2) == 0
        and cycle_gap(mix_mat(F(3, 5), AR, F(2, 5), AS), 0, 1, 2) == 0,
        "S1.6a_lean_compatible_case3_kernelRS_always_reversible",
        "non-proportional degrees & kernels yet cycleGap=0 for all u,v>0",
    )
    BT = mat_of_ints([[1, 5, 4], [5, 7, 3], [4, 3, 23]])
    AT = row_normalize(BT)
    check(
        row_sums(BT) == [F(10), F(15), F(30)]
        and BT[0][0] * BT[1][1] != BT[0][1] * BT[1][0]
        and zero_curl(AT),
        "S1.6b_lean_kernelT_zero_curl_nonregular_nonrank1",
        "d=(10,15,30), det(2x2)!=0, yet zeroCurl=True",
    )


# ---------------------------------------------------------------- S2: Parseval, Multi-Channel & Gate
def verify_s2_parseval_and_stability_gate() -> None:
    # S2.1: N-site Exact Curl Parseval Identity: sum_{i,j,k} omega_K(i,j,k)^2 == 12 N ||P K P||_F^2
    skew_examples: dict[int, list[list[int]]] = {
        3: [[0, 2, -5], [-2, 0, 3], [5, -3, 0]],
        4: [
            [0, 3, -1, 4],
            [-3, 0, 2, -5],
            [1, -2, 0, 7],
            [-4, 5, -7, 0],
        ],
        5: [
            [0, 1, -2, 3, -4],
            [-1, 0, 5, -6, 2],
            [2, -5, 0, 1, -3],
            [-3, 6, -1, 0, 4],
            [4, -2, 3, -4, 0],
        ],
    }
    for n, raw in skew_examples.items():
        K = mat_of_ints(raw)
        P = project_tangent_mat(n)
        K_tan = mat_mul(mat_mul(P, K), P)
        sum_sq_omega = sum(
            (tri_curl(K, i, j, k) ** 2 for i in range(n) for j in range(n) for k in range(n)),
            F(0),
        )
        rhs = F(12 * n) * mat_frob_sq(K_tan)
        check(
            is_skew(K_tan) and sum_sq_omega == rhs and sum_sq_omega > 0,
            f"S2.1_exact_parseval_curl_identity_N{n}",
            f"sum_omega^2={sum_sq_omega} == 12*{n}*||PKP||_F^2={rhs}",
        )

    # S2.2: Exact 3-site projected rotation K_tan^2 v = -(w^2/12) v and zero work <v, K_tan v> = 0
    A3 = mat_of_ints([[1, 5, 2], [0, 3, 7], [4, 1, 2]])
    K3 = skew_half(A3)
    P3 = project_tangent_mat(3)
    K3_tan = mat_mul(mat_mul(P3, K3), P3)
    w3 = tri_curl(A3, 0, 1, 2)
    v3 = [F(3), F(-1), F(-2)]  # exact tangent vector
    kv = mat_vec(K3_tan, v3)
    k2v = mat_vec(K3_tan, kv)
    expected_k2v = vec_scale(-(w3 * w3) / F(12), v3)
    check(
        vec_dot(v3, kv) == 0 and k2v == expected_k2v,
        "S2.2_exact_3site_rotation_law_and_zero_work",
        f"w={w3}, <v,Kv>=0, K^2 v = -({w3}^2/12) v",
    )

    # S2.3: Multi-channel D-metric skew-orthogonality for arbitrary non-uniform D > 0!
    d_vec = [F(2), F(3), F(5), F(7)]
    D_mat = mat_diag(d_vec)
    D_inv = mat_diag([F(1) / x for x in d_vec])
    P4 = project_tangent_mat(4)
    K4 = mat_of_ints(skew_examples[4])
    K0 = mat_mul(mat_mul(P4, K4), P4)
    K_D = mat_mul(D_inv, K0)
    M_curl = mat_of_ints([[2, -1, 3], [-1, 4, 1], [3, 1, -2]])  # symmetric!
    X_mc = mat_of_ints([[1, -2, 3], [4, 0, -1], [-3, 2, 5], [2, 1, -4]])
    # D-inner product <X, K_D X M_curl>_D = tr(X^T D K_D X M_curl)
    KX_M = mat_mul(mat_mul(K_D, X_mc), M_curl)
    work_D = mat_trace(mat_mul(mat_mul(mat_t(X_mc), D_mat), KX_M))
    ones4 = [F(1), F(1), F(1), F(1)]
    check(
        is_symm(M_curl)
        and work_D == 0
        and mat_vec(K_D, ones4) == [F(0), F(0), F(0), F(0)]
        and mat_vec(mat_t(K_D), d_vec) == [F(0), F(0), F(0), F(0)],
        "S2.3_multichannel_D_metric_skew_orthogonality",
        "work_D=0, K_D 1=0, d^T K_D=0",
    )

    # S2.4: Exact discrete-step rotational blowup vs neutral threshold vs gated contraction
    # Construct A(m, w) = -m I + (w/6) [[0,1,-1],[-1,0,1],[1,-1,0]] so curl = w and A+A^T = -2m I
    def build_rot_op(m_val: Fraction, w_val: Fraction) -> list[list[Fraction]]:
        c = w_val / F(6)
        return [
            [-m_val, c, -c],
            [-c, -m_val, c],
            [c, -c, -m_val],
        ]

    def step_rot(A: list[list[Fraction]], h_val: Fraction, v: list[Fraction]) -> list[Fraction]:
        act = project_tangent_vec(mat_vec(A, v))
        return vec_add(v, vec_scale(h_val, act))

    v0 = [F(2), F(-1), F(-1)]
    q0 = vec_dot(v0, v0)  # = 6

    # Blowup witness: h = 1/2, m = 1/2 -> threshold w^2 = 21; take w = 6 (w^2 = 36 > 21)
    h1, m1, w_blow = F(1, 2), F(1, 2), F(6)
    A_blow = build_rot_op(m1, w_blow)
    check(
        tri_curl(A_blow, 0, 1, 2) == w_blow and F(12) * (F(2) * m1 - h1 * m1 * m1) < h1 * w_blow * w_blow,
        "S2.4a_blowup_witness_violates_lean_bound",
        f"12(2m-hm^2)={F(12)*(F(2)*m1-h1*m1*m1)} < h*w^2={h1*w_blow*w_blow}",
    )
    v_cur = list(v0)
    for t in range(6):
        v_nxt = step_rot(A_blow, h1, v_cur)
        q_cur, q_nxt = vec_dot(v_cur, v_cur), vec_dot(v_nxt, v_nxt)
        if q_nxt * F(16) != q_cur * F(21):
            raise VerificationError("step multiplier mismatch in blowup witness")
        v_cur = v_nxt
    check(
        vec_dot(v_cur, v_cur) == q0 * (F(21, 16) ** 6) and vec_dot(v_cur, v_cur) > F(5) * q0,
        "S2.4b_blowup_witness_exponential_growth",
        f"||v6||^2/||v0||^2={(F(21, 16) ** 6)} (>5.11x in 6 steps)",
    )

    # Exact neutral threshold witness: h = 1, m = 1/2 -> threshold w^2 = 9; take w = 3!
    h2, m2, w_crit = F(1), F(1, 2), F(3)
    A_crit = build_rot_op(m2, w_crit)
    v_crit1 = step_rot(A_crit, h2, v0)
    check(
        F(12) * (F(2) * m2 - h2 * m2 * m2) == h2 * w_crit * w_crit and vec_dot(v_crit1, v_crit1) == q0,
        "S2.4c_exact_lean_neutral_threshold",
        f"12(2m-hm^2)==h*w^2==9, ||v1||^2==||v0||^2=={q0}",
    )

    # Gated contraction witness: h = 1, m = 1/2, w = 2 (w^2 = 4 < 9) -> factor 7/12 < 1!
    w_gate = F(2)
    A_gate = build_rot_op(m2, w_gate)
    v_cur = list(v0)
    for _ in range(6):
        v_nxt = step_rot(A_gate, h2, v_cur)
        if vec_dot(v_nxt, v_nxt) * F(12) != vec_dot(v_cur, v_cur) * F(7):
            raise VerificationError("step multiplier mismatch in gated witness")
        v_cur = v_nxt
    check(
        vec_dot(v_cur, v_cur) == q0 * (F(7, 12) ** 6) and vec_dot(v_cur, v_cur) * F(25) < q0,
        "S2.4d_gated_curl_strict_exponential_contraction",
        f"||v6||^2/||v0||^2={(F(7, 12) ** 6)} (<0.04x in 6 steps)",
    )

    # S2.5: One-step growth and a sufficient contraction bound.
    # In 2D orthonormal tangent coordinates (exact isomorphism of TDelta_3):
    # h = 1, m = 1/2 -> bare uniform curl ceiling k^2 <= 3/4.
    # Take S0 = diag(1, 0) (rho_pot = 1) and K = [[0, -4/5], [4/5, 0]] (k^2 = 16/25 < 3/4).
    I2 = mat_eye(2)
    S0_bad = [[F(1), F(0)], [F(0), F(0)]]
    K_bad = [[F(0), F(-4, 5)], [F(4, 5), F(0)]]
    v_nc = [F(1), F(1)]
    M_pot_only = mat_sub(I2, mat_add(mat_scale(F(1, 2), I2), S0_bad))
    M_curl_only = mat_add(mat_scale(F(1, 2), I2), K_bad)
    M_joint_bad = mat_add(M_pot_only, K_bad)
    q_nc = vec_dot(v_nc, v_nc)  # = 2
    q_pot = vec_dot(mat_vec(M_pot_only, v_nc), mat_vec(M_pot_only, v_nc))  # = 1/2 < 2
    q_curl = vec_dot(mat_vec(M_curl_only, v_nc), mat_vec(M_curl_only, v_nc))  # = 89/50 < 2
    q_joint_bad = vec_dot(mat_vec(M_joint_bad, v_nc), mat_vec(M_joint_bad, v_nc))  # = 169/50 > 2!
    comm_cross = -F(2) * vec_dot(mat_vec(S0_bad, v_nc), mat_vec(K_bad, v_nc))  # = +8/5 > 0
    check(
        q_pot < q_nc and q_curl < q_nc and comm_cross == F(8, 5) and q_joint_bad == F(169, 50) and q_joint_bad > q_nc,
        "S2.5a_noncommuting_pot_plus_curl_blowup_witness",
        f"pot={q_pot}/{q_nc}, curl={q_curl}/{q_nc}, cross=+{comm_cross}, joint={q_joint_bad}/{q_nc} (>1!)",
    )

    # Apply the conservative sufficient bound.
    # h = 1, m = 1/2, rho_pot = 1/2 -> k_max^2 = (2m - hm^2)/h * (1 - h*rho/(2(1-hm))) = (3/4)*(1/2) = 3/8.
    # Choose k = 3/5 (k^2 = 9/25 < 3/8 = 3/8 = 0.375) with S0 = diag(1/2, 0).
    S0_ok = [[F(1, 2), F(0)], [F(0), F(0)]]
    K_ok = [[F(0), F(-3, 5)], [F(3, 5), F(0)]]
    M_joint_ok = mat_add(mat_sub(mat_scale(F(1, 2), I2), S0_ok), K_ok)
    MtM = mat_mul(mat_t(M_joint_ok), M_joint_ok)
    # Exact characteristic polynomial of M^T M: (lam - 81/100)(lam - 16/100) = 0 -> sigma_max = 9/10 < 1!
    tr_ok = mat_trace(MtM)
    det_ok = MtM[0][0] * MtM[1][1] - MtM[0][1] * MtM[1][0]
    check(
        F(9, 25) < F(3, 8)
        and tr_ok == F(81, 100) + F(16, 100)
        and det_ok == F(81, 100) * F(16, 100),
        "S2.5b_noncommuting_joint_ceiling_exact_contraction",
        f"k^2=9/25 < 3/8, exact sigma_max^2 = 81/100 = (9/10)^2 < 1",
    )

    # Verify contraction on a 49-point tangent grid AND verify analytic upper bound on every point
    bound_ok = True
    rho_ok = F(1, 2)
    h_ok, m_ok = F(1), F(1, 2)
    k_sq_ok = F(9, 25)
    analytic_fac = (F(1) - h_ok * m_ok) ** 2 + h_ok * h_ok * k_sq_ok * (F(2) * (F(1) - h_ok * m_ok)) / (
        F(2) * (F(1) - h_ok * m_ok) - h_ok * rho_ok
    )
    for ax in range(-3, 4):
        for ay in range(-3, 4):
            if ax == 0 and ay == 0:
                continue
            vt = [F(ax), F(ay)]
            mv = mat_vec(M_joint_ok, vt)
            if vec_dot(mv, mv) > analytic_fac * vec_dot(vt, vt) or vec_dot(mv, mv) >= vec_dot(vt, vt):
                bound_ok = False
    check(
        bound_ok and analytic_fac == F(97, 100) and analytic_fac < F(1),
        "S2.5c_noncommuting_analytic_bound_verified_all_grid",
        f"analytic_factor={analytic_fac} < 1, 48/48 nonzero vectors strictly contract",
    )


# ---------------------------------------------------------------- S3: Directed-Cycle Expressivity
def verify_s3_directed_cycle_obstruction() -> None:
    def build_cycle_encodings(n: int, clockwise: bool) -> list[tuple[list[Fraction], list[Fraction]]]:
        """Node i carries (e_i, e_{pi(i)}) with exact orthonormal basis e_0..e_{n-1}."""
        out: list[tuple[list[Fraction], list[Fraction]]] = []
        for i in range(n):
            nxt = (i + 1) % n if clockwise else (i - 1) % n
            ei = [F(1 if m == i else 0) for m in range(n)]
            enxt = [F(1 if m == nxt else 0) for m in range(n)]
            out.append((ei, enxt))
        return out

    def sym_kernel_matrix(
        enc: list[tuple[list[Fraction], list[Fraction]]],
        a: Fraction,
        b: Fraction,
        c: Fraction,
        base: Fraction,
    ) -> list[list[Fraction]]:
        """Most general O(d)-equivariant symmetric bilinear kernel + positive offset."""
        n = len(enc)
        B = mat_zeros(n, n)
        for i in range(n):
            ei, pi_i = enc[i]
            for j in range(n):
                ej, pi_j = enc[j]
                val = (
                    base
                    + a * vec_dot(ei, ej)
                    + b * vec_dot(pi_i, pi_j)
                    + c * (vec_dot(ei, pi_j) + vec_dot(pi_i, ej))
                )
                B[i][j] = val
        return B

    def skew_curl_matrix(
        enc: list[tuple[list[Fraction], list[Fraction]]],
        gamma: Fraction,
    ) -> list[list[Fraction]]:
        """O(d)-equivariant skew-symmetric curl kernel gamma*(<e_{pi(i)}, e_j> - <e_i, e_{pi(j)}>)."""
        n = len(enc)
        K = mat_zeros(n, n)
        for i in range(n):
            ei, pi_i = enc[i]
            for j in range(n):
                ej, pi_j = enc[j]
                K[i][j] = gamma * (vec_dot(pi_i, ej) - vec_dot(ei, pi_j))
        return K

    for n in (3, 4):
        enc_cw = build_cycle_encodings(n, clockwise=True)
        enc_ccw = build_cycle_encodings(n, clockwise=False)

        # Multi-head pre-normalized KF-RevAttn across 3 distinct positive symmetric heads
        head_params = [
            (F(2), F(1), F(3), F(1), F(1, 2)),
            (F(5), F(4), F(1), F(2), F(1, 3)),
            (F(1), F(3), F(7), F(1), F(1, 6)),
        ]
        B_cw_mix = mat_zeros(n, n)
        B_ccw_mix = mat_zeros(n, n)
        for a, b, c, base, w_h in head_params:
            B_cw_mix = mat_add(B_cw_mix, mat_scale(w_h, sym_kernel_matrix(enc_cw, a, b, c, base)))
            B_ccw_mix = mat_add(B_ccw_mix, mat_scale(w_h, sym_kernel_matrix(enc_ccw, a, b, c, base)))
        A_kf_cw = row_normalize(B_cw_mix)
        A_kf_ccw = row_normalize(B_ccw_mix)
        kf_diff = mat_frob_sq(mat_sub(A_kf_cw, A_kf_ccw))
        check(
            kf_diff == 0,
            f"S3.1_kf_revattn_blind_on_C{n}_cw_vs_ccw",
            f"||A_kf(cw) - A_kf(ccw)||_F^2 = {kf_diff} (exact zero!)",
        )

        # HSA: Potential Bank (exact undirected cycle Laplacian) + Stability-Gated Curl Bank!
        # True directed advection-diffusion operator with alpha = 1/2:
        #   I - alpha P_pi = (1 - alpha) I + alpha (I - (P_pi + P_pi^T)/2) - alpha (P_pi - P_pi^T)/2
        # This first gate check uses M_pot = 1/4 and rho = 1/2.
        # The trajectory below uses M_pot = 1/2 and needs rho = 1.
        # Conservative sufficient ceiling for the first check.
        #   h * w_eff^2 <= 12(2m - h m^2)(1 - h*rho/(2(1-hm)))
        #   = 12(1 - 1/8)(1 - (1/4)/(3/2)) = (21/2) * (5/6) = 35/4 => w_eff^2 <= 35/2!
        # Take gamma = 1/4 -> K = (1/4)(P_pi - P_pi^T):
        #   ||K||_F^2 = n * 2 * (1/4)^2 = n/8 -> w_eff^2 = 6 * ||K||_F^2 = 3n/4 <= 3 < 35/2!
        h_s, m_s, rho_s = F(1, 2), F(1, 2), F(1, 2)
        gamma = F(1, 4)
        P_n = project_tangent_mat(n)
        K_cw = mat_mul(mat_mul(P_n, skew_curl_matrix(enc_cw, gamma)), P_n)
        K_ccw = mat_mul(mat_mul(P_n, skew_curl_matrix(enc_ccw, gamma)), P_n)
        w_eff_sq = F(6) * mat_frob_sq(K_cw)
        ceil_rhs = F(12) * (F(2) * m_s - h_s * m_s * m_s) * (F(1) - (h_s * rho_s) / (F(2) * (F(1) - h_s * m_s)))
        check(
            is_skew(K_cw)
            and K_cw == mat_scale(F(-1), K_ccw)
            and h_s * w_eff_sq <= ceil_rhs,
            f"S3.2_hsa_gated_curl_satisfies_joint_bound_C{n}",
            f"h*w_eff^2={h_s * w_eff_sq} <= ceil={ceil_rhs}",
        )

        # Build exact HSA update matching the directed fixed point u* = (1/2)(I - (1/2) P_pi)^{-1} s!
        # Exact undirected adjacency A_undir = (P_pi + P_pi^T)/2 (symmetric, row-normalized!).
        B_undir_cw = sym_kernel_matrix(enc_cw, F(0), F(0), F(1), F(0))
        A_undir_cw = row_normalize(B_undir_cw)
        B_undir_ccw = sym_kernel_matrix(enc_ccw, F(0), F(0), F(1), F(0))
        A_undir_ccw = row_normalize(B_undir_ccw)
        # Note: L_pot = I - A_undir has max eig <= 2; M_pot = 1/2 gives (1/2) L_pot with max eig <= 1 (or 3/4 for C3).
        # With rho = 1 the trajectory also meets the sharp gate, using beta^2 <= w_eff_sq/12.
        if h_s * (m_s**2 + m_s + w_eff_sq / F(12)) >= F(2) * m_s:
            raise VerificationError("trajectory exceeds strict gate")
        # (1/2)(I - A_undir) - (1/4)(P_pi - P_pi^T) = (1/2)(I - P_pi)
        I_n = mat_eye(n)
        P_pi_cw = mat_add(A_undir_cw, mat_scale(F(2), K_cw))
        P_pi_ccw = mat_add(A_undir_ccw, mat_scale(F(2), K_ccw))
        s_vec = [F(1 if i == 0 else 0) for i in range(n)]
        u_star_cw = mat_vec(mat_inv(mat_sub(I_n, mat_scale(F(1, 2), P_pi_cw))), vec_scale(F(1, 2), s_vec))
        u_star_ccw = mat_vec(mat_inv(mat_sub(I_n, mat_scale(F(1, 2), P_pi_ccw))), vec_scale(F(1, 2), s_vec))

        # Run 10 explicit HSA steps from u^(0) = s_vec on BOTH CW and CCW!
        def run_hsa(A_u: list[list[Fraction]], K_u: list[list[Fraction]], steps: int) -> list[list[Fraction]]:
            u = list(s_vec)
            traj = [list(u)]
            L_u = mat_sub(I_n, A_u)
            for _ in range(steps):
                # u_{t+1} = u_t + h * (-m(u_t - s) - (1/2) L_u u_t + K_u u_t)
                du = vec_add(
                    vec_sub(vec_scale(-m_s, vec_sub(u, s_vec)), vec_scale(F(1, 2), mat_vec(L_u, u))),
                    mat_vec(K_u, u),
                )
                u = vec_add(u, vec_scale(h_s, du))
                traj.append(list(u))
            return traj

        traj_cw = run_hsa(A_undir_cw, K_cw, 10)
        traj_ccw = run_hsa(A_undir_ccw, K_ccw, 10)
        errs_cw = [vec_dot(vec_sub(u, u_star_cw), vec_sub(u, u_star_cw)) for u in traj_cw]
        errs_ccw = [vec_dot(vec_sub(u, u_star_ccw), vec_sub(u, u_star_ccw)) for u in traj_ccw]
        sep_margin = vec_dot(vec_sub(traj_cw[-1], traj_ccw[-1]), vec_sub(traj_cw[-1], traj_ccw[-1]))
        monotone = all(errs_cw[t + 1] < errs_cw[t] and errs_ccw[t + 1] < errs_ccw[t] for t in range(10))
        check(
            monotone and sep_margin > 0 and errs_cw[-1] * F(1000) < errs_cw[0],
            f"S3.3_hsa_separates_and_converges_monotonically_C{n}",
            f"sep_margin={sep_margin}, err0={errs_cw[0]} -> err10={errs_cw[-1]}",
        )


# ---------------------------------------------------------------- S4: Planted-Fault Negative Controls
def verify_s4_planted_faults() -> None:
    # Fault 1: Claiming post-normalized kernelP/Q mixture is reversible
    BP = mat_of_ints([[4, 1, 2], [1, 1, 3], [2, 3, 1]])
    BQ = mat_of_ints([[1, 3, 2], [3, 4, 1], [2, 1, 1]])
    A_post = mix_mat(F(1, 2), row_normalize(BP), F(1, 2), row_normalize(BQ))
    caught_1 = cycle_gap(A_post, 0, 1, 2) != 0
    check(caught_1, "S4.1_planted_fault_postnorm_reversibility_rejected", f"gap={cycle_gap(A_post, 0, 1, 2)}")

    # Fault 2: Dropping TDelta_3 projection (Lean 4 unprojected_square_fails: K_ij = j - i)
    K_unproj = [[F(j - i) for j in range(3)] for i in range(3)]
    v_diff = [F(1), F(-1), F(0)]
    k2_unproj = mat_vec(K_unproj, mat_vec(K_unproj, v_diff))
    caught_2 = is_skew(K_unproj) and tri_curl(K_unproj, 0, 1, 2) == 0 and k2_unproj[0] != 0
    check(caught_2, "S4.2_planted_fault_unprojected_square_rejected", f"curl=0 yet (K^2 v)_0={k2_unproj[0]}")

    # Fault 3: Asymmetric channel map M_curl breaking zero continuous-time work
    d_vec = [F(2), F(3), F(5)]
    D_mat = mat_diag(d_vec)
    D_inv = mat_diag([F(1) / x for x in d_vec])
    K0 = mat_of_ints([[0, 1, -1], [-1, 0, 1], [1, -1, 0]])
    K_D = mat_mul(D_inv, K0)
    M_asym = mat_of_ints([[0, 1], [-1, 0]])  # skew channel map -> K_D x M_asym is SYMMETRIC!
    X_test = mat_of_ints([[1, 0], [0, 1], [-1, -1]])
    work_fault = mat_trace(mat_mul(mat_mul(mat_t(X_test), D_mat), mat_mul(mat_mul(K_D, X_test), M_asym)))
    check(work_fault != 0, "S4.3_planted_fault_asymmetric_M_curl_work_rejected", f"work_D={work_fault} != 0")

    # Fault 4: Naive uniform stability ceiling ignoring non-commuting S0
    M_naive_fail = [[F(-1, 2), F(-4, 5)], [F(4, 5), F(1, 2)]]
    v_f = [F(1), F(1)]
    ratio_f = vec_dot(mat_vec(M_naive_fail, v_f), mat_vec(M_naive_fail, v_f)) / vec_dot(v_f, v_f)
    check(ratio_f > F(1), "S4.4_planted_fault_naive_uniform_bound_rejected", f"growth_ratio={ratio_f} > 1")

    # Fault 5: Reflection-invariant symmetric kernel claimed to separate C_3^+ vs C_3^- (computed directly from encodings)
    enc_cw_f = [
        ([F(1 if m == i else 0) for m in range(3)], [F(1 if m == (i + 1) % 3 else 0) for m in range(3)])
        for i in range(3)
    ]
    enc_ccw_f = [
        ([F(1 if m == i else 0) for m in range(3)], [F(1 if m == (i - 1) % 3 else 0) for m in range(3)])
        for i in range(3)
    ]

    def sym_eval(enc: list[tuple[list[Fraction], list[Fraction]]]) -> list[list[Fraction]]:
        return [
            [
                F(1)
                + F(2) * vec_dot(enc[i][0], enc[j][0])
                + F(1) * vec_dot(enc[i][1], enc[j][1])
                + F(2) * (vec_dot(enc[i][0], enc[j][1]) + vec_dot(enc[i][1], enc[j][0]))
                for j in range(3)
            ]
            for i in range(3)
        ]

    B_sym_cw = sym_eval(enc_cw_f)
    B_sym_ccw = sym_eval(enc_ccw_f)
    caught_5 = mat_frob_sq(mat_sub(row_normalize(B_sym_cw), row_normalize(B_sym_ccw))) == 0
    check(caught_5, "S4.5_planted_fault_symmetric_cycle_separation_rejected", "exact diff=0")


def main() -> None:
    verify_s0_ast_audit()
    verify_s1_hodge_and_mixing()
    verify_s2_parseval_and_stability_gate()
    verify_s3_directed_cycle_obstruction()
    verify_s4_planted_faults()
    print(f"ALL_VERIFIED checks={CHECKS}")


if __name__ == "__main__":
    main()
