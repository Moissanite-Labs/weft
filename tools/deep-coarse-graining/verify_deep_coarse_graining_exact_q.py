"""Exact-Q R4 Verifier for Deep Discrete Coarse-Graining.

Pure stdlib (fractions.Fraction, int, sys). Zero floats, zero bare asserts.
Deterministic bit-identical output across -I -B, -I -O -B, -I -B -W error.
"""

from fractions import Fraction
import sys

F = Fraction

TOTAL_CHECKS = 0
FAILED_CHECKS = []
PLANTED_FAULTS_CAUGHT = 0
PLANTED_FAULTS_TOTAL = 0


def check(cond, msg):
    global TOTAL_CHECKS
    TOTAL_CHECKS += 1
    if not cond:
        FAILED_CHECKS.append(msg)


def catch_planted_fault(fault_detected, msg):
    global PLANTED_FAULTS_CAUGHT, PLANTED_FAULTS_TOTAL
    PLANTED_FAULTS_TOTAL += 1
    if fault_detected:
        PLANTED_FAULTS_CAUGHT += 1
    else:
        FAILED_CHECKS.append("MISSED_PLANTED_FAULT: " + msg)


# Exact-Q Linear Algebra Primitives


def matmul(A, B):
    n = len(A)
    k = len(B)
    m = len(B[0])
    return [[sum((A[i][r] * B[r][j] for r in range(k)), F(0)) for j in range(m)] for i in range(n)]


def matadd(A, B):
    return [[A[i][j] + B[i][j] for j in range(len(A[0]))] for i in range(len(A))]


def matsub(A, B):
    return [[A[i][j] - B[i][j] for j in range(len(A[0]))] for i in range(len(A))]


def matscale(c, A):
    return [[c * A[i][j] for j in range(len(A[0]))] for i in range(len(A))]


def transpose(A):
    return [[A[i][j] for i in range(len(A))] for j in range(len(A[0]))]


def eye(n):
    return [[F(1 if i == j else 0) for j in range(n)] for i in range(n)]


def matpow(A, t):
    res = eye(len(A))
    for _ in range(t):
        res = matmul(res, A)
    return res


def trace(A):
    return sum((A[i][i] for i in range(len(A))), F(0))


def is_zero_mat(A):
    return all(x == 0 for row in A for x in row)


def matinv(A):
    n = len(A)
    M = [row[:] + [F(1 if i == j else 0) for j in range(n)] for i, row in enumerate(A)]
    for col in range(n):
        piv = None
        for r in range(col, n):
            if M[r][col] != 0:
                piv = r
                break
        if piv is None:
            raise ValueError("Singular matrix in matinv")
        if piv != col:
            M[col], M[piv] = M[piv], M[col]
        div = M[col][col]
        M[col] = [x / div for x in M[col]]
        for r in range(n):
            if r != col and M[r][col] != 0:
                fac = M[r][col]
                M[r] = [M[r][c] - fac * M[col][c] for c in range(2 * n)]
    return [row[n:] for row in M]


def matdet(A):
    n = len(A)
    M = [row[:] for row in A]
    det = F(1)
    for col in range(n):
        piv = None
        for r in range(col, n):
            if M[r][col] != 0:
                piv = r
                break
        if piv is None:
            return F(0)
        if piv != col:
            M[col], M[piv] = M[piv], M[col]
            det = -det
        pv = M[col][col]
        det *= pv
        for r in range(col + 1, n):
            if M[r][col] != 0:
                fac = M[r][col] / pv
                for c in range(col, n):
                    M[r][c] -= fac * M[col][c]
    return det


def stationary(P):
    n = len(P)
    A = [[P[j][i] - (F(1) if i == j else F(0)) for j in range(n)] for i in range(n)]
    A[-1] = [F(1)] * n
    b = [F(0)] * (n - 1) + [F(1)]
    invA = matinv(A)
    return [sum((invA[i][j] * b[j] for j in range(n)), F(0)) for i in range(n)]


def check_markov_stationary(P, pi, label):
    n = len(P)
    check(len(pi) == n and all(x > 0 for x in pi) and sum(pi, F(0)) == 1, f"{label}: pi invalid")
    for i in range(n):
        check(all(x >= 0 for x in P[i]) and sum(P[i], F(0)) == 1, f"{label}: row {i} not stochastic")
    for j in range(n):
        check(sum((pi[i] * P[i][j] for i in range(n)), F(0)) == pi[j], f"{label}: pi not stationary at {j}")


def is_reversible(P, pi):
    n = len(P)
    for i in range(n):
        for j in range(n):
            if pi[i] * P[i][j] != pi[j] * P[j][i]:
                return False
    return True


def adjoint_pi(M, pi):
    n = len(M)
    return [[pi[j] * M[j][i] / pi[i] for j in range(n)] for i in range(n)]


def hs_inner(X, Y, pi):
    n = len(X)
    return sum((pi[i] * X[i][j] * Y[i][j] / pi[j] for i in range(n) for j in range(n)), F(0))


def hs_rect_sq(M, pi_row, pi_col):
    return sum(
        (pi_row[i] * M[i][j] * M[i][j] / pi_col[j] for i in range(len(M)) for j in range(len(M[0]))),
        F(0),
    )


def log2_exact_pow2(q):
    """Exact base-2 log for q = 2^k (k in Z), raising ValueError otherwise."""
    if q <= 0:
        raise ValueError("Non-positive rational in log2_exact_pow2")
    num, den = q.numerator, q.denominator
    if num == 1 and (den & (den - 1)) == 0:
        return F(-(den.bit_length() - 1))
    if den == 1 and (num & (num - 1)) == 0:
        return F(num.bit_length() - 1)
    raise ValueError("Not a power of 2")


def entropy_bits_dyadic(probs):
    total = F(0)
    for p in probs:
        if p > 0:
            total -= p * log2_exact_pow2(p)
    return total


# Coarse-Graining Operators


def build_partition_ops(P, pi, blocks):
    n = len(P)
    m = len(blocks)
    U = [[F(1 if j in blocks[a] else 0) for j in range(n)] for a in range(m)]
    S = transpose(U)
    pi_bar = [sum((pi[j] for j in blocks[a]), F(0)) for a in range(m)]
    R = [[(pi[j] / pi_bar[a]) if j in blocks[a] else F(0) for j in range(n)] for a in range(m)]
    Pi_Q = matmul(S, R)
    Pi_perp = matsub(eye(n), Pi_Q)
    P_bar = matmul(R, matmul(P, S))
    return U, S, R, pi_bar, Pi_Q, Pi_perp, P_bar


