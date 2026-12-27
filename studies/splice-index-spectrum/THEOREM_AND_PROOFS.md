# Theorems and proofs

This file states each result, proves it in words, and names the Lean theorem that checks it. Section 10 lists which parts Lean does not check. The Lean library is in `lean/SpliceIndexSpectrum/`, in the namespace `SpliceIndex`.

## 1. Setup

**Host.** A host is a layer `f(a) = C relu(W a)`. It has `n >= 1` hidden rows and `m >= 1` outputs. The readout `C` is frozen and has no zero column.

**Anchors.** Fix a finite nonempty set `A` of distinct points. With a bias, a point `x` enters as `a = (x, 1)`. Without a bias it enters as it is. Affine dependence of the points is linear dependence of the vectors `(x, 1)`.

**Edits and safety.** An edit is a matrix added to `W`. A family is a finite list of edits, and repeats are allowed. A family is safe if adding all its members leaves `f` unchanged at every anchor.

**Splice index.** `H(W, C, A)` is the least `k >= 1` with this property: for every family, if all its subfamilies of size at most `k` are safe, then all its subfamilies are safe. If no `k` works, `H = inf`. Edits are arbitrary real matrices unless a limit is stated.

A minimal failure is an unsafe family whose proper subfamilies are all safe. So `H` is the least upper bound of the sizes of minimal failures. If the sizes are unbounded, `H = inf`. If there is no minimal failure of size 2 or more, `H = 1`.

**Kernel form.** Let `u` be the preactivation at an anchor after an edit and `z` the one before it. The edit is safe at that anchor exactly when `relu(u) - relu(z)` lies in `ker C`.

## 2. Theorem 1, independent anchors

**Theorem 1a.** Let `a` be one nonzero anchor and `z = W a`. Let `P` be the rows with `z > 0` and `Z` the rows with `z = 0`. Let `R` be the set of `y` in `ker C` with `y >= 0` on `Z`.

- `H = inf` exactly when one of three obstructions holds. Some `z_j < 0`. Or some `y` in `R` is negative somewhere on `P`. Or `R` has a nonzero `y >= 0` supported in `Z`.
- `H = 1` exactly when `z >= 0` and `R = {0}`.
- `H = 2` in every other case.

**Theorem 1b.** For linearly independent anchors, `H` is the largest of the values at the single anchors. The values that occur are exactly 1, 2 and `inf`.

Lean: `index_infinite_iff`, `index_one_iff`, `index_two_iff`, `independent_suffices_iff`, `independent_spectrum`.

**Proof, a negative row.** Suppose `z_j < 0`. Take `p` equal edits that only raise row `j`. Choose the step so that `p-1` of them stay at or below zero and `p` of them pass zero. Only the full family changes an activation. Column `j` of `C` is not zero, so this is a minimal failure of size `p`.

**A falling direction.** Now let `z >= 0`, and let `y` in `R` be negative somewhere on `P`. Move along `z + t y`. Let `t*` be the first time a positive row reaches zero. Up to `t*` the change of the activations is `t y`, which is safe.

Just after `t*` the change is `t y + (t - t*) r`. Here `r >= 0` is nonzero, is supported on the rows that hit zero at `t*`, and satisfies `z = t* r` there. If `C r` is not zero, split a total time just above `t*` into `p` equal steps. Only the full family fails.

**A positive kernel vector.** The remaining cases give a nonzero `r >= 0` in `ker C` with support `T`, and `z = c r` on `T` for some `c >= 0`. The third obstruction is the case `c = 0`. Pick `j` in `T` and `p >= 2`.

Use `p-1` copies of the edit that adds `r`. Add one more edit that brings `T` to `-p r`, except that row `j` goes to `-(p - 3/2) r_j`. The copies alone are safe.

With the extra edit and `k` copies, all rows in `T` stay below zero for `k <= p-2`. The change is then `-c r`, which is safe. For `k = p-1` only row `j` is positive, with value `r_j / 2`. This adds a nonzero multiple of column `j`, so the full family fails.

**No obstruction.** Let `z >= 0` and assume none of the three holds. Let `x` be a safe edit of the preactivation and `g` its change of the activations. Then `g` is in `R`, so `g >= 0` everywhere. Hence `x = g >= 0` on `P`, and `g = max(x, 0)` on `Z`.

