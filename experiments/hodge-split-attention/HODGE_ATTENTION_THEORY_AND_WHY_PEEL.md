# Why separate averaging from circulation?

Averaging moves a site toward its neighbours. Circulation moves a signal round a loop. A step that combines them can increase the length of a vector even when each step alone shortens it. We want to learn the direction of a loop while controlling the size of that combined step.

## What a triangle measures

For a table of pairwise comparisons $A$, define

$$
c_A(i,j,k)=(A_{ij}-A_{ji})+(A_{jk}-A_{kj})+(A_{ki}-A_{ik}).
$$

If the comparisons are differences of site scores, the scores cancel around the triangle. With $K=(A-A^T)/2$ and $P=I-\mathbf1\mathbf1^T/n$, the exact identity over ordered triples is

$$
\sum_{i,j,k} c_A(i,j,k)^2 = 12n\lVert PKP\rVert_F^2.
$$

For the undoubled sum $K_{ij}+K_{jk}+K_{ki}$ the constant is $3n$. Subtracting the best score differences leaves exactly $PKP$. This is the projection onto the non-gradient part, orthogonal to the coboundaries $a_i-a_j$. On the complete graph with all triangles filled, the harmonic part in degree one is zero. A graph without filled triangles has different cohomology.

## Why the order of normalization matters

A softmax head exponentiates scores $Z$ and divides each row by its sum. In a forward versus reverse product, the same three denominators appear on both sides. Hence

$$
\log\frac{A_{ij}A_{jk}A_{ki}}{A_{ik}A_{kj}A_{ji}}=c_Z(i,j,k).
$$

For positive entries, all these log ratios vanish exactly when some positive diagonal $D$ makes $DA$ symmetric. This is reversibility. An additive curl on the probabilities themselves answers a different question. The four-site path in the rational test has probability curl $1/45$ and cycle ratio one.

Consider the two positive symmetric tables

$$
B_1=\begin{pmatrix}4&1&2\\1&1&3\\2&3&1\end{pmatrix},\quad
B_2=\begin{pmatrix}1&3&2\\3&4&1\\2&1&1\end{pmatrix}.
$$

Normalize each by its row sums and average. The difference of the two three-edge products is $17/1120$, the ratio is $435/299$, and the three preference margins are $1/84,3/40,1/24$. No positive row scaling repairs that cycle. Average first and normalize once, and the gap is zero.

This example concerns scalar mixing. Actual multi-head attention also applies different channel maps. Its mean attention table alone cannot predict its stability.

## The reversible update

For head width $q$, form $S_a=(Q_aQ_a^T+K_aK_a^T)/(2\sqrt q)$. Fuse the positive kernels before row normalization,

$$
B=\sum_a w_a\exp_{\rm entry}(S_a),\qquad
D=\operatorname{diag}(B\mathbf1),\qquad A=D^{-1}B.
$$

The implementation uses log-sum-exp across heads. Each Gram score matrix is positive semidefinite. Its entrywise exponential is also positive semidefinite by the power series and the Schur product theorem. This extra property gives $0\preceq D^{-1/2}BD^{-1/2}\preceq I$ because $A$ is stochastic. Entrywise positivity alone would allow negative eigenvalues.

The potential channel map is a scaled sum of $W_V W_V^T$ and $W_O^T W_O$ for the potential heads. Its norm is capped at $\rho$. With fixed kernels, $S(X)=(I-A)XM$ is self-adjoint with $0\preceq S\preceq\rho I$ in the state metric $\langle X,Y\rangle_D=\operatorname{tr}(X^TDY)$. The force $-m(X-X_{in})-S(X)$ descends the quadratic

$$
\frac m2\lVert X-X_{in}\rVert_D^2+\frac12\operatorname{tr}(X^T(D-B)XM).
$$

For $m>0$ and $0<h(m+\rho)<2$ the fixed affine step contracts differences. The **operator** inner product for the orthogonal self-adjoint and skew split is $\sum_{ij}(d_i/d_j)A_{ij}B_{ij}$. Weighting only the rows fails. The two-site regression test gives zero for the correct product and two for row weighting.

## Adding directed motion

For each directional head, let $R$ be its ordinary softmax table, $u=D^{1/2}\mathbf1/\lVert D^{1/2}\mathbf1\rVert$ and $P_u=I-uu^T$. Set

$$
J=P_u(R-R^T)P_u/2,\qquad K_D=D^{-1/2}JD^{1/2}.
$$