def chi2_and_pinsker(P, pi, blocks):
    n = len(P)
    m = len(blocks)
    pi_bar = [sum((pi[i] for i in blk), F(0)) for blk in blocks]
    PS = [[sum((P[i][j] for j in blocks[b]), F(0)) for b in range(m)] for i in range(n)]
    P_bar = [[sum((pi[i] * PS[i][b] for i in blocks[a]), F(0)) / pi_bar[a] for b in range(m)] for a in range(m)]
    chi2 = F(0)
    l1_sq_avg = F(0)
    l1_avg = F(0)
    for a in range(m):
        for i in blocks[a]:
            diff_l1 = sum((abs(PS[i][b] - P_bar[a][b]) for b in range(m)), F(0))
            l1_avg += pi[i] * diff_l1
            l1_sq_avg += pi[i] * diff_l1 * diff_l1
            for b in range(m):
                d = PS[i][b] - P_bar[a][b]
                if d != 0:
                    chi2 += pi[i] * d * d / P_bar[a][b]
    return chi2, F(1, 2) * l1_sq_avg, F(1, 2) * l1_avg * l1_avg


def S1_intrinsic(P, pi, bidirectional=True):
    n = len(P)
    P_star = adjoint_pi(P, pi)
    sig_map = {}
    for i in range(n):
        sig = (tuple(P[i]), tuple(P_star[i])) if bidirectional else tuple(P[i])
        sig_map.setdefault(sig, []).append(i)
    blocks = sorted(sorted(v) for v in sig_map.values())
    _, _, _, pi_bar, _, _, P_bar = build_partition_ops(P, pi, blocks)
    return P_bar, pi_bar, blocks


def S_iter(P, pi, bidirectional=True):
    cur_P, cur_pi = P, pi
    iters = 0
    while True:
        nxt_P, nxt_pi, _ = S1_intrinsic(cur_P, cur_pi, bidirectional=bidirectional)
        if len(nxt_P) == len(cur_P):
            return cur_P, cur_pi, iters
        cur_P, cur_pi = nxt_P, nxt_pi
        iters += 1


def find_det_boundary(P):
    n = len(P)
    det_next = {}
    B = set()
    for i in range(n):
        nz = [j for j in range(n) if P[i][j] > 0]
        if len(nz) == 1:
            det_next[i] = nz[0]
        else:
            B.add(i)
    rem = set(range(n)) - B
    visited = set()
    for s in sorted(rem):
        if s in visited:
            continue
        path = []
        pos = {}
        cur = s
        while cur in rem and cur not in visited:
            if cur in pos:
                B.add(min(path[pos[cur]:]))
                break
            pos[cur] = len(path)
            path.append(cur)
            cur = det_next[cur]
        visited.update(path)
    return sorted(B), sorted(set(range(n)) - B), det_next


def T_det_schur(P, pi):
    B_list, I_list, _ = find_det_boundary(P)
    if not I_list:
        return P, pi, B_list, F(1)
    P_BB = [[P[i][j] for j in B_list] for i in B_list]
    P_BI = [[P[i][j] for j in I_list] for i in B_list]
    P_IB = [[P[i][j] for j in B_list] for i in I_list]
    P_II = [[P[i][j] for j in I_list] for i in I_list]
    ni = len(I_list)
    inv_term = matinv(matsub(eye(ni), P_II))
    P_B = matadd(P_BB, matmul(P_BI, matmul(inv_term, P_IB)))
    pi_sum = sum((pi[b] for b in B_list), F(0))
    pi_B = [pi[b] / pi_sum for b in B_list]
    return P_B, pi_B, B_list, F(1) / pi_sum


def T_det_nilpotent(P, pi):
    B_list, I_list, det_next = find_det_boundary(P)
    if not I_list:
        return P, pi, B_list, F(1)
    n = len(P)
    B_set = set(B_list)
    B_pos = {b: idx for idx, b in enumerate(B_list)}
    exit_of = {}
    for i in range(n):
        cur = i
        while cur not in B_set:
            cur = det_next[cur]
        exit_of[i] = cur
    m = len(B_list)
    P_B = [[F(0)] * m for _ in range(m)]
    for r, b in enumerate(B_list):
        for j in range(n):
            if P[b][j] > 0:
                P_B[r][B_pos[exit_of[j]]] += P[b][j]
    pi_sum = sum((pi[b] for b in B_list), F(0))
    pi_B = [pi[b] / pi_sum for b in B_list]
    return P_B, pi_B, B_list, F(1) / pi_sum


# Part 1: Hodge-Lumpability Calculus & Renewal Identity