Suppose all members and pairs of a family are safe. If two members had opposite signs at a row in `Z`, then the pair's change would be the sum of the two changes minus some `s >= 0`. This `s` is nonzero and supported in `Z`. Safety puts `s` in `ker C`, which is the third obstruction.

So signs agree on `Z`, changes add up, and every subfamily is safe. This gives `H <= 2`.

**Index one or two.** If `R = {0}`, safe edits have `x = 0` on `P` and `x <= 0` on `Z`. Their sums have the same form, so `H = 1`.

If `R` has a nonzero `y`, then `y >= 0`. If `y` were zero on `Z`, then `-y` would be in `R` and negative on `P`. So `y_j > 0` for some `j` in `Z`. The edits `y` and `-y_j e_j` are safe alone. Together they change the output by `-y_j` times column `j`. So `H = 2`.

**Several anchors.** Independence lets us prescribe the edit at each anchor separately. A failure at one anchor extends by zero to the others. Checks at single anchors combine for any anchors. This gives the maximum.

**All three values occur.** Take `w` positive on all anchors. The host `W = (w)`, `C = [1]` has index 1. The host `W = (w; 0)`, `C = [1, -1]` has index 2. The next lemma gives `inf`.

**Lemma 2.1.** If some anchor is nonzero, then 1 and `inf` occur, independent or not. Lean: `one_and_infinity_occur`.

**Proof.** For `inf`, take `w` with `w a > 0` at some anchor `a`, and `W = (w; 2w)`, `C = [1, -1]`. Use `p >= 2` copies of the edit that adds `-w/(p-1)` to both rows. After `k` copies the rows are `(1-c)w` and `(2-c)w` with `c = k/(p-1)`.

For `c <= 1` the output stays `-relu(w a)` at every anchor. For `k = p` we have `1 < c <= 2`, and at `a` the output is `-(2-c) w a`, which differs. For 1, take one row that is positive on a basis chosen from the anchors, with `C = [1]`. A safe edit vanishes on the basis, so it vanishes on all anchors.

## 3. Theorem 2, layers with a bias

**Theorem 2.** Let `A` be a finite nonempty set of distinct points and let the layer have a bias. Consider all widths, output sizes, weights and readouts without zero columns.

- If `A` is affinely independent, the values of `H` are exactly 1, 2 and `inf`.
- If `A` is affinely dependent, the values of `H` are all positive integers and `inf`.

For rational points the hosts and the failing edits can be chosen with integer entries. The bound `H <= h` still holds against all real edits.

The first part is Theorem 1. For the second part, 1 and `inf` are Lemma 2.1. What remains is to build a host with `H = h` for each `h >= 2`. This is a hand proof. Lean checks it only at the hosts listed in Section 7.

### 3.1 The host

Put `N = h - 1`. A coloop is an anchor outside the span of the others. Delete all coloops. The rest is the core. It is not empty, and each core anchor lies in the span of the other core anchors. Let `V` be the vertices of its convex hull and `U` the space of affine functions on the core.

**Moving vertices.** Join two vertices if they lie in a common minimal dependence of vertices. Also join them if they are the ends of a hull edge with a core anchor strictly inside. Let `P` be one connected component. Let `D0` be the functions in `U` that vanish on the other vertices.

The spans of different components are independent, so functions in `D0` restrict to all linear functions on the span of `P`. Any two members of `P` can be given arbitrary values.

**Rows.** A row is a pair `(z, d)` with `z` in `U` and `d` in `D0`. Its path is `F_t = relu(z + t d)` for `t = 0, ..., N`. List each row twice. Let `K` be the span of the columns of `F_t - F_0`, over all `t >= 1` and all anchors. Let the rows of `C` be a basis of the vectors orthogonal to `K`.

Then `ker C = K`. The difference of two twin rows is orthogonal to `K`, so `C` has no zero column. The repeated edit `D` adds `d` to each row. By construction `t` copies of `D` are safe for `t <= N`.