Then $K_D\mathbf1=0$, $\mathbf1^TDK_D=0$ and $DK_D$ is skew. Multiplying all degrees by a common scalar cancels. Clipping individual log degrees would change the metric. The code subtracts their mean without clipping. Large degree ratios can still amplify errors in ordinary coordinates.

Each curl channel map $C$ is the symmetric part of $W_V W_O$ for that head. Consequently $\langle X,K_DXC\rangle_D=0$. A skew channel map can violate this identity. A positive learned gain scales each head. We bound the norm of their sum by $\beta_{raw}=\sum_a g_a\lVert J_a\rVert_2\lVert C_a\rVert_2$ with upper bounds for both norms. Row normalization gives no general unit spectral bound on $J$.

## How much rotation fits in a step?

In whitened coordinates the frozen difference step is $T=(1-hm)I-hS+hK$ with $0\preceq S\preceq\rho I$, $K^T=-K$ and $\lVert K\rVert_2\le\beta$. For $h,m>0$ and nonnegative $\rho,\beta$, every step in this class is nonexpansive if and only if

$$
h(m^2+m\rho+\beta^2)\le 2m.
$$

The bound works in all dimensions. A two-dimensional example proves necessity for the class. A particular trained matrix can contract outside the bound. Centering $S$ at $\rho I/2$ leaves an operator of norm at most $\rho/2$. The other two terms act orthogonally. The best uniform **norm** factor is

$$
h\rho/2+\sqrt{(1-hm-h\rho/2)^2+h^2\beta^2}.
$$

For $h\rho<2$ the squared norm is also bounded by $1-\epsilon$ times its previous value, with

$$
\epsilon=\frac{2h(2m-h(m^2+m\rho+\beta^2))}{2-h\rho}.
$$

Equality at the stability boundary permits a neutral step. The implementation leaves slack by multiplying the budget for $\beta^2$ by $0.90$. The sharp budget is $2m/h-m^2-m\rho$. The conservative budget is $(2m/h-m^2)(1-h\rho/(2(1-hm)))$ in the range $h(2m+\rho)<2$. At $h=1,m=\rho=1/2$, $\beta=2/3$ fits only the sharp budget.

The code reports $w=\sqrt{12}\,\beta$ and scales the entire curl update by at most $w_{max}/(w_{raw}+10^{-8})$. For real symmetric or skew matrices, $\lVert M^{16}\rVert_F^2=\sum_i\sigma_i^{32}$. Taking the 32nd root bounds the spectral norm from above. For skew matrices the nonzero singular values come in pairs, so we halve the sum before taking the root. This avoids GPU eigensolver synchronization.

The ceiling is sharp for the mathematical class. The sum over heads and the power bound can overestimate actual norms. Floating point evaluations are empirical. The learned queries, keys and metric change with the state, and a difference between two nonlinear trajectories includes the effect of those changes. The linear theorem alone gives no global guarantee for that difference.

## One growing step and a diverging trajectory

Let $h=1$, $m=1/2$, $S=\operatorname{diag}(1,0)$ and $K_{21}=-K_{12}=4/5$ with zero diagonal. Applied to $(1,1)$, the potential and rotation steps separately multiply squared length by $1/4$ and $89/100$. Together the factor is $169/100$. Repeating this same matrix gives $T^2=-(39/100)I$, so the trajectory decays.

Alternate $S$ with $\operatorname{diag}(0,1)$ instead. Squared length grows by $(169/100)^t$ relative to its starting value. Even commuting pieces can grow together when $h\rho>2(1-hm)$. The order in which the pieces act is only one source of growth.

## When a cycle reveals its direction

A symmetric pair rule that is also invariant under reflection cannot distinguish the two orientations of a cycle with anonymous orthonormal IDs. The bilinear example depends on the sum of the successor and predecessor indicators. A skew rule can take their difference. In fact, for successor matrix $U$,

$$
I-\alpha U=(1-\alpha)I+\alpha(I-(U+U^T)/2)-\alpha(U-U^T)/2.
$$

The rational test constructs this split directly. Its first budget example uses $\rho=1/2$. The trajectory uses a larger channel coefficient and checks the sharp bound with $\rho=1$. A learned symmetric score can use the IDs, the impulses and the readout in ways the reflection argument excludes. Accuracy near chance is an empirical check here.

The underlying results appear in [SimplexCurl](https://github.com/Foundation-0/quotient-lp-bounds/pull/21) and [HodgeParseval](https://github.com/Foundation-0/math0/pull/321). The rational script checks finite examples. The CPU tests apply the learned operator to a full basis with frozen queries and keys.