def verify_hodge_case(name, P, pi, blocks, exp_A2, exp_B2, exp_trE2, exp_E2_zero, exp_E3_zero):
    check_markov_stationary(P, pi, f"{name}")
    _, S, R, pi_bar, Pi_Q, Pi_perp, P_bar = build_partition_ops(P, pi, blocks)
    m = len(blocks)
    check(matmul(R, S) == eye(m), f"{name}: R S != I")
    check(matmul(Pi_Q, Pi_Q) == Pi_Q, f"{name}: Pi_Q not idempotent")
    check(adjoint_pi(Pi_Q, pi) == Pi_Q, f"{name}: Pi_Q not self-adjoint")
    check_markov_stationary(P_bar, pi_bar, f"{name}:P_bar")

    P_star = adjoint_pi(P, pi)
    P_rev = matscale(F(1, 2), matadd(P, P_star))
    P_curl = matscale(F(1, 2), matsub(P, P_star))
    check(adjoint_pi(P_rev, pi) == P_rev, f"{name}: P_rev not self-adjoint")
    check(adjoint_pi(P_curl, pi) == matscale(F(-1), P_curl), f"{name}: P_curl not skew-adjoint")
    # 1-step quotient commutes with adjoint: (P_bar)^* == R P^* S
    check(adjoint_pi(P_bar, pi_bar) == matmul(R, matmul(P_star, S)), f"{name}: P_bar^* != R P^* S")

    A = matmul(Pi_perp, matmul(P_rev, Pi_Q))
    B = matmul(Pi_perp, matmul(P_curl, Pi_Q))
    A_star = adjoint_pi(A, pi)
    B_star = adjoint_pi(B, pi)
    L_fwd = matmul(Pi_perp, matmul(P, S))
    L_bwd = matmul(R, matmul(P, Pi_perp))

    E2 = matsub(matmul(R, matmul(matpow(P, 2), S)), matpow(P_bar, 2))
    check(E2 == matmul(L_bwd, L_fwd), f"{name}: E2 != L_bwd L_fwd")

    SE2R = matmul(S, matmul(E2, R))
    hodge_rhs = matadd(
        matsub(matmul(A_star, A), matmul(B_star, B)),
        matsub(matmul(A_star, B), matmul(B_star, A)),
    )
    check(SE2R == hodge_rhs, f"{name}: Hodge E2 identity failed")

    nA2 = hs_inner(A, A, pi)
    nB2 = hs_inner(B, B, pi)
    ipAB = hs_inner(A, B, pi)
    nLf2 = hs_rect_sq(L_fwd, pi, pi_bar)
    nLb2 = hs_rect_sq(L_bwd, pi_bar, pi)
    nE2_2 = hs_rect_sq(E2, pi_bar, pi_bar)

    check(nA2 == exp_A2, f"{name}: ||A||^2={nA2} != {exp_A2}")
    check(nB2 == exp_B2, f"{name}: ||B||^2={nB2} != {exp_B2}")
    check(trace(E2) == nA2 - nB2 and trace(E2) == exp_trE2, f"{name}: Hodge trace law failed")
    check(nLf2 == nA2 + nB2 + 2 * ipAB, f"{name}: ||Lf||^2 expansion failed")
    check(nLb2 == nA2 + nB2 - 2 * ipAB, f"{name}: ||Lb||^2 expansion failed")
    check(nLf2 + nLb2 == 2 * (nA2 + nB2), f"{name}: Hodge parallelogram failed")
    check(nLf2 - nLb2 == 4 * ipAB, f"{name}: Forward-backward asymmetry failed")
    check(nLb2 * nLf2 == (nA2 + nB2) ** 2 - 4 * ipAB * ipAB, f"{name}: Product identity failed")
    check(nE2_2 <= nLb2 * nLf2, f"{name}: ||E2||^2 product bound failed")
    check(is_zero_mat(E2) == exp_E2_zero, f"{name}: E2 zero status mismatch")

    P_pp = matmul(Pi_perp, matmul(P, Pi_perp))
    for t in range(2, 6):
        Et = matsub(matmul(R, matmul(matpow(P, t), S)), matpow(P_bar, t))
        rhs = [[F(0)] * m for _ in range(m)]
        for j in range(t - 1):
            for r in range(t - 1 - j):
                term = matmul(
                    matpow(P_bar, j),
                    matmul(
                        L_bwd,
                        matmul(
                            matpow(P_pp, r),
                            matmul(L_fwd, matmul(R, matmul(matpow(P, t - 2 - j - r), S))),
                        ),
                    ),
                )
                rhs = matadd(rhs, term)
        check(Et == rhs, f"{name}: Dyson-Schwinger renewal failed at t={t}")
        Et_sq = hs_rect_sq(Et, pi_bar, pi_bar)
        tri_fac = F(t * (t - 1), 2)
        check(Et_sq <= tri_fac * tri_fac * nLb2 * nLf2, f"{name}: rollout HS bound failed at t={t}")
        if t == 3:
            check(is_zero_mat(Et) == exp_E3_zero, f"{name}: E3 zero status mismatch")
    return P_rev, P_curl, R, S, pi_bar


def run_part1():
    P_c4 = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(0), F(1)],
        [F(0), F(1), F(0), F(0)],
        [F(1), F(0), F(0), F(0)],
    ]
    verify_hodge_case("4-cycle pure curl", P_c4, [F(1, 4)] * 4, [[0, 1], [2], [3]], F(0), F(1), F(-1), False, True)

    P_rev_nl = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(0), F(1)],
        [F(3, 4), F(0), F(0), F(1, 4)],
        [F(0), F(3, 4), F(1, 4), F(0)],
    ]
    verify_hodge_case(
        "Reversible sticky",
        P_rev_nl,
        [F(3, 14), F(3, 14), F(4, 14), F(4, 14)],
        [[0, 1], [2], [3]],
        F(3, 4),
        F(0),
        F(3, 4),
        False,
        False,
    )

    P_fwd = [
        [F(0), F(1, 2), F(1, 2)],
        [F(1, 2), F(0), F(1, 2)],
        [F(3, 4), F(1, 4), F(0)],
    ]
    pi_fwd = [F(7, 18), F(5, 18), F(1, 3)]
    P_rev_f, P_curl_f, R_f, S_f, _ = verify_hodge_case(
        "Forward-only B=-A", P_fwd, pi_fwd, [[0, 1], [2]], F(3, 140), F(3, 140), F(0), True, True
    )
    # Exact gamma-curl scaling law: E2(P_rev + gamma P_curl) == (1 - gamma^2) * E2(P_rev)
    P_rev_bar = matmul(R_f, matmul(P_rev_f, S_f))
    E2_rev = matsub(matmul(R_f, matmul(matpow(P_rev_f, 2), S_f)), matpow(P_rev_bar, 2))
    check(trace(E2_rev) == F(3, 140), "Fwd-only: tr(E2(P_rev)) != 3/140")
    for gamma in [F(-1), F(-1, 2), F(0), F(1, 2), F(1), F(2)]:
        Pg = matadd(P_rev_f, matscale(gamma, P_curl_f))
        Pg_bar = matmul(R_f, matmul(Pg, S_f))
        E2_g = matsub(matmul(R_f, matmul(matpow(Pg, 2), S_f)), matpow(Pg_bar, 2))
        check(E2_g == matscale(F(1) - gamma * gamma, E2_rev), f"gamma-curl law failed at gamma={gamma}")

    P_e2z = [
        [F(0), F(1, 2), F(0), F(1, 2)],
        [F(1, 3), F(0), F(1, 6), F(1, 2)],
        [F(0), F(1, 2), F(1, 2), F(0)],
        [F(2, 3), F(0), F(1, 3), F(0)],
    ]
    verify_hodge_case("E2=0 E3!=0", P_e2z, [F(1, 4)] * 4, [[0, 1, 2], [3]], F(7, 54), F(7, 54), F(0), True, False)

    P_freq = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(1), F(0)],
        [F(1, 8), F(1, 8), F(0), F(3, 4)],
        [F(1, 2), F(1, 2), F(0), F(0)],
    ]
    pi_freq = [F(2, 11), F(2, 11), F(4, 11), F(3, 11)]
    verify_hodge_case("Freq-BPE exact bisim", P_freq, pi_freq, [[0, 1], [2], [3]], F(0), F(0), F(0), True, True)
    verify_hodge_case(
        "Freq-BPE greedy merge",
        P_freq,
        pi_freq,
        [[0], [1], [2, 3]],
        F(33, 3136),
        F(33, 64),
        F(-99, 196),
        False,
        False,
    )
    print("PART1_HODGE_LUMPABILITY_CALCULUS: PASS")


