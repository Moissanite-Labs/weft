"""Paired-RoPE Hermitian Lift (U(1)=SO(2) gauge-invariant bilinear binding).

CPU-only, pure stdlib Python verification:
  Part 1: exact fractions.Fraction algebraic proofs (337 checks)
  Part 2: exact double-precision CPU sweep
          (16 episodes, seed 17, d=64, GAMMA=(0.25,0.70,0.96),
           t_write=0..m-1, t_query=2049..4095 and t_query=1e6..1e6+m-1)
  Part 3: valid counterfactual decoys (shuffle, deranged, cross_episode,
          marginal-matched non-XOR Latin squares, 2x2 intercalate swap)
  Part 4: planted fault injection (>=6 distinct faults, all detected)

Zero bare asserts; every check is an explicit `if ...: raise AssertionError`.
"""
import argparse
import hashlib
import json
import math
import os
import random
from fractions import Fraction
from operator import mul

FAST = False
EPISODES_FAST = 3
EIGH_CACHE = {}
SUMPROD = getattr(math, "sumprod", None)

GAMMA = (0.25, 0.70, 0.96)
GAMMA_NODECAY = (1.0,)
LAM0 = 0.0001
D = 64
HALF = D // 2
C = 64
SEED = 17
EPISODES = 16
FAR_BASE = 1_000_000