**What safety gives.** For a safe edit there are matrices `B_1, ..., B_N`, shared by all rows, that express the change of the activations through the columns of `F_t - F_0`. Put `B_0 = I - B_1 - ... - B_N` and `Phi(f) = sum B_t f(t)`. Then the new activations of a row are `R = Phi(path)`. Also `R = relu(u)`, where `u` in `U` is the new preactivation.

For an anchor `a` and `x` in `[0, N]` write `H_a(x) = Phi((t-x)_+ e_a)` and `M_a = H_a(0)`. The function `H_a` is linear between integers, and `H_a(N) = 0`. Since the matrices sum to `I`, `Phi((x-t)_+ e_a) = H_a(x) - M_a + x e_a`.

**Second level.** Let `w` in `U` be nonnegative, and zero at the anchors that may be nonpositive on the path of `(z, d)`. List `(z + w, d)` as well. Where `w` is positive, its activation is `R(z) + w >= w > 0`. So `u = R` there. No bound on the edit is needed.

Every row below has positive starting anchors that span the core. Grid times are four points inside each interval `[s-1, s]`.

### 3.2 Integer tags

**R1.** Take all anchors positive, `d` in a basis of `D0`, both signs, and a second level. Then `u = R = z + tau(d)` with `tau(d) = Phi(t d)`. So `tau(d)` is in `U`, and it is read linearly from the edit.

**R2.** Let vertex `j` stay negative and all others stay positive, for `d` and `-d`. Then `R_j` is `tau(d)_j - d_j mu_j` for one sign and its opposite for the other, where `mu_j` is entry `j` of `M_j`. Both are nonnegative, so `tau(d)_j = mu_j d_j`.

Let `sum c_j a_j = 0` be a minimal dependence inside `P`. Since `tau(d)` is in `U`, also `sum c_j mu_j d_j = 0` for all `d` in `D0`. A minimal dependence is unique up to scale, so `mu` is constant on it.

**R3.** Let `i` in `P` have `d_i = 1` or `-1`, and let only `i` change sign, at grid time `x`. Write `p` for entry `i` of `H_i(x)` and `q = p - (mu_i - x)`. Put `S = z + tau(d)`.

- Upward: `R_i = p`, `S_i = mu_i - x`, and `u - S = H_i(x) - M_i` at the other anchors.
- Downward: `R_i = q`, `S_i = x - mu_i`, and `u - S = H_i(x)` at the other anchors.

So `p, q >= 0`. A function in `U` is fixed by its values off `i`. If both are positive, then `u_i = R_i`, and `u - S` takes the value `q` at `i` upward and `p` downward. The difference of the two functions is `M_i` off `i`, whatever `x` is. Its value at `i` is `p - q = mu_i - x`. This can hold for at most one `x`.

On each unit interval `pq` is a quadratic with at least three zeros. So `p = 0` or `q = 0` on the whole interval, and the slope of `p` there is 0 or -1. Since `p(0) = mu_i` and `p(N) = 0`, the tag `mu_i` counts the intervals of slope -1. So `mu_i` is an integer from 0 to `N`, and `p = (mu_i - x)_+`.

**Lemma 3.1.** The function `L_i(x) = H_i(x) - (mu_i - x)_+ e_i` lies in `U` and vanishes at `i`, for all `x` in `[0, N]`.

**Proof.** For grid points `x > mu_i` the downward row has `R_i = S_i > 0`, so `u - S` vanishes at `i` and equals `H_i(x)`. For `x < mu_i` the upward row shows in the same way that `H_i(x) - M_i + x e_i` is in `U` and vanishes at `i`. Interpolation extends both to `x = mu_i`. Subtracting them there shows that `M_i - mu_i e_i` is in `U`, and the claim follows.

### 3.3 Tags on a populated edge vanish together

Let `i, j` in `P` be the ends of a hull edge with anchors inside, and let `k = (1-a) i + a j` be the inner anchor nearest `i`. Suppose `mu_i = 0` and `mu_j >= 1`.

By Lemma 3.1, `H_i(x) = M_i - x v` on `[0, 1]` with `v` in `U`, `v_i = 0` and `v_k = a v_j`. In the three rows below, `i` starts at `-b` and rises with a large slope. Anchors off the edge and inner anchors stay positive. Here `b` and `e` are small positive numbers.