# Part 2: Spectral-Gap & Subdivision Identity


def build_subdivision(P_bar, ell):
    m = len(P_bar)
    N = ell * m
    Sub = [[F(0)] * N for _ in range(N)]
    for r in range(ell - 1):
        for i in range(m):
            Sub[r * m + i][(r + 1) * m + i] = F(1)
    for i in range(m):
        for j in range(m):
            Sub[(ell - 1) * m + i][j] = P_bar[i][j]
    return Sub


def run_part2():
    G = [[F(3, 4), F(1, 4)], [F(1, 4), F(3, 4)]]
    for ell in [2, 3, 4]:
        Sub = build_subdivision(G, ell)
        N = len(Sub)
        # Verify Sub^ell == I_ell (x) G
        Sub_pow = matpow(Sub, ell)
        for r in range(ell):
            for i in range(2):
                for j in range(2):
                    check(Sub_pow[r * 2 + i][r * 2 + j] == G[i][j], f"Sub^{ell} block diag mismatch")
        # Polynomial identity det(lam*I - Sub) == det(lam^ell*I - G) at N + 1 distinct rational points
        for k in range(N + 1):
            lam = F(k - 2, 3)
            lhs = matdet(matsub(matscale(lam, eye(N)), Sub))
            rhs = matdet(matsub(matscale(lam ** ell, eye(2)), G))
            check(lhs == rhs, f"Charpoly mismatch at ell={ell}, lam={lam}")

    # Exact rational spectral-gap tower at r = 7/8, ell1 = 2, ell2 = 3 (total ell = 6)
    r = F(7, 8)
    mu2 = r ** 6
    p_G = (F(1) + mu2) / 2
    G_rat = [[p_G, F(1) - p_G], [F(1) - p_G, p_G]]
    Sub_L1 = build_subdivision(G_rat, 3)
    Sub_L0 = build_subdivision(G_rat, 6)
    # Construct exact right eigenvectors for mu2 (G_rat), r^2 (Sub_L1), r (Sub_L0)
    v2 = [F(1), F(-1)]
    check(all(sum(G_rat[i][j] * v2[j] for j in range(2)) == mu2 * v2[i] for i in range(2)), "L2 eigvec failed")
    v1 = []
    for pos in range(3):
        v1.extend([(r ** (2 * pos)) * x for x in v2])
    check(
        all(sum(Sub_L1[i][j] * v1[j] for j in range(6)) == (r ** 2) * v1[i] for i in range(6)),
        "L1 eigvec failed",
    )
    v0 = []
    for pos in range(6):
        v0.extend([(r ** pos) * x for x in v2])
    check(
        all(sum(Sub_L0[i][j] * v0[j] for j in range(12)) == r * v0[i] for i in range(12)),
        "L0 eigvec failed",
    )
    gap0, gap1, gap2 = F(1) - r, F(1) - r ** 2, F(1) - r ** 6
    check(gap1 / gap0 == F(15, 8) and gap2 / gap0 == F(144495, 32768), "Spectral gap ratios failed")
    print("PART2_SPECTRAL_SUBDIVISION_TOWER: PASS")


# Part 3: Layer-2 Wall & Anti-Optimality Witnesses