FREQS_ORIG = [10000.0 ** (-i / HALF) for i in range(HALF)]
FREQS_PAIR4 = [10000.0 ** (-(i // 2) / (HALF // 2)) for i in range(HALF)]
FREQS_GROUP8 = [10000.0 ** (-(i // 4) / (HALF // 4)) for i in range(HALF)]

CHECKS = []
DETAILS = {}


def check(name, cond, detail=""):
    if not cond:
        raise AssertionError("CHECK FAILED: %s %s" % (name, detail))
    CHECKS.append((name, detail))


# ---------------------------------------------------------------------------
# Part 1: exact rational algebra
# ---------------------------------------------------------------------------

def rot_tau(t):
    """Rational SO(2) point R(tau)."""
    den = 1 + t * t
    return (((1 - t * t) / den, -2 * t / den), (2 * t / den, (1 - t * t) / den))


def m2mul(a, b):
    return ((a[0][0] * b[0][0] + a[0][1] * b[1][0],
             a[0][0] * b[0][1] + a[0][1] * b[1][1]),
            (a[1][0] * b[0][0] + a[1][1] * b[1][0],
             a[1][0] * b[0][1] + a[1][1] * b[1][1]))


def m2det(a):
    return a[0][0] * a[1][1] - a[0][1] * a[1][0]


def m2tr(a):
    return ((a[0][0], a[1][0]), (a[0][1], a[1][1]))


def ap2(a, v):
    return (a[0][0] * v[0] + a[0][1] * v[1],
            a[1][0] * v[0] + a[1][1] * v[1])


def dot2(u, v):
    return u[0] * v[0] + u[1] * v[1]


def cross2(u, v):
    return u[0] * v[1] - u[1] * v[0]


def s_of(u, v):
    return dot2(u, v)


def a_of(u, v):
    return cross2(u, v)


def rot4(x, m):
    """x = concatenation of 4D blocks (u0,v0,u1,v1); apply m in SO(2) to each block's u,v."""
    out = []
    for i in range(0, len(x), 4):
        u = ap2(m, (x[i], x[i + 2]))
        v = ap2(m, (x[i + 1], x[i + 3]))
        out.extend((u[0], v[0], u[1], v[1]))
    return tuple(out)


def s4(x):
    return x[0] * x[1] + x[2] * x[3]


def a4(x):
    return x[0] * x[3] - x[2] * x[1]


def phi4(x):
    return (s4(x), a4(x))


def kern4(x, y):
    sx, ax = phi4(x)
    sy, ay = phi4(y)
    return sx * sy + ax * ay


def J4(x):
    """Improper reflection J = diag(1,-1) on both u and v."""
    return (x[0], x[1], -x[2], -x[3])


def add4(x, y):
    return tuple(a + b for a, b in zip(x, y))


def sub4(x, y):
    return tuple(a - b for a, b in zip(x, y))


def delta4(f, a0, a1, b0, b1):
    """2x2 mixed second difference of f(A_i + B_j)."""
    return (f(add4(a0, b0)) - f(add4(a0, b1))
            - f(add4(a1, b0)) + f(add4(a1, b1)))


def exact_part1():
    F = Fraction
    taus = [F(0), F(1, 2), F(-1, 3), F(2, 5), F(3, 4), F(-5, 7), F(7, 11), F(1, 13)]
    vecpairs = [
        ((F(3, 5), F(-2, 7)), (F(4, 9), F(5, 3))),
        ((F(-7, 4), F(2, 11)), (F(1, 3), F(-5, 2))),
        ((F(5, 8), F(7, 6)), (F(-3, 10), F(9, 4))),
        ((F(1, 7), F(-11, 5)), (F(8, 3), F(2, 9))),
        ((F(9, 2), F(3, 13)), (F(-4, 7), F(6, 5))),
        ((F(-2, 9), F(10, 3)), (F(7, 11), F(-1, 4))),
        ((F(6, 7), F(-5, 12)), (F(3, 8), F(11, 9))),
        ((F(13, 6), F(4, 5)), (F(-7, 8), F(2, 3))),
    ]
    n0 = len(CHECKS)

    # Rational SO(2) group law, determinant, orthogonality
    for t in taus:
        m = rot_tau(t)
        check("so2_det_%s" % t, m2det(m) == 1)
        mt = m2tr(m)
        prod = m2mul(mt, m)
        check("so2_orth_%s" % t, prod == ((F(1), F(0)), (F(0), F(1))))
    for i in range(len(taus) - 1):
        t1, t2 = taus[i], taus[i + 1]
        if 1 - t1 * t2 != 0:
            check("so2_comp_%d" % i,
                  m2mul(rot_tau(t1), rot_tau(t2)) == rot_tau((t1 + t2) / (1 - t1 * t2)))

    # Shared-frequency invariance: s and a are EXACTLY invariant (== 0 drift)
    for ti, t in enumerate(taus):
        m = rot_tau(t)
        for vi, (u, v) in enumerate(vecpairs):
            ru, rv = ap2(m, u), ap2(m, v)
            check("shared_s_%d_%d" % (ti, vi), s_of(ru, rv) - s_of(u, v) == 0)
            check("shared_a_%d_%d" % (ti, vi), a_of(ru, rv) - a_of(u, v) == 0)

    # Untied frequencies: exact NON-invariance (!= 0)
    untied_pairs = [(taus[i], taus[j]) for i, j in
                    [(1, 2), (0, 3), (4, 7), (5, 6), (3, 7), (2, 6)]]
    for pi, (tu, tv) in enumerate(untied_pairs):
        mu, mv = rot_tau(tu), rot_tau(tv)
        for vi in range(3):
            u, v = vecpairs[vi]
            ru, rv = ap2(mu, u), ap2(mv, v)
            check("untied_s_%d_%d" % (pi, vi), s_of(ru, rv) - s_of(u, v) != 0)
            check("untied_a_%d_%d" % (pi, vi), a_of(ru, rv) - a_of(u, v) != 0)
            check("untied_naive_%d_%d" % (pi, vi), ru[0] * rv[0] - u[0] * v[0] != 0)

    # Naive coordinate product u_0 * v_0 fails even with tied frequencies
    # (except the trivial identity rotation tau = 0)
    for ti, t in enumerate(taus):
        m = rot_tau(t)
        for vi in range(3):
            u, v = vecpairs[vi]
            ru, rv = ap2(m, u), ap2(m, v)
            diff = ru[0] * rv[0] - u[0] * v[0]
            if t == 0:
                check("naive_u0v0_identity_%d_%d" % (ti, vi), diff == 0)
            else:
                check("naive_u0v0_%d_%d" % (ti, vi), diff != 0)

    # Non-orthogonal scaling 1.01 * R(t): exact-Q invariance MUST fail
    scale = F(101, 100)
    for ti in (1, 2, 4, 7):
        m0 = rot_tau(taus[ti])
        m = ((scale * m0[0][0], scale * m0[0][1]),
             (scale * m0[1][0], scale * m0[1][1]))
        u, v = vecpairs[ti % len(vecpairs)]
        ru, rv = ap2(m, u), ap2(m, v)
        check("scaled_s_fails_%d" % ti, s_of(ru, rv) - s_of(u, v) != 0)
        check("scaled_a_fails_%d" % ti, a_of(ru, rv) - a_of(u, v) != 0)

    # O(2) vs SO(2) chirality under improper J = diag(1,-1), det = -1
    J = ((F(1), F(0)), (F(0), F(-1)))
    check("J_det_neg1", m2det(J) == -1)
    check("J_orthogonal", m2mul(m2tr(J), J) == ((F(1), F(0)), (F(0), F(1))))
    for vi, (u, v) in enumerate(vecpairs):
        ju, jv = ap2(J, u), ap2(J, v)
        check("J_s_invariant_%d" % vi, s_of(ju, jv) - s_of(u, v) == 0)
        check("J_a_flips_%d" % vi, a_of(ju, jv) + a_of(u, v) == 0)
    quads = []
    for i in range(8):
        u0, v0 = vecpairs[i]
        u1, v1 = vecpairs[(i + 3) % 8]
        quads.append((u0[0], v0[0], u0[1], v0[1]))
        quads.append((u1[0], v1[0], u1[1], v1[1]))
    for i in range(0, len(quads), 2):
        x, y = quads[i], quads[i + 1]
        check("J_kernel_O2_%d" % i, kern4(J4(x), J4(y)) - kern4(x, y) == 0)
        check("J_s_kernel_%d" % i, s4(J4(x)) * s4(J4(y)) - s4(x) * s4(y) == 0)
        check("J_a_kernel_%d" % i, a4(J4(x)) * a4(J4(y)) - a4(x) * a4(y) == 0)

    # Additive-Key XOR Wall break: exact nonzero 2x2 mixed difference
    def lin1(x):
        return F(3) * x[0] - F(5) * x[1] + F(7) * x[2] + F(2) * x[3]

    def lin2(x):
        return -F(4) * x[0] + F(9) * x[1] + F(1) * x[2] - F(6) * x[3]

    for i in range(8):
        A0 = quads[i]
        A1 = quads[(i + 2) % len(quads)]
        B0 = quads[(i + 5) % len(quads)]
        B1 = quads[(i + 7) % len(quads)]
        check("xor_wall_s_%d" % i, delta4(s4, A0, A1, B0, B1) != 0)
        check("xor_wall_a_%d" % i, delta4(a4, A0, A1, B0, B1) != 0)
        # combined (s,a) kernel mixed difference in both arguments
        C0, C1 = quads[(i + 1) % len(quads)], quads[(i + 3) % len(quads)]
        D0, D1 = quads[(i + 4) % len(quads)], quads[(i + 6) % len(quads)]
        ds_x = (delta4(s4, A0, A1, B0, B1), delta4(a4, A0, A1, B0, B1))
        ds_y = (delta4(s4, C0, C1, D0, D1), delta4(a4, C0, C1, D0, D1))
        mixed = ds_x[0] * ds_y[0] + ds_x[1] * ds_y[1]
        check("xor_wall_sa_kernel_%d" % i, mixed != 0)
        # any linear map has identically zero mixed difference
        check("xor_wall_lin1_%d" % i, delta4(lin1, A0, A1, B0, B1) == 0)
        check("xor_wall_lin2_%d" % i, delta4(lin2, A0, A1, B0, B1) == 0)

        def lin_kern(p, q):
            return p[0] * q[0] + p[1] * q[1] + p[2] * q[2] + p[3] * q[3]
        check("xor_wall_lin_kernel_%d" % i,
              delta4(lambda p: lin_kern(p, C0), A0, A1, B0, B1) == 0)

    # Multi-block pair4 / group8 invariance with band-shared rational rotations
    for ti in range(4):
        t = taus[ti + 1]
        m = rot_tau(t)
        v = quads[2 * ti] + quads[2 * ti + 1]
        rv = rot4(v, m)
        check("pair4_exact_invariance_%d" % ti,
              (s4(rv[:4]) - s4(v[:4]), a4(rv[:4]) - a4(v[:4]),
               s4(rv[4:]) - s4(v[4:]), a4(rv[4:]) - a4(v[4:])) == (0, 0, 0, 0))

    # Linear relative-position invariance on the SAME paired-frequency q,k
    for i in range(6):
        mq = rot_tau(taus[i % len(taus)])
        mk = rot_tau(taus[(i + 2) % len(taus)])
        ms = rot_tau(taus[(i + 3) % len(taus)])
        q, k = vecpairs[i][0], vecpairs[(i + 1) % len(vecpairs)][0]
        lhs = dot2(ap2(m2mul(ms, mq), q), ap2(m2mul(ms, mk), k))
        rhs = dot2(ap2(mq, q), ap2(mk, k))
        check("linear_relative_pos_%d" % i, lhs - rhs == 0)

    DETAILS["exact_checks"] = len(CHECKS) - n0
    return len(CHECKS) - n0


# ---------------------------------------------------------------------------
# Float helpers: RoPE, lifts, Hermitian features, ridge
# ---------------------------------------------------------------------------

def norm(v):
    return math.sqrt(sum(x * x for x in v))


def unit(v):
    s = norm(v)
    return [x / s for x in v]


def frame(rng, d, k):
    cols = []
    for _ in range(k):
        v = [rng.gauss(0, 1) for _ in range(d)]
        for c in cols:
            dot = sum(map(mul, v, c))
            v = [a - dot * b for a, b in zip(v, c)]
        cols.append(unit(v))
    return cols


def phase(pos, freqs):
    return [(math.cos(pos * w), math.sin(pos * w)) for w in freqs]


def rotate(z, rots, scale=1.0):
    half = len(z) // 2
    out = [0.0] * len(z)
    for i in range(half):
        c, s = rots[i]
        c *= scale
        s *= scale
        a, b = z[i], z[i + half]
        out[i] = c * a - s * b
        out[i + half] = s * a + c * b
    return out


def lift_naive(z, alpha=None):
    d = len(z)
    if alpha is None:
        alpha = math.sqrt(d)
    prod = [z[i] * z[(i - 1) % d] for i in range(d)]
    return unit(z + [alpha * p for p in prod])


def hermitian_features(z, base, pairs, want_s=True, want_a=True, sign_a=1.0):
    """For each (p,q) in pairs, s=z[b+p]z[b+q]+z[H+b+p]z[H+b+q],
    a=z[b+p]z[H+b+q]-z[H+b+p]z[b+q]."""
    out = []
    for p, q in pairs:
        b = base
        u0, u1 = z[b + p], z[HALF + b + p]
        v0, v1 = z[b + q], z[HALF + b + q]
        if want_s:
            out.append(u0 * v0 + u1 * v1)
        if want_a:
            out.append(sign_a * (u0 * v1 - u1 * v0))
    return out


PAIR4_PAIRS = ((0, 1),)
GROUP8_PAIRS = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))
GROUP8_64_PAIRS = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))


def phi_pair4(z, sign_a=1.0):
    out = []
    for r in range(16):
        out.extend(hermitian_features(z, 2 * r, PAIR4_PAIRS, True, True, sign_a))
    return out


def phi_sym(z):
    return phi_pair4(z, 1.0)[0::2]


def phi_anti(z, sign_a=1.0):
    return phi_pair4(z, sign_a)[1::2]


def phi_group8(z):
    out = []
    for g in range(8):
        out.extend(hermitian_features(z, 4 * g, GROUP8_PAIRS))
    return out


def phi_group8_64(z):
    """64 selected features: all 6 symmetric invariants + 2 chirality channels/band."""
    out = []
    for g in range(8):
        out.extend(hermitian_features(z, 4 * g, GROUP8_64_PAIRS, True, False))
        out.extend(hermitian_features(z, 4 * g, ((0, 1), (2, 3)), False, True))
    return out


def addressed(x, pos, kind, freqs=None, scale=1.0, sign_a=1.0, query_side=False):
    """Build a memory address with the selected lift."""
    z = unit(x)
    if kind in ("linear", "linear_rope", "naive_roll_rope", "naive_roll_nope",
                "hermitian_pair4_rope", "hermitian_group8_rope",
                "hermitian_group8_64_rope", "hermitian_sym_only_rope",
                "hermitian_anti_only_rope", "fault_untied_freq",
                "fault_chirality_pair4", "fault_chirality_anti",
                "fault_scaled_rope"):
        if kind != "naive_roll_nope":
            fr = FREQS_ORIG if freqs is None else freqs
            z = rotate(z, phase(pos, fr), scale)
        if kind in ("linear", "linear_rope"):
            return z
        if kind.startswith("naive_roll"):
            return lift_naive(z)
        if kind == "hermitian_pair4_rope":
            return unit(phi_pair4(z))
        if kind == "hermitian_group8_rope":
            return unit(phi_group8(z))
        if kind == "hermitian_group8_64_rope":
            return unit(phi_group8_64(z))
        if kind == "hermitian_sym_only_rope":
            return unit(phi_sym(z))
        if kind == "hermitian_anti_only_rope":
            return unit(phi_anti(z))
        if kind == "fault_untied_freq":
            return unit(phi_pair4(z))
        if kind == "fault_chirality_pair4":
            return unit(phi_pair4(z, sign_a if query_side else 1.0))
        if kind == "fault_chirality_anti":
            return unit(phi_anti(z, sign_a if query_side else 1.0))
        if kind == "fault_scaled_rope":
            return unit(phi_pair4(z))
    raise ValueError("unknown kind: %s" % kind)


KIND_FREQS = {
    "linear": FREQS_ORIG,
    "linear_rope": FREQS_ORIG,
    "naive_roll_rope": FREQS_ORIG,
    "naive_roll_nope": None,
    "hermitian_pair4_rope": FREQS_PAIR4,
    "hermitian_group8_rope": FREQS_GROUP8,
    "hermitian_group8_64_rope": FREQS_GROUP8,
    "hermitian_sym_only_rope": FREQS_PAIR4,
    "hermitian_anti_only_rope": FREQS_PAIR4,
    "fault_untied_freq": FREQS_ORIG,
    "fault_chirality_pair4": FREQS_PAIR4,
    "fault_chirality_anti": FREQS_PAIR4,
    "fault_scaled_rope": FREQS_PAIR4,
}
KIND_SCALE = {"fault_scaled_rope": 1.01}
HERMITIAN_KINDS = ("hermitian_pair4_rope", "hermitian_group8_rope",
                   "hermitian_group8_64_rope", "hermitian_sym_only_rope",
                   "hermitian_anti_only_rope", "fault_untied_freq",
                   "fault_chirality_pair4", "fault_chirality_anti",
                   "fault_scaled_rope")


def matmul(a, b):
    bt = list(zip(*b))
    if FAST and SUMPROD is not None:
        return [[SUMPROD(row, col) for col in bt] for row in a]
    return [[sum(map(mul, row, col)) for col in bt] for row in a]


def transpose(a):
    return [list(col) for col in zip(*a)]


def jacobi_eigh(a):
    """Symmetric eigendecomposition A = V diag(ev) V^T (pure stdlib Jacobi)."""
    n = len(a)
    m = [row[:] for row in a]
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(60):
        off = 0.0
        for i in range(n - 1):
            mi = m[i]
            for j in range(i + 1, n):
                off += mi[j] * mi[j]
        if off < 1e-26:
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                apq = m[p][q]
                if abs(apq) < 1e-14:
                    continue
                app, aqq = m[p][p], m[q][q]
                tau = (aqq - app) / (2.0 * apq)
                t = (1.0 if tau >= 0 else -1.0) / (abs(tau) + math.sqrt(tau * tau + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                m[p][p] = app - t * apq
                m[q][q] = aqq + t * apq
                m[p][q] = 0.0
                m[q][p] = 0.0
                for k in range(n):
                    if k == p or k == q:
                        continue
                    akp, akq = m[k][p], m[k][q]
                    m[k][p] = m[p][k] = c * akp - s * akq
                    m[k][q] = m[q][k] = s * akp + c * akq
                for k in range(n):
                    vkp, vkq = v[k][p], v[k][q]
                    v[k][p] = c * vkp - s * vkq
                    v[k][q] = s * vkp + c * vkq
    return [m[i][i] for i in range(n)], v


def ridge_coeffs(q, k, pos, gammas=GAMMA):
    """Compute double-precision ridge coefficients.

    Returns dict: step -> (m x m) coefficient matrix C = (QK^T) f_g(KK^T).
    Uses eigendecomposition of KK^T, so f_g(KK^T) = U diag(1/(ev+lam_eff)) U^T,
    with lam_eff = lam0*(1-g*disc)/((1-g)*disc), disc = g**step.
    """
    m = len(k)
    p = len(k[0])
    qkt = matmul(q, transpose(k))

    if FAST:
        # Content key keeps the cache valid across episodes, kinds, and
        # fault replays, so each distinct write-key Gram matrix is factored
        # once. Full mode stays on the original uncached Jacobi path.
        key = tuple(tuple(row) for row in k)
        cached = EIGH_CACHE.get(key)
        if cached is not None:
            ev, u = cached
        else:
            ev, u = jacobi_eigh(matmul(k, transpose(k)))
            EIGH_CACHE[key] = (ev, u)
    else:
        ev, u = jacobi_eigh(matmul(k, transpose(k)))
    gq = matmul(qkt, u)
    steps = sorted(set(x // C for x in pos))
    out = {}
    for st in steps:
        w = [0.0] * m
        for g in gammas:
            disc = 1.0 if g == 1.0 else g ** st
            if disc == 0.0 or not math.isfinite(disc):
                continue
            lam_eff = (LAM0 * (1.0 - g * disc) / (1.0 - g) / disc
                       if g != 1.0 else LAM0)
            if not math.isfinite(lam_eff) or lam_eff > 1e200:
                continue
            inv = 1.0 / len(gammas)
            for i in range(m):
                w[i] += inv / (max(ev[i], 0.0) + lam_eff)
        if FAST:
            # accuracy reads only row i at step pos[i] // C.
            out[st] = {}
            for i, row in enumerate(gq):
                if pos[i] // C == st:
                    weighted = [a * b for a, b in zip(row, w)]
                    out[st][i] = [SUMPROD(weighted, col) if SUMPROD else
                                  sum(map(mul, weighted, col)) for col in u]
        else:
            out[st] = matmul([[a * b for a, b in zip(row, w)] for row in gq], transpose(u))
    return out


def accuracy(coefs, pos, labels, y):
    """argmax over the 256-code alphabet."""
    hit = 0
    m = len(y)
    for qi in range(m):
        st = pos[qi] // C
        cm = coefs[st]
        scores = {}
        for wi in range(m):
            c = labels[wi]
            scores[c] = scores.get(c, 0.0) + cm[qi][wi]
        best_score, best_code = 0.0, 256
        for c in range(256):
            s = scores.get(c, 0.0)
            if s > best_score or (s == best_score and c < best_code):
                best_score, best_code = s, c
        if best_code == y[qi]:
            hit += 1
    return hit


# ---------------------------------------------------------------------------
# Episode generation
# ---------------------------------------------------------------------------

def make_episode(rng, n, d=D):
    m = n * n
    F = frame(rng, d, 2 * n)
    keys = [[F[i][c] + F[n + j][c] for c in range(d)]
            for i in range(n) for j in range(n)]
    codes = rng.sample(range(256), n)
    xor = [i ^ j for i in range(n) for j in range(n)]
    wperm = list(range(m))
    rng.shuffle(wperm)
    rperm = list(range(m))
    rng.shuffle(rperm)
    x = [keys[i] for i in wperm]
    z = [keys[i] for i in rperm]
    labels = [codes[xor[i]] for i in wperm]
    y = [codes[xor[i]] for i in rperm]
    dp = list(range(m))
    rng.shuffle(dp)
    shuf = [labels[i] for i in dp]
    shift = rng.randint(1, n - 1)
    changed = [codes[(xor[wperm[wi]] + shift) % n] for wi in range(m)]
    codes2 = rng.sample(range(256), n)
    cross = [codes2[xor[i]] for i in wperm]
    return dict(m=m, n=n, F=F, keys=keys, codes=codes, xor=xor,
                wperm=wperm, rperm=rperm, x=x, z=z, labels=labels, y=y,
                shuf=shuf, changed=changed, cross=cross,
                wp=list(range(m)),
                rp=[round(2049 + (4095 - 2049) * i / (m - 1)) for i in range(m)],
                rpfar=[FAR_BASE + i for i in range(m)])


# ---------------------------------------------------------------------------
# Part 2: factorial
# ---------------------------------------------------------------------------

PART2_KINDS = (
    "linear_rope",
    "naive_roll_rope",
    "naive_roll_nope",
    "hermitian_pair4_rope",
    "hermitian_group8_rope",
    "hermitian_group8_64_rope",
    "hermitian_sym_only_rope",
    "hermitian_anti_only_rope",
)


def run_factorial(episodes=EPISODES):
    res = {}
    for n in (2, 4, 8):
        rng = random.Random(SEED)
        eps = [make_episode(rng, n) for _ in range(episodes)]
        m = n * n
        tot = episodes * m
        for kind in PART2_KINDS:
            fr = KIND_FREQS[kind]
            sc = KIND_SCALE.get(kind, 1.0)
            hits = {"near": 0, "far": 0, "far_nd": 0,
                    "shuffle": 0, "deranged": 0, "cross": 0}
            for ep in eps:
                k = [addressed(xx, t, kind, fr, sc) for xx, t in zip(ep["x"], ep["wp"])]
                qn = [addressed(zz, t, kind, fr, sc) for zz, t in zip(ep["z"], ep["rp"])]
                qf = [addressed(zz, t, kind, fr, sc) for zz, t in zip(ep["z"], ep["rpfar"])]
                cn = ridge_coeffs(qn, k, ep["rp"], GAMMA)
                cf = ridge_coeffs(qf, k, ep["rpfar"], GAMMA)
                cf_nd = ridge_coeffs(qf, k, ep["rpfar"], GAMMA_NODECAY)
                hits["near"] += accuracy(cn, ep["rp"], ep["labels"], ep["y"])
                hits["far"] += accuracy(cf, ep["rpfar"], ep["labels"], ep["y"])
                hits["far_nd"] += accuracy(cf_nd, ep["rpfar"], ep["labels"], ep["y"])
                hits["shuffle"] += accuracy(cn, ep["rp"], ep["shuf"], ep["y"])
                hits["deranged"] += accuracy(cn, ep["rp"], ep["changed"], ep["y"])
                hits["cross"] += accuracy(cn, ep["rp"], ep["cross"], ep["y"])
            res[(n, kind)] = {key: round(100.0 * v / tot, 2) for key, v in hits.items()}
    return res


def measure_drift(episodes=2):
    """Exact max |phi(R(t)x) - phi(x)| over all write keys of early episodes."""
    out = {}
    for n in (2, 4, 8):
        rng = random.Random(SEED)
        eps = [make_episode(rng, n) for _ in range(episodes)]
        keys = [xx for ep in eps for xx in ep["x"]]
        for kind in PART2_KINDS + ("fault_untied_freq", "fault_scaled_rope"):
            fr = KIND_FREQS[kind]
            sc = KIND_SCALE.get(kind, 1.0)
            for t in (4095, FAR_BASE):
                dmax = 0.0
                for xx in keys:
                    a = addressed(xx, 0, kind, fr, sc)
                    b = addressed(xx, t, kind, fr, sc)
                    for u, v in zip(a, b):
                        dv = abs(u - v)
                        if dv > dmax:
                            dmax = dv
                out[(n, kind, t)] = dmax
    return out


def measure_raw_scaled_drift(episodes=2):
    """Raw unnormalized max |phi(1.01*R(t)x) - phi(x)| for fault_scaled_rope.

    The uniform scalar 1.01 scales every bilinear feature by 1.01^2, which
    post-lift unit() cancels; checking raw phi drift exposes the violation.
    """
    out = {}
    sc = KIND_SCALE["fault_scaled_rope"]
    for n in (2, 4, 8):
        rng = random.Random(SEED)
        eps = [make_episode(rng, n) for _ in range(episodes)]
        keys = [xx for ep in eps for xx in ep["x"]]
        for t in (4095, FAR_BASE):
            dmax = 0.0
            for xx in keys:
                z0 = unit(xx)
                a = phi_pair4(z0)
                b = phi_pair4(rotate(z0, phase(t, FREQS_PAIR4), sc))
                for u, v in zip(a, b):
                    dv = abs(u - v)
                    if dv > dmax:
                        dmax = dv
            out[(n, t)] = dmax
    return out


# ---------------------------------------------------------------------------
# Part 3: valid counterfactual decoys
# ---------------------------------------------------------------------------

def latin_square(n, kind):
    if kind == "xor":
        return [[i ^ j for j in range(n)] for i in range(n)]
    if kind == "cyclic":
        return [[(i + j) % n for j in range(n)] for i in range(n)]
    raise ValueError(kind)


def marginals(sq):
    n = len(sq)
    rows = [[0] * n for _ in range(n)]
    cols = [[0] * n for _ in range(n)]
    vals = [0] * n
    for i in range(n):
        for j in range(n):
            c = sq[i][j]
            rows[i][c] += 1
            cols[j][c] += 1
            vals[c] += 1
    return rows, cols, vals


def intercalates(sq):
    n = len(sq)
    out = []
    for i1 in range(n):
        for i2 in range(i1 + 1, n):
            for j1 in range(n):
                for j2 in range(j1 + 1, n):
                    if (sq[i1][j1] == sq[i2][j2] and sq[i1][j2] == sq[i2][j1]
                            and sq[i1][j1] != sq[i1][j2]):
                        out.append((i1, i2, j1, j2))
    return out


def swapped_labels(ep, sq, swaps, alphabet=None):
    """Build write labels from square sq, applying intercalate swaps to codes."""
    n = ep["n"]
    table = [list(row) for row in sq]
    for (i1, i2, j1, j2) in swaps:
        a = table[i1][j1]
        b = table[i1][j2]
        table[i1][j1] = b
        table[i2][j2] = b
        table[i1][j2] = a
        table[i2][j1] = a
    base = ep["codes"] if alphabet is None else alphabet
    return [base[table[i][j]] for i in range(n) for j in range(n)]


def run_counterfactuals(episodes=EPISODES):
    out = {}
    best = "hermitian_group8_rope"
    fr = KIND_FREQS[best]
    for n in (4, 8):
        sq_x = latin_square(n, "xor")
        sq_c = latin_square(n, "cyclic")
        mx, mc = marginals(sq_x), marginals(sq_c)
        inter_x = intercalates(sq_x)
        inter_c = intercalates(sq_c)
        check("latin_marginal_match_n%d" % n, mx == mc)
        check("latin_intercalate_structure_differs_n%d" % n,
              len(inter_x) != len(inter_c),
              "xor=%d cyclic=%d" % (len(inter_x), len(inter_c)))
        # exact agreement rate between XOR and cyclic squares
        agree = sum(1 for i in range(n) for j in range(n)
                    if sq_x[i][j] == sq_c[i][j]) / float(n * n)
        rng = random.Random(SEED)
        eps = [make_episode(rng, n) for _ in range(episodes)]
        m = n * n
        tot = episodes * m
        h_own = h_cross = h_lin_own = h_lin_cross = 0
        h_leak = h_sep = 0
        h_inter1 = h_inter2 = h_inter1_marg = 0
        for ep in eps:
            k = [addressed(xx, t, best, fr) for xx, t in zip(ep["x"], ep["wp"])]
            q = [addressed(zz, t, best, fr) for zz, t in zip(ep["z"], ep["rp"])]
            c = ridge_coeffs(q, k, ep["rp"], GAMMA)
            # labels indexed by key id (i*n+j), then permuted by wperm/rperm
            lab_x = swapped_labels(ep, sq_x, [])
            lab_c = swapped_labels(ep, sq_c, [])
            lab_x_perm = [lab_x[i] for i in ep["wperm"]]
            lab_c_query = [lab_c[i] for i in ep["rperm"]]
            h_own += accuracy(c, ep["rp"], lab_x_perm, ep["y"])
            h_cross += accuracy(c, ep["rp"], lab_x_perm, lab_c_query)
            # additive-only (linear_rope) control on both squares
            kl = [addressed(xx, t, "linear_rope", FREQS_ORIG)
                  for xx, t in zip(ep["x"], ep["wp"])]
            ql = [addressed(zz, t, "linear_rope", FREQS_ORIG)
                  for zz, t in zip(ep["z"], ep["rp"])]
            cl = ridge_coeffs(ql, kl, ep["rp"], GAMMA)
            h_lin_own += accuracy(cl, ep["rp"], lab_x_perm, ep["y"])
            h_lin_cross += accuracy(cl, ep["rp"], lab_x_perm, lab_c_query)
            # disjoint alphabets: zero-leakage separation of Z_n vs Z_2^k tables
            avail = sorted(set(range(256)) - set(ep["codes"]))
            codes_b = rng.sample(avail, n)
            check("disjoint_alphabets_n%d_ep" % n,
                  len(set(codes_b)) == n and set(codes_b).isdisjoint(set(ep["codes"])))
            lab_b_query = [codes_b[sq_c[i // n][i % n]] for i in ep["rperm"]]
            h_leak += accuracy(c, ep["rp"], lab_x_perm, lab_b_query)
            h_sep += accuracy(c, ep["rp"], lab_x_perm, ep["y"])
            # 1 intercalate swap (4 corrupted cells): ceiling 1 - 4/m
            sw1 = [inter_x[0]]
            lab1 = swapped_labels(ep, sq_x, sw1)
            lab1_perm = [lab1[i] for i in ep["wperm"]]
            h_inter1 += accuracy(c, ep["rp"], lab1_perm, ep["y"])
            # marginals preserved under the 2x2 trade
            sw1_sq = [list(row) for row in sq_x]
            i1, i2, j1, j2 = sw1[0]
            a, b = sq_x[i1][j1], sq_x[i1][j2]
            sw1_sq[i1][j1] = b
            sw1_sq[i2][j2] = b
            sw1_sq[i1][j2] = a
            sw1_sq[i2][j1] = a
            check("intercalate_marginals_n%d_ep" % n, marginals(sw1_sq) == mx)
            h_inter1_marg += accuracy(c, ep["rp"], lab1_perm,
                                      [lab1[i] for i in ep["rperm"]])
            # 2 disjoint intercalate swaps (8 corrupted cells)
            sw2 = [inter_x[0], inter_x[1]]
            cells = set()
            for (a1, a2, b1, b2) in sw2:
                cells.update(((a1, b1), (a2, b2), (a1, b2), (a2, b1)))
            if len(cells) == 8:
                lab2 = swapped_labels(ep, sq_x, sw2)
                lab2_perm = [lab2[i] for i in ep["wperm"]]
                h_inter2 += accuracy(c, ep["rp"], lab2_perm, ep["y"])
            else:
                h_inter2 = -1
        ceiling1 = 100.0 * (m - 4) / m
        ceiling2 = 100.0 * (m - 8) / m
        acc1 = 100.0 * h_inter1 / tot
        acc1_marg = 100.0 * h_inter1_marg / tot
        acc2 = 100.0 * h_inter2 / tot
        out[n] = dict(
            marginals_identical=True,
            intercalates_xor=len(inter_x), intercalates_cyclic=len(inter_c),
            agreement_exact=round(100.0 * agree, 2),
            own=round(100.0 * h_own / tot, 2),
            cross=round(100.0 * h_cross / tot, 2),
            lin_own=round(100.0 * h_lin_own / tot, 2),
            lin_cross=round(100.0 * h_lin_cross / tot, 2),
            leak=round(100.0 * h_leak / tot, 2),
            separation=round(100.0 * h_sep / tot, 2),
            inter1=round(acc1, 2), inter1_write=round(acc1_marg, 2),
            ceiling1=round(ceiling1, 2),
            inter2=round(acc2, 2), ceiling2=round(ceiling2, 2),
        )
        check("cross_square_matches_agreement_n%d" % n,
              abs(out[n]["cross"] - out[n]["agreement_exact"]) <= 0.01,
              str(out[n]))
        check("zero_leakage_n%d" % n, out[n]["leak"] == 0.0, str(out[n]))
        check("intercalate_ceiling_n%d" % n,
              abs(acc1 - ceiling1) <= 0.01,
              "acc=%.2f ceiling=%.2f" % (acc1, ceiling1))
        check("intercalate_marginal_trade_n%d" % n,
              abs(acc1_marg - 100.0) <= 0.01,
              "acc_marg=%.2f" % acc1_marg)
    return out


# ---------------------------------------------------------------------------
# Part 4: planted fault injection
# ---------------------------------------------------------------------------

def run_faults(episodes=EPISODES):
    out = {}
    n = 8
    m = n * n
    rng = random.Random(SEED)
    eps = [make_episode(rng, n) for _ in range(episodes)]
    tot = episodes * m

    def eval_kind(kind, q_side=False, key_episode_offset=0, labels_override=None):
        fr = KIND_FREQS[kind]
        sc = KIND_SCALE.get(kind, 1.0)
        hits = 0
        hit_a = 0
        eps_keys = eps if key_episode_offset == 0 else eps[key_episode_offset:] + eps[:key_episode_offset]
        for ei, ep in enumerate(eps):
            ke = eps_keys[ei]
            k = [addressed(xx, t, kind, fr, sc) for xx, t in zip(ke["x"], ep["wp"])]
            q = [addressed(zz, t, kind, fr, sc, -1.0 if q_side else 1.0, q_side)
                 for zz, t in zip(ep["z"], ep["rp"])]
            c = ridge_coeffs(q, k, ep["rp"], GAMMA)
            lab = ep["labels"] if labels_override is None else labels_override(ep)
            hits += accuracy(c, ep["rp"], lab, ep["y"])
            if kind in ("hermitian_anti_only_rope", "fault_chirality_anti"):
                hit_a += accuracy(c, ep["rp"], lab, ep["y"])
        return round(100.0 * hits / tot, 2), round(100.0 * hit_a / tot, 2)

    # Fault 1: untied frequencies -> invariance fails + accuracy collapses
    dr2 = measure_drift(episodes=2)
    base_acc = out.setdefault("base_group8", eval_kind("hermitian_group8_rope")[0])
    f1_acc = eval_kind("fault_untied_freq")[0]
    d1 = dr2[(8, "fault_untied_freq", 4095)]
    out["fault1_untied_freq"] = dict(accuracy=f1_acc, drift_4095=d1,
                                     detected=(d1 > 1e-6 and base_acc - f1_acc > 50.0))
    check("fault1_detected", out["fault1_untied_freq"]["detected"], str(out["fault1_untied_freq"]))

    # Fault 2: drop cross-terms / linear-only ablation -> ~1/n
    f2_acc = eval_kind("linear_rope")[0]
    out["fault2_linear_only"] = dict(accuracy=f2_acc,
                                     detected=(f2_acc <= 1.0 / n * 100 + 3.0))
    check("fault2_detected", out["fault2_linear_only"]["detected"], str(out["fault2_linear_only"]))

    # Fault 3: sign-corrupted a_r on query only -> a_r-channel accuracy drops
    anti_base, _ = eval_kind("hermitian_anti_only_rope")
    anti_bad, _ = eval_kind("fault_chirality_anti", q_side=True)
    pair_base, _ = eval_kind("hermitian_pair4_rope")
    pair_bad, _ = eval_kind("fault_chirality_pair4", q_side=True)
    out["fault3_chirality"] = dict(anti_base=anti_base, anti_bad=anti_bad,
                                   pair_base=pair_base, pair_bad=pair_bad,
                                   detected=(anti_base - anti_bad > 30.0
                                             and pair_base - pair_bad > 30.0))
    check("fault3_detected", out["fault3_chirality"]["detected"], str(out["fault3_chirality"]))

    # Fault 4: non-orthogonal RoPE scaling 1.01*R -> exact-Q invariance fails
    # post-lift unit() cancels the uniform 1.01^2 bilinear factor, so check
    # raw unnormalized feature drift != 0.
    raw_d4 = measure_raw_scaled_drift(episodes=2)
    d4 = raw_d4[(8, 4095)]
    out["fault4_scaled_rope"] = dict(raw_drift_4095=d4, raw_drift_1e6=raw_d4[(8, FAR_BASE)],
                                     normalized_drift_4095=dr2[(8, "fault_scaled_rope", 4095)],
                                     detected=(d4 > 1e-6))
    check("fault4_detected", out["fault4_scaled_rope"]["detected"], str(out["fault4_scaled_rope"]))

    # Fault 5: wrong-episode key basis swap -> ~1/n random-code lookup
    f5_acc, _ = eval_kind("hermitian_group8_rope", key_episode_offset=1)
    out["fault5_wrong_episode"] = dict(accuracy=f5_acc,
                                       detected=(f5_acc <= 100.0 / n + 3.0
                                                 and base_acc - f5_acc > 50.0))
    check("fault5_detected", out["fault5_wrong_episode"]["detected"], str(out["fault5_wrong_episode"]))

    # Fault 6: corrupted intercalate count (2 swaps = 8 cells) -> ceiling check detects
    sq = latin_square(n, "xor")
    ints = intercalates(sq)
    sw2 = [ints[0], ints[1]]
    cells = set()
    for (a1, a2, b1, b2) in sw2:
        cells.update(((a1, b1), (a2, b2), (a1, b2), (a2, b1)))
    f6_acc, _ = eval_kind("hermitian_group8_rope",
                          labels_override=lambda ep: [
                              swapped_labels(ep, sq, sw2)[i] for i in ep["wperm"]])
    ceiling1 = 100.0 * (m - 4) / m
    ceiling2 = 100.0 * (m - 8) / m
    out["fault6_intercalate_count"] = dict(accuracy=f6_acc, corrupted_cells=len(cells),
                                           expected_ceiling_1swap=round(ceiling1, 2),
                                           actual_ceiling_2swaps=round(ceiling2, 2),
                                           deviation=round(ceiling1 - f6_acc, 2),
                                           detected=(len(cells) == 8 and
                                                     abs(f6_acc - ceiling2) <= 0.01 and
                                                     ceiling1 - f6_acc > 4.0 / m * 100 - 0.5))
    check("fault6_detected", out["fault6_intercalate_count"]["detected"],
          str(out["fault6_intercalate_count"]))
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    global FAST
    ap = argparse.ArgumentParser(
        description="Paired-RoPE Hermitian Lift verification (stdlib only).")
    ap.add_argument("--fast", action="store_true",
                    help="CI smoke: %d episodes plus exact eigendecomposition caching"
                         % EPISODES_FAST)
    ap.add_argument("--full", action="store_true",
                    help="full %d episodes, reference sweep" % EPISODES)
    args = ap.parse_args()
    if args.fast and args.full:
        ap.error("choose --fast or --full, not both")
    FAST = args.fast
    eps_n = EPISODES_FAST if FAST else EPISODES
    if FAST:
        print("MODE=fast episodes=%d" % eps_n)
    p1 = exact_part1()
    if p1 != 337:
        raise AssertionError(f"Expected 337 exact checks, got {p1}")
    print("PART1 exact_fraction_checks=%d" % p1)
    fac = run_factorial(episodes=eps_n)
    for n in (2, 4, 8):
        for kind in PART2_KINDS:
            r = fac[(n, kind)]
            print("PART2 n=%d %-24s near=%6.2f far=%6.2f far_nd=%6.2f shuf=%6.2f der=%6.2f cross=%6.2f"
                  % (n, kind, r["near"], r["far"], r["far_nd"],
                     r["shuffle"], r["deranged"], r["cross"]))
    dr = measure_drift()
    for n in (2, 4, 8):
        best = "hermitian_group8_64_rope"
        result = fac[n, best]
        if result["near"] != 100.0 or result["far_nd"] != 100.0:
            raise AssertionError(f"XOR accuracy n={n}: {result}")
        for t in (4095, FAR_BASE):
            if not dr[n, best, t] <= 1e-14:
                raise AssertionError(f"Drift n={n} t={t}: {dr[n, best, t]}")
        for kind in PART2_KINDS + ("fault_untied_freq", "fault_scaled_rope"):
            print("DRIFT n=%d %-24s t4095=%.3e t1e6=%.3e"
                  % (n, kind, dr[(n, kind, 4095)], dr[(n, kind, FAR_BASE)]))
    rdr = measure_raw_scaled_drift()
    for n in (2, 4, 8):
        print("DRIFT_RAW n=%d %-24s t4095=%.3e t1e6=%.3e"
              % (n, "fault_scaled_rope", rdr[(n, 4095)], rdr[(n, FAR_BASE)]))
    cf = run_counterfactuals(episodes=eps_n)
    for n in (4, 8):
        if (cf[n]["own"] != 100.0 or cf[n]["separation"] != 100.0
                or cf[n]["inter2"] != cf[n]["ceiling2"]):
            raise AssertionError(f"Counterfactual n={n}: {cf[n]}")
        print("PART3 n=%d %s" % (n, json.dumps(cf[n], sort_keys=True)))
    faults = run_faults(episodes=eps_n)
    print("PART4 %s" % json.dumps(faults, sort_keys=True))
    print("TOTAL_CHECKS=%d" % len(CHECKS))
    # hash of this script for 3-mode R4 verification
    here = os.path.abspath(__file__)
    with open(here, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    print("SCRIPT_SHA256=%s" % sha)


if __name__ == "__main__":
    main()