**E1.** Let `j` start at 1 with slope `-1/(2N)`, and let `(1-a) b = a (1 - 1/(4N))`. Then `R_k = a (1 - 2 mu_j)/(4N) - a b v_j`. This is nonnegative, so `v_j < 0`.

**E2.** Let `j` start at `e/2` with slope `-e`, and let `b` be small. Then `R_j = -b v_j > 0` and `R_i = e y`, where `y >= 0` is entry `i` of `L_j(1/2)`. Also `R_k = (1-a) R_i + a R_j - (1-a) b - a e (mu_j - 1/2)`.

If `y > 0`, then `u = R` at `i` and `j`, so `R_k = (1-a) R_i + a R_j`. The last two terms are negative, so this is false. Hence `y = 0`, and `L_j(1/2)` vanishes on the edge.

**E3.** Take the same row with `b = 0`. Now `R_k = -a e (mu_j - 1/2) < 0`. This is impossible.

So `mu_i = 0` forces `mu_j = 0`, in both directions. On `P` all tags are positive or all are zero.

### 3.4 Tag zero means no change

Let all tags on `P` be zero. Then `tau = 0`, and `H_i(x)` is in `U` and vanishes at `i`, for each `i` in `P`. Let `j` be a neighbour of `i` on the hull.

**K1, no anchor inside the edge.** Let `i` fall through zero at grid time `x`. Keep `j` negative and still, and the rest positive. Then `u = z + H_i(x)` off `j`, hence everywhere. Let `g` be entry `j` of `H_i(x)`. Then `R_j = g = relu(z_j + g)` with `z_j < 0`, so `g = 0`.

**K2, anchors inside the edge.** Let `i` fall from `x` with slope -1 while `j` rises from `-e` with a large slope. Put `G = H_i(x) - e v`, where `v = H_j(0) - H_j(1)` is in `U` and vanishes at `j`. Then `R = z + G` off `j`, and `R_j = G_j = g >= 0`. List this row for `e` and for `2e`.

On the edge `R` is affine in `e`. At `e = 0` it is positive at `i` and at the inner anchors, and at `2e` it is nonnegative. So it is positive at `e`. Hence `u = z + G` everywhere, and `g = relu(-e + g)` gives `g = 0`.

A vertex and its neighbours span the core. So `H_i(x) = 0` at all grid points, hence on `[0, N]`. Second differences at the integers give `B_t e_i = 0` for all `t >= 1`. A path differs from `z + t d` only at vertices, by multiples of `e_i` with `i` in `P` or by constants at the other vertices. So `R = F_0` on every row.

The positive starting anchors span the core, so the edit is zero on the core.

### 3.5 The index is `h`

Fix `i` in `P` and `d` with `d_i = 1`. By R1 the tag `mu_i` is linear in the edit. For a safe edit it is an integer from 0 to `N`, and it is 0 only if the edit vanishes on the core. For `D` it is 1.

**Upper bound.** Take a minimal failure on the core with more than `h` members. A member with tag 0 would vanish on the core, and dropping it would leave a smaller failure. So every tag is at least 1. Any `h` members form a safe family with tag at least `h > N`. This is a contradiction.

**Lower bound.** Copies of `D` are safe up to `N`. If `h` copies were safe, their tag would be `h > N`. So `h` copies are a minimal failure.

**Coloops.** They are independent of the core. At each coloop give the twins of every row the preactivations 1 and 0, and let `D` vanish there. Vectors of `K` agree on twins. So a kernel vector that is nonnegative on the zeros is nonnegative, and one supported on the zeros is zero. By Theorem 1 pairs are enough at a coloop, and `h >= 2`.

**Rational points.** All choices above are strict inequalities with rational data, so rational choices exist. Scaling `W` and `D` together, and `C` alone, clears denominators. This proves Theorem 2.

**A warning about the span condition.** The proof uses rows whose positive anchors span. This is enough for uniqueness but not needed. See Section 8 for a host with index 1 where they do not span.

## 4. Theorem 3, the antipodal pair

**Theorem 3.** For anchors `+1` and `-1` without a bias, and every `N >= 0`, there is an explicit integer host with index exactly `N + 1`. It has `4N + 10` hidden rows and `3N + 7` outputs. With `h = N + 1` the width is `4h + 6`. No row and no column of `C` is zero.