def run_part3():
    # 3A: Frequency-BPE anti-optimality on 4-state chain
    P_freq = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(1), F(0)],
        [F(1, 8), F(1, 8), F(0), F(3, 4)],
        [F(1, 2), F(1, 2), F(0), F(0)],
    ]
    pi_freq = [F(2, 11), F(2, 11), F(4, 11), F(3, 11)]
    cooc = {}
    for i in range(4):
        for j in range(4):
            if i < j:
                cooc[(i, j)] = pi_freq[i] * P_freq[i][j] + pi_freq[j] * P_freq[j][i]
    check(cooc[(2, 3)] == F(3, 11), "Cooc (2,3) != 3/11")
    check(cooc[(0, 1)] == F(0), "Cooc (0,1) != 0")
    check(all(cooc[(2, 3)] > cooc[pair] for pair in cooc if pair != (2, 3)), "(2,3) not unique max cooc")
    chi2_bisim, _, _ = chi2_and_pinsker(P_freq, pi_freq, [[0, 1], [2], [3]])
    chi2_greedy, l1sq_greedy, _ = chi2_and_pinsker(P_freq, pi_freq, [[0], [1], [2, 3]])
    check(chi2_bisim == F(0), "Exact bisim chi2 != 0")
    check(chi2_greedy == F(63, 176) and l1sq_greedy > F(0), f"Greedy chi2 mismatch: {chi2_greedy}")

    # 3B: Exact BPE K^2 compression-budget ceiling formula
    # On 2-template ell_2-slot cycle with K synonyms/slot (2*ell_2*K^2 equiprobable bigrams):
    # B non-overlapping merges within one slot transition achieve c_BPE(B) = 1 - B / (2*ell_2*K^2)
    check(F(1) - F(31, 2 * 2 * 10 * 10) == F(369, 400), "CPython-scale K=10 BPE ratio mismatch")
    check(F(1) - F(1, 2 * 3 * 4 * 4) == F(95, 96), "K=4 ell2=3 B=1 ratio mismatch")

    # 3C: Exact Matched-Bracket (var) / [var] (K = 4) Entropy-Spike Anti-Optimality Witness
    # 12 context states: 0:'(', 1:'[', 2..5:('(',x_k), 6..9:('[',x_k), 10:')', 11:']'
    P_br = [[F(0)] * 12 for _ in range(12)]
    for k in range(4):
        P_br[0][2 + k] = F(1, 4)
        P_br[1][6 + k] = F(1, 4)
        P_br[2 + k][10] = F(1)
        P_br[6 + k][11] = F(1)
    P_br[10][0] = F(1, 2)
    P_br[10][1] = F(1, 2)
    P_br[11][0] = F(1, 2)
    P_br[11][1] = F(1, 2)
    pi_br = [F(1, 6), F(1, 6)] + [F(1, 24)] * 8 + [F(1, 6), F(1, 6)]
    check_markov_stationary(P_br, pi_br, "MatchedBracket")

    # Exact observed surface-token conditional entropies (dyadic exact Q in bits!)
    H_after_open = entropy_bits_dyadic([F(1, 4)] * 4)
    H_after_var_1st_order = entropy_bits_dyadic([F(1, 2), F(1, 2)])
    H_after_close = entropy_bits_dyadic([F(1, 2), F(1, 2)])
    check(H_after_open == F(2) and H_after_var_1st_order == F(1) and H_after_close == F(1), "Surface H mismatch")
    check(H_after_open > H_after_close, "Entropy spike must occur after open, not close")

    # Exact stationary chunk distributions (length-3 chunks):
    # Reversed null (cut after close): 8 equiprobable chunks (open, var, close), prob 1/8 each
    H_chunk_rev_null = entropy_bits_dyadic([F(1, 8)] * 8) / F(3)
    # Entropy-spike (cut after open): 16 equiprobable chunks (var_t, close_t, open_{t+1}), prob 1/16 each
    H_chunk_ent_spike = entropy_bits_dyadic([F(1, 16)] * 16) / F(3)
    # True micro entropy rate per token: sum_i pi_i H(P_br[i])
    h_true_tok = sum((pi_br[i] * entropy_bits_dyadic(P_br[i]) for i in range(12)), F(0))
    check(h_true_tok == F(1), f"True bracket entropy rate != 1: {h_true_tok}")
    check(H_chunk_rev_null == F(1), "Reversed null chunk entropy != 1")
    check(H_chunk_ent_spike == F(4, 3), "Entropy-spike chunk entropy != 4/3")
    check(H_chunk_ent_spike - H_chunk_rev_null == F(1, 3), "Exact +1/3 bit/tok excess failed")

    # Apply LHSQ (S1_bi then T_det) to P_br: collapses {2..5} -> <VAR_0>, {6..9} -> <VAR_1>
    P_br_S, pi_br_S, blks_br = S1_intrinsic(P_br, pi_br, bidirectional=True)
    check(len(P_br_S) == 6, f"MatchedBracket S1_bi states != 6: {len(P_br_S)}")
    # Check entropy after open drops from 2 bits to 0 bits!
    open_blks = [idx for idx, blk in enumerate(blks_br) if blk == [0] or blk == [1]]
    close_blks = [idx for idx, blk in enumerate(blks_br) if blk == [10] or blk == [11]]
    for ob in open_blks:
        check(entropy_bits_dyadic(P_br_S[ob]) == F(0), "After S1_bi, H(<VAR>|open) must be 0")
    for cb in close_blks:
        check(entropy_bits_dyadic(P_br_S[cb]) == F(1), "After S1_bi, H(next_open|close) must be 1")
    P_br_TS, pi_br_TS, _, ell_br = T_det_schur(P_br_S, pi_br_S)
    check(len(P_br_TS) == 2 and ell_br == F(3), "After T_det o S1_bi, must contract 3x to 2 phrase states")
    h_macro_tok = sum((pi_br_S[i] * entropy_bits_dyadic(P_br_S[i]) for i in range(6)), F(0))
    h_fiber_tok = F(1, 3) * F(2)
    check(h_macro_tok == F(1, 3) and h_macro_tok + h_fiber_tok == h_true_tok, "Exact fiber entropy conservation failed")
    print("PART3_ANTI_OPTIMALITY_AND_MATCHED_BRACKET: PASS")


# Part 4: Non-Commutation & Alternating RG Separation


def build_G_multi(ell1, K, ell2, G, varlen=False):
    M = len(G)
    states = []
    idx = {}
    for m in range(M):
        for r in range(ell2):
            for k in range(K):
                L = (1 if k == 0 else ell1) if varlen else ell1
                for pos in range(L):
                    idx[(m, r, k, pos)] = len(states)
                    states.append((m, r, k, pos))
    n = len(states)
    P = [[F(0)] * n for _ in range(n)]
    for m in range(M):
        for r in range(ell2):
            for k in range(K):
                L = (1 if k == 0 else ell1) if varlen else ell1
                for pos in range(L - 1):
                    P[idx[(m, r, k, pos)]][idx[(m, r, k, pos + 1)]] = F(1)
                u = idx[(m, r, k, L - 1)]
                if r < ell2 - 1:
                    for k2 in range(K):
                        P[u][idx[(m, r + 1, k2, 0)]] = F(1, K)
                else:
                    for m2 in range(M):
                        if G[m][m2] > 0:
                            for k2 in range(K):
                                P[u][idx[(m2, 0, k2, 0)]] = G[m][m2] / K
    pi = stationary(P)
    return P, pi


def build_depth3_tower(G_top):
    states = []
    idx = {}
    for sec in range(2):
        for ps in range(2):
            for pk in range(2):
                for ts in range(2):
                    for tk in range(2):
                        for bp in range(2):
                            idx[(sec, ps, pk, ts, tk, bp)] = len(states)
                            states.append((sec, ps, pk, ts, tk, bp))
    n = len(states)
    P = [[F(0)] * n for _ in range(n)]
    for sec in range(2):
        for ps in range(2):
            for pk in range(2):
                for ts in range(2):
                    for tk in range(2):
                        P[idx[(sec, ps, pk, ts, tk, 0)]][idx[(sec, ps, pk, ts, tk, 1)]] = F(1)
                        u = idx[(sec, ps, pk, ts, tk, 1)]
                        if ts == 0:
                            for tk2 in range(2):
                                P[u][idx[(sec, ps, pk, 1, tk2, 0)]] = F(1, 2)
                        elif ps == 0:
                            for pk2 in range(2):
                                for tk2 in range(2):
                                    P[u][idx[(sec, 1, pk2, 0, tk2, 0)]] = F(1, 4)
                        else:
                            for sec2 in range(2):
                                for pk2 in range(2):
                                    for tk2 in range(2):
                                        P[u][idx[(sec2, 0, pk2, 0, tk2, 0)]] = G_top[sec][sec2] / 4
    pi = [F(1, n)] * n
    return P, pi


