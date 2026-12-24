"""CPU regression checks for the frozen operator and its assumptions."""
from fractions import Fraction as Q
import math
import unittest

import torch

import gpu_bench_hodge_attention as bench


class TestHodge(unittest.TestCase):
    def test_sharp_gate(self):
        h, m, rho, beta = Q(1), Q(1, 2), Q(1, 2), Q(2, 3)
        conservative = (2*m/h - m*m) * (1 - h*rho/(2*(1-h*m)))
        sharp = 2*m/h - m*m - m*rho
        self.assertLess(conservative, beta**2)
        self.assertLess(beta**2, sharp)
        self.assertAlmostEqual(bench.sharp_ceiling(h, m, rho, Q(9, 10))**2, 12 * 0.9 * sharp)
        with self.assertRaises(RuntimeError):
            bench.sharp_ceiling(1, 1, 1, 0.9)
        for arm, budget in zip(bench.GATED, (conservative, sharp)):
            core = bench.MatchedAttentionCore(arm, 8, 4, 1, 0.5, 0.5)
            self.assertAlmostEqual(core.w_max**2, 12 * 0.9 * budget)

    def test_switching(self):
        def step(v, sign):
            x, y = v
            return -sign*x/2 - Q(4,5)*y, Q(4,5)*x + sign*y/2
        v = (Q(1), Q(1))
        self.assertEqual(step(step(v, 1), 1), (Q(-39,100),) * 2)
        for t in range(1, 17):
            v = step(v, 1 if t % 2 else -1)
            self.assertEqual(sum(x*x for x in v)/2, Q(169,100)**t)

    def test_weighted_product(self):
        # D = diag(1,2). DS is symmetric and DK is skew.
        d = [Q(1), Q(2)]
        S = [[0, 2], [1, 0]]
        K = [[0, 2], [-1, 0]]
        terms = [(d[i]*S[i][j]*K[i][j], d[j]) for i in range(2) for j in range(2)]
        self.assertEqual(sum(x/y for x,y in terms), 0)
        self.assertEqual(sum(x for x,_ in terms), 2)

    def test_bound_and_initialization(self):
        torch.manual_seed(0)
        for n in (9, 12, 18, 64):
            a = torch.randn(16, n, n)
            for skew in (True, False):
                x = a - a.mT if skew else a + a.mT
                norm = torch.linalg.matrix_norm(x.double(), ord=2)
                upper = bench.norm_upper(x, skew)
                self.assertTrue((norm <= upper * 1.000002).all())
                self.assertTrue((upper <= norm * n**(1/32) * 1.000002).all())
        for width, count in ((18, 17862), (20, 17990)):
            reference = None
            for arm in bench.ARMS:
                torch.manual_seed(17)
                model = bench.LoopedHodgeTransformer(arm, width, 2)
                vec = torch.nn.utils.parameters_to_vector(model.parameters()).detach()
                self.assertEqual(len(vec), count)
                self.assertEqual(sum(p.numel() for p in model.attn.parameters()), 16388)
                if reference is None:
                    reference = vec
                self.assertTrue(torch.equal(reference, vec))

    @torch.no_grad()
    def test_frozen_step(self):
        # Construct the entire whitened operator by applying it to a basis.
        torch.manual_seed(8)
        n, d, h, m, rho = 5, 8, 0.4, 0.3, 1.4
        core = bench.MatchedAttentionCore("hsa_gated", d, 4, h, m, rho).double()
        core.head_alpha[2:].fill_(12)
        z = torch.randn(n, d, dtype=torch.double)
        z[0] *= 3
        q, k = [(z @ w).view(n,4,2).transpose(0,1)[:2] for w in (core.W_Q, core.W_K)]
        logits = (q @ q.mT + k @ k.mT) / (2 * math.sqrt(2))
        deg = logits.exp().sum(dim=(0,2))
        self.assertGreater((deg.log() - deg.log().mean()).abs().max().item(), 6)
        root = deg.sqrt().view(1,n,1)
        x = torch.eye(n*d, dtype=torch.double).view(-1,n,d) / root
        delta, diag = core(x, core.channels(True), z.expand(n*d,-1,-1), True)
        self.assertLess(diag["gate"].max().item(), 1)
        self.assertLessEqual(diag["w_curl"].max().item(), core.w_max)
        step = (((1-h*m)*x + h*delta)*root).flatten(1)
        factor = h*rho/2 + math.hypot(1-h*m-h*rho/2, h*core.w_max/math.sqrt(12))
        self.assertLessEqual(torch.linalg.matrix_norm(step, 2).item(), factor + 1e-9)
        self.assertLess(factor, 1)
        action = (delta*root).flatten(1)
        skew = (action - action.T)/2
        constant = root.expand(1,n,d).flatten()
        self.assertLess(torch.linalg.vector_norm(skew @ constant).item()/constant.norm().item(), 1e-9)


if __name__ == "__main__":
    unittest.main()
