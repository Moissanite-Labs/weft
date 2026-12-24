"""Causal chunked ridge updates with per-head exponential decay.

Pure standard library. Vectors are lists of floats, matrices are lists of rows.
The chunked path matches the explicit Gram-sum oracle in test_fast_weights.py.
"""

GAMMA = (0.25, 0.70, 0.96)
CHUNK = 128
LAMBDA = 0.01


def require(condition, message):
    if not condition:
        raise ValueError(message)


def zeros(rows, cols):
    return [[0.0] * cols for _ in range(rows)]


def eye(n):
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


def transpose(a):
    return [list(col) for col in zip(*a)]


def scale(a, s):
    return [[s * x for x in row] for row in a]


def add(a, b):
    require(len(a) == len(b) and all(len(x) == len(y) for x, y in zip(a, b)), "shape")
    return [[x + y for x, y in zip(rx, ry)] for rx, ry in zip(a, b)]


def matmul(a, b):
    require(len(a[0]) == len(b), "shape")
    bt = transpose(b)
    return [[sum(x * y for x, y in zip(row, col)) for col in bt] for row in a]


def solve_spd(a, b):
    """Solve A X = B for symmetric positive definite A by Cholesky."""
    n = len(a)
    require(n == len(a[0]) and n == len(b), "shape")
    lower = zeros(n, n)
    for i in range(n):
        for j in range(i + 1):
            s = a[i][j] - sum(lower[i][k] * lower[j][k] for k in range(j))
            if i == j:
                require(s > 0.0, "not positive definite")
                lower[i][j] = s ** 0.5
            else:
                lower[i][j] = s / lower[j][j]

    # Forward substitution: lower Y = B.
    y = zeros(n, len(b[0]))
    for i in range(n):
        for c in range(len(b[0])):
            s = b[i][c] - sum(lower[i][k] * y[k][c] for k in range(i))
            y[i][c] = s / lower[i][i]

    # Back substitution: lower.T X = Y.
    x = zeros(n, len(b[0]))
    for i in range(n - 1, -1, -1):
        for c in range(len(b[0])):
            s = y[i][c] - sum(lower[k][i] * x[k][c] for k in range(i + 1, n))
            x[i][c] = s / lower[i][i]
    return x


def half_life(gamma, chunk=CHUNK):
    """Write chunks until an old state decays to half its weight."""
    require(0.0 < gamma < 1.0, "gamma range")
    import math

    return math.log(0.5) / math.log(gamma) * chunk


def multi_scale_decay(heads, gammas=GAMMA):
    """Assign one decay factor per head, cycling through the multi-scale tuple."""
    require(len(gammas) > 0 and all(0.0 < g < 1.0 for g in gammas), "gamma range")
    return [gammas[i % len(gammas)] for i in range(heads)]


def explicit_oracle(q, k, v, gamma, chunk=CHUNK, lam=LAMBDA):
    """Independent Gram-sum reference. Chunk j reads chunks 0..j-1 only."""
    require(0.0 < gamma < 1.0 and chunk > 0 and lam > 0.0, "parameters")
    d = len(k[0])
    dv = len(v[0])
    n = len(q)
    require(len(k) == n and len(v) == n and n > 0 and n % chunk == 0, "sequence length")
    chunks = [
        (q[s : s + chunk], k[s : s + chunk], v[s : s + chunk])
        for s in range(0, n, chunk)
    ]
    grams = [matmul(transpose(ki), ki) for _, ki, _ in chunks]
    crosses = [matmul(transpose(ki), vi) for _, ki, vi in chunks]
    out = []
    for j, (qj, _, _) in enumerate(chunks):
        if j == 0 or j == len(chunks) - 1:
            out.extend(zeros(len(qj), dv))
            continue
        a = scale(eye(d), lam * sum(gamma**t for t in range(j + 1)))
        b = zeros(d, dv)
        for h in range(j):
            a = add(a, scale(grams[h], gamma ** (j - h)))
            b = add(b, scale(crosses[h], gamma ** (j - h)))
        out.extend(matmul(qj, solve_spd(a, b)))
    return out


def streaming_ridge(q, k, v, gamma=0.96, chunk=CHUNK, lam=LAMBDA):
    """Chunked causal ridge with discounted state and chunk-boundary reads.

    The first chunk and the trailing write chunk are masked, matching the
    boundary mixer evaluated in receipts.json. State at read of chunk j is
    A_j = sum_{h<j} gamma^(j-h) K_h^T K_h + lam * sum_{t=0..j} gamma^t I
    and B_j = sum_{h<j} gamma^(j-h) K_h^T V_h.
    """
    require(0.0 < gamma < 1.0 and chunk > 0 and lam > 0.0, "parameters")
    d = len(k[0])
    dv = len(v[0])
    n = len(q)
    require(len(k) == n and len(v) == n and n > 0 and n % chunk == 0, "sequence length")

    g_acc = zeros(d, d)
    r_acc = lam
    b_acc = zeros(d, dv)
    out = []
    for start in range(0, n, chunk):
        qi, ki, vi = q[start : start + chunk], k[start : start + chunk], v[start : start + chunk]
        if start > 0:
            a = add(g_acc, scale(eye(d), r_acc))
            out.extend(matmul(qi, solve_spd(a, b_acc)))
        else:
            out.extend(zeros(len(qi), dv))
        gram = matmul(transpose(ki), ki)
        cross = matmul(transpose(ki), vi)
        g_acc = scale(add(g_acc, gram), gamma)
        r_acc = lam + gamma * r_acc
        b_acc = scale(add(b_acc, cross), gamma)
    # The trailing write chunk has no following query chunk.
    for i in range(n - chunk, n):
        out[i] = [0.0] * dv
    return out