def run_part4():
    G2 = [[F(3, 4), F(1, 4)], [F(1, 4), F(3, 4)]]
    G3_curl = [[F(0), F(4, 5), F(1, 5)], [F(1, 5), F(0), F(4, 5)], [F(4, 5), F(1, 5), F(0)]]

    # Verify Schur == nilpotent pointer contraction AND 4-way strict separation on Var-len G2
    P_var, pi_var = build_G_multi(ell1=2, K=2, ell2=3, G=G2, varlen=True)
    check_markov_stationary(P_var, pi_var, "Var-len G2")
    P_T_schur, pi_T_schur, _, ell_T_schur = T_det_schur(P_var, pi_var)
    P_T_nilp, pi_T_nilp, _, ell_T_nilp = T_det_nilpotent(P_var, pi_var)
    check(P_T_schur == P_T_nilp and pi_T_schur == pi_T_nilp and ell_T_schur == ell_T_nilp, "Schur != Nilpotent")
    check(len(P_T_schur) == 12 and ell_T_schur == F(3, 2), "Var-len T(P0) mismatch")

    # Idempotence of T_det
    P_TT, _, _, ell_TT = T_det_schur(P_T_schur, pi_T_schur)
    check(P_TT == P_T_schur and ell_TT == F(1), "T_det not idempotent on Var-len G2")

    # Strict 4-way separation for BOTH bidirectional=True AND bidirectional=False!
    for bi, exp_Sstar_n, exp_TSstar_n in [(True, 18, 12), (False, 12, 6)]:
        P_Ss, pi_Ss, _ = S_iter(P_var, pi_var, bidirectional=bi)
        P_Sss, _, _ = S_iter(P_Ss, pi_Ss, bidirectional=bi)
        check(P_Sss == P_Ss, f"S* not idempotent (bi={bi})")
        check(len(P_Ss) == exp_Sstar_n, f"Var-len S* size mismatch (bi={bi})")
        P_TSs, _, _, ell_TSs = T_det_schur(P_Ss, pi_Ss)
        check(len(P_TSs) == exp_TSstar_n and ell_TSs == F(3, 2), f"Var-len T o S* mismatch (bi={bi})")
        # Alternating RG: T o S1 o T
        P_ST, pi_ST, _ = S1_intrinsic(P_T_schur, pi_T_schur, bidirectional=bi)
        P_TST, pi_TST, _, ell_TST = T_det_schur(P_ST, pi_ST)
        check(len(P_ST) == 6 and len(P_TST) == 2, f"Var-len TST sizes mismatch (bi={bi})")
        check(ell_T_schur * ell_TST == F(9, 2), f"Var-len TST total ell != 9/2 (bi={bi})")
        check(P_TST == G2, f"Var-len TST != G2 (bi={bi})")

    # Fixed-len G2 (24 states) & Fixed-len G3_curl (36 states) under bidirectional LHSQ
    for label, G, n0, n1, n1s, n2, ell_tot in [
        ("Fixed-len G2", G2, 24, 12, 6, 2, F(6)),
        ("Fixed-len G3_curl", G3_curl, 36, 18, 9, 3, F(6)),
    ]:
        P0, pi0 = build_G_multi(ell1=2, K=2, ell2=3, G=G, varlen=False)
        check(len(P0) == n0, f"{label}: |P0| mismatch")
        P_S0, _, _ = S_iter(P0, pi0, bidirectional=True)
        check(len(P_S0) == n0, f"{label}: S*_bi on raw bytes must merge 0 states")
        P1, pi1, _, e1 = T_det_schur(P0, pi0)
        P1_tt, _, _, e1_tt = T_det_schur(P1, pi1)
        check(len(P1) == n1 and P1_tt == P1 and e1_tt == F(1), f"{label}: T^2 wall mismatch")
        P1s, pi1s, _ = S1_intrinsic(P1, pi1, bidirectional=True)
        P2, pi2, _, e2 = T_det_schur(P1s, pi1s)
        check(len(P1s) == n1s and len(P2) == n2 and e1 * e2 == ell_tot and P2 == G, f"{label}: TST != G")

    # 64-state Depth-3 Alternating RG Tower: 64 -> 32 -> 16 -> 8 -> 4 -> 2 == G2
    P0, pi0 = build_depth3_tower(G2)
    check_markov_stationary(P0, pi0, "Depth3-L0")
    P1, pi1, _, e1 = T_det_nilpotent(P0, pi0)
    P1_tt, _, _, e1_tt = T_det_nilpotent(P1, pi1)
    check(len(P1) == 32 and e1 == F(2) and P1_tt == P1 and e1_tt == F(1), "Depth3 L1 mismatch")
    P1s, pi1s, _ = S1_intrinsic(P1, pi1, bidirectional=True)
    P2, pi2, _, e2 = T_det_nilpotent(P1s, pi1s)
    P2_tt, _, _, e2_tt = T_det_nilpotent(P2, pi2)
    check(len(P1s) == 16 and len(P2) == 8 and e1 * e2 == F(4) and P2_tt == P2 and e2_tt == F(1), "Depth3 L2 mismatch")
    P2s, pi2s, _ = S1_intrinsic(P2, pi2, bidirectional=True)
    P3, pi3, _, e3 = T_det_nilpotent(P2s, pi2s)
    check(len(P2s) == 4 and len(P3) == 2 and e1 * e2 * e3 == F(8) and P3 == G2, "Depth3 L3 mismatch")
    print("PART4_NONCOMMUTATION_AND_DEPTH3_TOWER: PASS")


# Part 5: Tight-Cut Transition & Reversible mixture bound