Lean: `spectrum`, `spectrum_rational`, `no_zero_column`, `no_zero_row`.

**The host.** Put `L = 2N + 5`. For `j < L` row `j` has weight `2 - j` and row `L + j` has weight `j - 2`. The repeated edit adds 2 to the first `L` rows and -2 to the others. Write `x_r` for the activation of row `r`. The outputs are

- `x_j - x_(L+j) - x_2 + x_(L+2)` for `j < L`, `j` not 2,
- `x_(2s) - 2 x_(2s+1) + x_(2s+2)` for `s < N + 2`,
- `x_1 + x_(L+2N+3)`.

**Proof.** Let `v` be the new weights of a safe edit. The first kind of output shows that `relu(v_j) - relu(v_(L+j))` falls by one unit with each step in `j`. The same holds for the negatives with opposite sign. The second kind makes three neighbouring samples lie on a line.

On such an interval two complementary nonnegative lines cannot both be nonzero. So on each interval one of them vanishes, and both rows follow one path value. The last output fixes the two ends. The result is that `v` equals the starting weights plus `t` copies of the edit, for one integer `t` with `0 <= t <= N`. This is `rigid` in Lean.

So a safe edit is `t` copies of the repeated edit, and `t` adds up over a family. Take a minimal failure with at least two members. Each member is safe alone, and one with `t = 0` could be dropped, so each has `t >= 1`. Any `N + 1` members would have a total of at least `N + 1`, so they cannot form a safe family. The size is therefore at most `N + 1`.

The family of `N + 1` copies attains this. At `N = 0` it is a single edit that is unsafe alone. There the only safe value is `t = 0`, and the index is 1. The host at weight scale `q` has the same index for each integer `q > 0`, which covers all rational edits.

## 5. Theorem 4, low rank

**Theorem 4a.** In Theorem 2, for each affinely dependent `A` and `h >= 2`, there is a host with `H = h` against all edits and a minimal failure made of `h` copies of one edit of rank at most 2. If the moving component has no hull edge with an anchor strictly inside, rank 1 is enough.

We do not claim that rank 2 is ever needed. This is a hand proof.

**Proof for rank 2.** Let `v0` in `U` be 1 on `P` and 0 on the other vertices. Choose `v` in `D0` positive and pairwise distinct on `P`. For each minimal dependence `sum c_i a_i = 0` in `P` and each tuple `k` of integers from 0 to `N` that is not constant, also require `sum c_i k_i v_i` not zero.

Each condition removes a proper hyperplane. Otherwise the numbers `c_i k_i` would be another dependence on the same points, and it would be a multiple of the first. That forces `k` to be constant. There are finitely many conditions, so `v` exists, and it is rational for rational data.

Now use only velocities in the span of `v0` and `v`. Two members of `P` still get arbitrary values, because the values of `v` differ. R3 gives integer tags, and `tau(v)` in `U` gives `sum c_i mu_i v_i = 0`. So tags are constant on each minimal dependence. The rest of Section 3 sets at most two vertex velocities at a time and goes through as it is. All rows of `D` lie in a space of dimension 2.

**Proof for rank 1.** Use only multiples of `v`. R1, R2 and R3 hold, and tags agree on `P` by its minimal dependences. In K1 scale `v` so that `d_i = -1`. Then `d_j <= 0`, so `j` stays negative. There is an extra term `-d_j M_j`, which lies in `U` and vanishes at `j` because all tags are zero.

The activation at `i` is now `x` plus a constant and is nonnegative on the grid. So it is positive except at one grid point at most. At the other points K1 gives `g = 0`. At least three such points remain in each interval, and `H_i` is linear there, so it vanishes. K2 is not needed.

**Theorem 4b.** Let the layer have no bias. Take finitely many rays of rank 2 in a closed half-plane, including both boundary rays. All positive integers and `inf` occur as `H`. For each `h >= 2` there is a host whose minimal failure is `h` copies of one edit of rank 1.

This is a hand proof. Lean checks one such ray set at `h = 2` and `h = 3`.