def run_part5():
    # 5A: Exact {2, 1, inf} chi^2 / KL Tight-Cut Transition on 3-state reversible family
    def build_tight_cut_chain(delta, eps):
        Sw = [
            [F(1) - delta - eps, F(0), delta + eps],
            [F(0), F(1) - delta + eps, delta - eps],
            [delta + eps, delta - eps, F(2) - 2 * delta],
        ]
        rs = [sum(row, F(0)) for row in Sw]
        tot = sum(rs, F(0))
        pi = [r / tot for r in rs]
        P = [[Sw[i][j] / rs[i] for j in range(3)] for i in range(3)]
        return P, pi

    for delta, eps in [(F(1, 2), F(1, 10)), (F(1, 2), F(1, 100)), (F(1, 10), F(1, 10)), (F(1, 100), F(1, 100))]:
        P, pi = build_tight_cut_chain(delta, eps)
        check_markov_stationary(P, pi, f"TightCut({delta},{eps})")
        check(is_reversible(P, pi), f"TightCut({delta},{eps}) not reversible")
        chi2, l1sq_lb, l1_lb = chi2_and_pinsker(P, pi, [[0, 1], [2]])
        expected_chi2 = (eps * eps) / (F(2) * delta * (F(1) - delta))
        check(chi2 == expected_chi2, f"TightCut chi2 formula mismatch: {chi2} != {expected_chi2}")
        check(l1_lb <= l1sq_lb <= chi2, "Pinsker <= chi2 chain violated")
        _, S, R, pi_bar, _, _, P_bar = build_partition_ops(P, pi, [[0, 1], [2]])
        # Reversibility preserved under S_Pi even for non-lumpable Pi!
        check(is_reversible(P_bar, pi_bar), "Non-lumpable S_Pi failed to preserve reversibility")
        E2 = matsub(matmul(R, matmul(matpow(P, 2), S)), matpow(P_bar, 2))
        check(trace(E2) == F(2) * eps * eps, "TightCut tr(E2) != 2*eps^2")

    # Verify quadratic scaling in strict interior (100x drop for 10x eps drop) vs linear on tight-cut (~11x drop)
    c_int_1, _, _ = chi2_and_pinsker(*build_tight_cut_chain(F(1, 2), F(1, 10)), [[0, 1], [2]])
    c_int_2, _, _ = chi2_and_pinsker(*build_tight_cut_chain(F(1, 2), F(1, 100)), [[0, 1], [2]])
    c_tc_1, _, _ = chi2_and_pinsker(*build_tight_cut_chain(F(1, 10), F(1, 10)), [[0, 1], [2]])
    c_tc_2, _, _ = chi2_and_pinsker(*build_tight_cut_chain(F(1, 100), F(1, 100)), [[0, 1], [2]])
    check(c_int_1 / c_int_2 == F(100), "Strict interior must scale as exact O(eps^2)")
    check(c_tc_1 / c_tc_2 == F(11), "Tight-cut boundary must degrade to linear O(eps) (ratio 11 for 1/10->1/100)")

    # 5B: Reversibility preserved under Schur-complement temporal contraction T_B
    P_rev_ex, pi_rev_ex = build_tight_cut_chain(F(1, 2), F(1, 10))
    # Contract interior state I = {2}, boundary B = {0, 1}
    B_idx, I_idx = [0, 1], [2]
    P_BB = [[P_rev_ex[i][j] for j in B_idx] for i in B_idx]
    P_BI = [[P_rev_ex[i][j] for j in I_idx] for i in B_idx]
    P_IB = [[P_rev_ex[i][j] for j in B_idx] for i in I_idx]
    P_II = [[P_rev_ex[i][j] for j in I_idx] for i in I_idx]
    P_B = matadd(P_BB, matmul(P_BI, matmul(matinv(matsub(eye(1), P_II)), P_IB)))
    pi_B_sum = pi_rev_ex[0] + pi_rev_ex[1]
    pi_B = [pi_rev_ex[0] / pi_B_sum, pi_rev_ex[1] / pi_B_sum]
    check_markov_stationary(P_B, pi_B, "Schur-Reversible")
    check(is_reversible(P_B, pi_B), "Schur complement failed to preserve reversibility")

    # 5C: Reversible mixture bound: G3_curl violates universal 3-cycle barrier (12/5 > 2) & 4-cycle reversible blindness
    G3_curl = [[F(0), F(4, 5), F(1, 5)], [F(1, 5), F(0), F(4, 5)], [F(4, 5), F(1, 5), F(0)]]
    cyc3_sum = G3_curl[0][1] + G3_curl[1][2] + G3_curl[2][0]
    check(cyc3_sum == F(12, 5) and cyc3_sum > F(2), "G3_curl must breach 3-cycle ceiling 2")

    P_c4 = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(0), F(1)],
        [F(0), F(1), F(0), F(0)],
        [F(1), F(0), F(0), F(0)],
    ]
    pi_c4 = [F(1, 4)] * 4
    chi2_c4_blind, _, _ = chi2_and_pinsker(P_c4, pi_c4, [[0, 1], [2], [3]])
    check(chi2_c4_blind == F(1, 2), f"4-cycle {{0,1}} merge chi2 != 1/2: {chi2_c4_blind}")

    # 4-state asymmetric-degree curl witness where S1(P_rev) AUTOMATICALLY outputs non-lumpable [[0,1],[2],[3]]!
    # S_rev = [[0,0,2,1],[0,0,2,1],[2,2,2,0],[1,1,0,0]], F_curl = [[0,0,1,-1],[0,0,-1,1],[-1,1,0,0],[1,-1,0,0]]
    P_rb = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(1, 3), F(2, 3)],
        [F(1, 6), F(1, 2), F(1, 3), F(0)],
        [F(1), F(0), F(0), F(0)],
    ]
    pi_rb = [F(3, 14), F(3, 14), F(6, 14), F(2, 14)]
    check_markov_stationary(P_rb, pi_rb, "ReversibleBlind-4state")
    P_rb_rev = matscale(F(1, 2), matadd(P_rb, adjoint_pi(P_rb, pi_rb)))
    _, _, blks_rev_only = S1_intrinsic(P_rb_rev, pi_rb, bidirectional=True)
    _, _, blks_lhsq = S1_intrinsic(P_rb, pi_rb, bidirectional=True)
    check(blks_rev_only == [[0, 1], [2], [3]], f"Reversible-only S1 unexpected: {blks_rev_only}")
    check(blks_lhsq == [[0], [1], [2], [3]], f"LHSQ S1 unexpected: {blks_lhsq}")
    chi2_rb, _, _ = chi2_and_pinsker(P_rb, pi_rb, blks_rev_only)
    _, S_rb, R_rb, _, Pi_Q_rb, Pi_perp_rb, Pb_rb = build_partition_ops(P_rb, pi_rb, blks_rev_only)
    P_rb_curl = matscale(F(1, 2), matsub(P_rb, adjoint_pi(P_rb, pi_rb)))
    A_rb = matmul(Pi_perp_rb, matmul(P_rb_rev, Pi_Q_rb))
    B_rb = matmul(Pi_perp_rb, matmul(P_rb_curl, Pi_Q_rb))
    E2_rb = matsub(matmul(R_rb, matmul(matpow(P_rb, 2), S_rb)), matpow(Pb_rb, 2))
    check(
        chi2_rb == F(3, 14)
        and hs_inner(A_rb, A_rb, pi_rb) == F(0)
        and hs_inner(B_rb, B_rb, pi_rb) == F(4, 9)
        and trace(E2_rb) == F(-4, 9),
        f"ReversibleBlind mismatch: chi2={chi2_rb}, trE2={trace(E2_rb)}",
    )
    print("PART5_TIGHT_CUT_AND_MIXTURE_BOUND: PASS")