**Proof, rows.** A linear change of input and positive scaling bring the rays to `x`, `-x` and `z_i = y + c_i x` with `0 = c_0 < c_1 < ... < c_m`. If `m = 0`, the third ray is a coloop. Duplicate the rows of the antipodal host, treat `y` as in Section 3.5, and use Theorem 3. Let `m >= 1` and `N = h - 1`.

A row has start `(x, y)` and edit `(d, 0)`. Let `T = (1, ..., N)`. Let `G` be the changes of `(-x - t d)_+` from time 0, and `F_i` those of `(z_i + c_i t d)_+`. The changes of `(x + t d)_+` are `G + d T`, and `F_0 = 0`. Build `C` as in Section 3.1. List these rows, each with its twin.

- **High rows:** `d = 1` and `-1`, `x` at all integers and half-integers in `[-N-1, N+1]`, all `z_i` positive, at two levels of `y`. Also `(x, d) = (1, 0)` and `(-1, 0)`.
- **Separation rows:** for each `k >= 1`, `d = -1` and `z_k = c_k s` with `s` in `1/2, 1, ..., N, N+1`. Take `x` equal to `L`, `-L`, `2L`, `-2L` with `L` so large that no other sign changes.
- **Inactive and rising rows:** for each `i >= 1`, `x` very negative. First `z_i = -c_i (N+1)` with `d = 1` and `-1`. Then `z_i = -c_i s` with `d = 1` and `s` in `1/2, 1, ..., N`.
- **Boundary rows:** `d = -1`, `x` in `1/2, 1, ..., N`, with `y = 0` and with `y = -c_1 x / 2`.

For a safe edit, the change of each new activation is a linear function of `(G, d, F_1, ..., F_m)`. It is the same function for all rows. Write `x'`, `y'` for the new preactivations and `R` for the new activations.

**The pair on high rows.** Here `F_i = c_i d T`, so the activations of `x` and `-x` are functions `f(x, d)` and `g(x, d)`. They are linear between the lines `x + t d = 0`. In each sector the product `f g` vanishes on three rays, so it vanishes. Both are nonnegative.

The odd parts are linear: `f(x,d) - f(-x,-d) = x + A d` and `g(x,d) - g(-x,-d) = -x - B d`. Both cannot be positive at one point, so `A = B`. Where `x + A d > 0`, `f(x,d)` is positive, so `g(x,d) = 0`. Then `g(-x,-d) = x + A d` is positive, so `f(-x,-d) = 0`.

It follows that `f = (x + A d)_+`. Its kink lies on one of the lines, so `A = t` is an integer from 0 to `N`, and `x' = x + t d`.

**The pair on all rows.** In separation rows the changes do not depend on the level `L`. For `x > 0` the activation of `x` differs between levels, so it is positive at the higher one. There the activation of `-x` is zero, and it is then zero at both levels. Vary `s`. Only `F_k` changes, and its differences span all of `R^N`.

So the activation of `-x` does not depend on `F_k`. With `x < 0` the same holds for `x`. Hence `x' = x + t d` on every row.

**No cross terms.** For `i` not `k`, choose the sign of `x` so that `(c_i - c_k) x < 0`. Then `z_i` is negative throughout, and `R_i` is the same at both levels. If it were positive, then `z_k` would become `R_i + (c_k - c_i) x' > 0`, which differs between levels. But `R_k` does not. So `R_i = 0`, and varying `s` removes `F_k` from `R_i`.

So `R_i = (z_i)_+ + A(G) + b_i d + E_i(F_i)` with linear functions `A` and `E_i`, and `E_0 = 0`. The function `A` is the same for all `i`. To see this, subtract the formula for `i = 0` on high rows, where `R_i - R_0 = c_i x'`. This also gives `b_i + c_i E_i(T) = b_0 + c_i t`. Separation rows with `x > 0` and `i = 0` give `b_0 = 0`.

**Tag zero.** Let `t = 0`. Inactive rows have `F_i = 0` and `G = -d T`. Both signs of `d` give `b_i = A(T)`. Rising rows then give `E_i((s' - s)_+) >= 0`, where `s'` runs through `1, ..., N`.

On boundary rows with `y = 0` this reads `R_i = c_i x + R_0 + c_i E_i(G)` with `E_i(G) >= 0`. But `y' <= R_0`, so `R_i <= c_i x + R_0`. Hence `E_i(G) = 0` there. These vectors `G` span `R^N`, so `E_i = 0` and `b_i = 0`.

On boundary rows with `y < 0`, `R_0 = A(G) >= 0`. If this were positive, then `y' = A(G)` and `R_1 = c_1 x + A(G)`. The formula gives `c_1 x / 2 + A(G)`. So `A = 0`, all activations are unchanged, and the edit vanishes on the plane.

**Conclusion.** Each safe edit has an additive integer tag from 0 to `N`, and tag 0 means no change. The argument of Section 3.5 finishes the proof. Every edit in the path has the form `(d, 0)`, so it has rank 1.

## 6. Theorem 5, limited overlap

**Theorem 5a.** On any host and any anchors, suppose each hidden row is changed by at most `b` members of a family. If all subfamilies of size at most `b` are safe, then all subfamilies are safe. In particular, row-disjoint edits need only single checks.

Lean: `overlap_suffices`, `disjoint_rows_suffice`.

**Proof.** Fix an anchor and an output. As a function of the chosen subset, each activation depends on at most `b` members. So its difference of order more than `b` is zero, and the same holds for the output, which is a fixed linear combination. The output change vanishes on all subsets of size at most `b`. By inclusion and exclusion it vanishes on all subsets.

**Theorem 5b.** Suppose a host has index `h`, witnessed by `h` copies of one edit. Among families where each row is changed by at most `b >= 1` members, the exact checking order is `min(b, h)`.

Lean: `corridor_of_copies`, `corridor` for the antipodal hosts, `triple_corridor` for the biased host.

**Proof.** The upper bound is Theorem 5a and the definition of `h`. For the lower bound, split the `h` copies into `min(b, h)` nonempty groups and add up each group. Each row is changed by at most `b` groups. Every proper subfamily uses at most `h - 1` copies and is safe. The whole family is not safe.

**Link to the allocator.** The function `allocate_disjoint_synaptic_corridors` in the target repository gives each hidden channel to at most one plasmid. That is the case `b = 1`. So single checks are enough for plasmids placed this way, provided the readout is frozen and equality is exact.

Theorem 5 does not say that a placement exists. The allocator reports how many channels are missing. The shipped cases have deficits 0, 4 and 2. Each is matched by a cut that proves no better placement exists.

## 7. Certified hosts

Six hosts come with a finite proof of the upper bound. The proof is a tree. Each branch assumes that one activation is zero or that it is positive. A leaf either derives a contradiction or fixes a tag `t` from 0 to `N`. Contradictions come from linear inequalities with integer multipliers, or from a linear relation between the anchors.

The tag is read from one chosen activation, called the tagged activation. A leaf with `t >= 1` shows that this one activation has the value it takes after `t` copies. It says nothing about the other activations. A leaf with `t = 0` shows that all activations are unchanged.

This is enough for the bound. The tagged activation is positive in both cases, so the tag is linear in the edit and adds up over a family. The argument of Section 3.5 then gives `H <= N + 1`.

| Host | Anchors | Index | Width | Outputs | Edit rank |
|---|---|---:|---:|---:|---:|
| `biased_line_0_1_2_h3` | 0, 1, 2 with bias | 3 | 19 | 13 | 2 |
| `half_plane_h2` | `e1, -e1, e2, e1+e2` | 2 | 6 | 3 | 1 |
| `half_plane_h3` | `e1, -e1, e2, e1+e2` | 3 | 22 | 17 | 1 |
| `positive_triangle_h2` | `e1, e2, -e1-e2` | 2 | 11 | 8 | 1 |
| `biased_square_h2` | corners of the unit square with bias | 2 | 16 | 12 | 1 |
| `biased_interior_point_h2` | `(0,0), (3,0), (0,3), (1,1)` with bias | 2 | 17 | 13 | 1 |

Lean checks each tree in its kernel and proves that a passing tree implies the index. Lean: `triple_index_rational`, `halfPlaneTwo_witness`, `halfPlaneThree_witness`, `triangle_witness`, `square_witness`, `interior_witness`. The Python verifier checks the same trees with its own code. Both fix only the tagged activation at a leaf with `t >= 1`.