# Part 6: Planted-Fault Self-Checks (6/6 Must Be Caught)


def run_part6_planted_faults():
    # Fault 1: Wrong sign (+||B||^2 instead of -||B||^2) in Hodge-Trace Law on 4-cycle
    P_c4 = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(0), F(1)],
        [F(0), F(1), F(0), F(0)],
        [F(1), F(0), F(0), F(0)],
    ]
    pi_c4 = [F(1, 4)] * 4
    _, S, R, _, Pi_Q, Pi_perp, P_bar = build_partition_ops(P_c4, pi_c4, [[0, 1], [2], [3]])
    P_star = adjoint_pi(P_c4, pi_c4)
    A = matmul(Pi_perp, matmul(matscale(F(1, 2), matadd(P_c4, P_star)), Pi_Q))
    B = matmul(Pi_perp, matmul(matscale(F(1, 2), matsub(P_c4, P_star)), Pi_Q))
    E2 = matsub(matmul(R, matmul(matpow(P_c4, 2), S)), matpow(P_bar, 2))
    catch_planted_fault(trace(E2) != hs_inner(A, A, pi_c4) + hs_inner(B, B, pi_c4), "Fault 1: +||B||^2 sign")

    # Fault 2: Claiming E2 == 0 implies E3 == 0
    P_e2z = [
        [F(0), F(1, 2), F(0), F(1, 2)],
        [F(1, 3), F(0), F(1, 6), F(1, 2)],
        [F(0), F(1, 2), F(1, 2), F(0)],
        [F(2, 3), F(0), F(1, 3), F(0)],
    ]
    _, S2, R2, _, _, _, Pb2 = build_partition_ops(P_e2z, [F(1, 4)] * 4, [[0, 1, 2], [3]])
    E2_w = matsub(matmul(R2, matmul(matpow(P_e2z, 2), S2)), matpow(Pb2, 2))
    E3_w = matsub(matmul(R2, matmul(matpow(P_e2z, 3), S2)), matpow(Pb2, 3))
    catch_planted_fault(is_zero_mat(E2_w) and not is_zero_mat(E3_w), "Fault 2: E2=0 => E3=0")

    # Fault 3: Claiming forward lumpability (L_fwd == 0) implies P_rev is lumpable
    P_fwd = [[F(0), F(1, 2), F(1, 2)], [F(1, 2), F(0), F(1, 2)], [F(3, 4), F(1, 4), F(0)]]
    pi_fwd = [F(7, 18), F(5, 18), F(1, 3)]
    _, Sf, Rf, _, _, Pi_pf, _ = build_partition_ops(P_fwd, pi_fwd, [[0, 1], [2]])
    L_fwd_f = matmul(Pi_pf, matmul(P_fwd, Sf))
    P_rev_f = matscale(F(1, 2), matadd(P_fwd, adjoint_pi(P_fwd, pi_fwd)))
    L_fwd_rev = matmul(Pi_pf, matmul(P_rev_f, Sf))
    catch_planted_fault(is_zero_mat(L_fwd_f) and not is_zero_mat(L_fwd_rev), "Fault 3: L_fwd=0 => P_rev lumpable")

    # Fault 4: Claiming T o S* == T o S1 o T on Var-len G2
    G2 = [[F(3, 4), F(1, 4)], [F(1, 4), F(3, 4)]]
    P_var, pi_var = build_G_multi(ell1=2, K=2, ell2=3, G=G2, varlen=True)
    P_Ss, pi_Ss, _ = S_iter(P_var, pi_var, bidirectional=False)
    P_TSs, _, _, ell_TSs = T_det_schur(P_Ss, pi_Ss)
    P_T, pi_T, _, ell_T = T_det_schur(P_var, pi_var)
    P_ST, pi_ST, _ = S1_intrinsic(P_T, pi_T, bidirectional=False)
    P_TST, _, _, ell_TST = T_det_schur(P_ST, pi_ST)
    catch_planted_fault(
        len(P_TSs) != len(P_TST) and ell_TSs != ell_T * ell_TST,
        "Fault 4: T o S* commutes to T o S1 o T",
    )

    # Fault 5: Claiming reversible-only S1(P_rev) always produces a zero-defect partition of P
    P_rb = [
        [F(0), F(0), F(1), F(0)],
        [F(0), F(0), F(1, 3), F(2, 3)],
        [F(1, 6), F(1, 2), F(1, 3), F(0)],
        [F(1), F(0), F(0), F(0)],
    ]
    pi_rb = [F(3, 14), F(3, 14), F(6, 14), F(2, 14)]
    P_rb_rev = matscale(F(1, 2), matadd(P_rb, adjoint_pi(P_rb, pi_rb)))
    _, _, blks_ro = S1_intrinsic(P_rb_rev, pi_rb, bidirectional=True)
    chi2_ro, _, _ = chi2_and_pinsker(P_rb, pi_rb, blks_ro)
    catch_planted_fault(chi2_ro > F(0), "Fault 5: reversible-only S1 zero-defect on curl")

    # Fault 6: Claiming entropy-spike routing beats reversed null on matched-bracket witness
    H_rev_null = entropy_bits_dyadic([F(1, 8)] * 8) / F(3)
    H_ent_spike = entropy_bits_dyadic([F(1, 16)] * 16) / F(3)
    catch_planted_fault(H_ent_spike > H_rev_null, "Fault 6: entropy_spike <= reversed_null")
    print(f"PART6_PLANTED_FAULTS: CAUGHT={PLANTED_FAULTS_CAUGHT}/{PLANTED_FAULTS_TOTAL}")


def main():
    run_part1()
    run_part2()
    run_part3()
    run_part4()
    run_part5()
    run_part6_planted_faults()
    if FAILED_CHECKS:
        for err in FAILED_CHECKS:
            print("FAIL:", err)
        sys.exit(1)
    print(
        f"DEEP_COARSE_GRAINING_ALL_CHECKS_PASSED: TOTAL_CHECKS={TOTAL_CHECKS} "
        f"PLANTED_FAULTS_CAUGHT={PLANTED_FAULTS_CAUGHT}/{PLANTED_FAULTS_TOTAL}"
    )


if __name__ == "__main__":
    main()