**The biased line.** On anchors 0, 1, 2 the drift is zero for 0, 1 and 2 copies. At 3 copies output 0 drifts by 600 at the first anchor, and the largest absolute drift is 888. Lean: `triple_safe`, `triple_drift_first`, `triple_drift_max`.

## 8. What fails outside the stated scope

**A drift tolerance.** Allow each output to move by at most `eps > 0`. Take one active row with weight 1 and readout 1. Use `p` copies of a step of size `eps/(p-1)`. Every proper subfamily passes and the full family fails. So no finite order works for any `eps > 0`. Lean: `tolerance_destroys_finite_order`.

**Joint edits of `C` and `W`.** At one nonzero anchor, every host with at least two hidden rows has infinite order if the readout may change too. Lean: `joint_edits_infinite`.

**Positive anchors that do not span.** Take `(1,0), (2,0), (0,1), (0,-1), (-1,0)` with bias, one row equal to the first coordinate, and `C = [1]`. The positive anchors have rank 2 out of 3, and the index is 1. The two zero anchors fix the missing coefficient. Lean: `five_points_index_one`.

**Safe weights need not be unique.** On the positive triangle the preactivations `(-3/4, -3/4, 3/2)` and `(-1, -1/2, 3/2)` have the same activations. Both come from weight vectors. So a safe edit need not lie on the path of copies as a matrix. The proofs only use uniqueness at tag zero. Lean: `safe_weights_not_unique`, with entries scaled by 4.

## 9. Open problem

**Conjecture D (open).** Let the layer have no bias and let `A` be any finite set of nonzero anchors. The values of `H` are 1, 2 and `inf` if the distinct rays are linearly independent. Otherwise every positive integer and `inf` occur.

Proved cases: independent rays, sets that become a biased set after positive scaling, the antipodal pair, and the half-planes of Theorem 4b. The positive triangle is checked at `h = 2` only. General mixed sets of rays are open. We know no counterexample.

## 10. What is checked and how

| Result | Lean, for all cases stated | Lean, finite cases | Python, exact | Hand proof only |
|---|---|---|---|---|
| Theorem 1 | Integer anchors and hosts, rational edits | Not needed | 1,212 single and 324 pair hosts | Real data |
| Theorem 2, dependent case | No | Three biased integer hosts, rational edits | The same three hosts | General statement |
| Theorem 3 | All `N`, rational edits | Not needed | `N = 0` to `11`, path only | Real edits |
| Theorem 4a | No | One rank 2 host and two rank 1 hosts, all integer, rational edits | Ten velocity choices | General statement |
| Theorem 4b | No | One integer ray set, `h = 2, 3`, rational edits | The same two hosts | General statement |
| Theorem 5 | Integer hosts, anchors and edits | Not needed | 43 cells | Real data |
| Section 8, tolerance | Every integer `eps > 0`, on the unit host scaled by `k` with tolerance `k eps` | Not needed | 11 cases | Other tolerances, real edits |
| Section 8, joint edits | Integer hosts and anchors, rational edits | Not needed | 20 cases | Real data |
| Section 8, the two examples | Not needed | Both, with integer entries | The same two | None |

**From rational to real edits.** Let a host and its anchors be rational. Fix a family size and the sign of every preactivation in every subfamily. The minimal failures with these signs are the solutions of finitely many linear systems with rational coefficients. The systems contain equalities, weak inequalities and strict inequalities.

If such a system has a real solution, it has a rational one. So the index is the same for rational and for real edits.

**Real hosts and anchors.** The proofs in Sections 2, 3, 5 and 6 are written for real numbers and do not use rationality. Lean covers integer hosts and anchors, which is the rational case after scaling.

**Axioms.** Every Lean theorem uses at most `propext` and `Quot.sound`. The file `data/d1_lean_axioms_receipt.txt` lists the axioms of all 444 public declarations.

**Background.** For a fixed sign pattern an activation is a polynomial of low degree in the chosen subset. This is only context here, and it is where Theorem 5a gets its shape.

For degree notions of this kind see P. L. Clark and U. Schauz, "Functional Degrees And Arithmetic Applications, I: The Set Of Functional Degrees", arXiv:2201.02763. That paper is about maps between finite commutative groups and says nothing about ReLU layers.
