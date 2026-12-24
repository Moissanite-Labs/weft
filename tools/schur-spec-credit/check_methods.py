"""CPU checks independent of the model cache and measured gate outcomes."""

import itertools
import os
from pathlib import Path
import random
import sys
import unittest

os.environ["CUDA_VISIBLE_DEVICES"] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent))
import torch
from replay import evaluate, replay
from splice import RANK, fit, schedule


class Methods(unittest.TestCase):
    def test_regression(self):
        torch.manual_seed(87)
        x = torch.randn(240, 48, dtype=torch.double)
        x[:, -1] = x[:, 0]
        y = torch.randn(240, 48, dtype=torch.double)
        root = torch.randn(48, 44, dtype=torch.double)
        m = root @ root.T
        w, bridges = fit(x, y, m, True, "cpu")
        # Orthogonal projection in sample space gives an independent optimum.
        u, s, _ = torch.linalg.svd(x, full_matrices=False)
        u = u[:, s > s.max() * 1e-6]
        projected = u @ (u.T @ y)
        torch.testing.assert_close(x @ w, projected)
        target = y @ root
        bound = (
            target.square().sum()
            - torch.linalg.svdvals(projected @ root)[:RANK].square().sum()
        )
        for name, (a, b) in bridges.items():
            self.assertEqual(a.size(1), RANK)
            loss = (target - x @ a.double() @ b.double() @ root).square().sum()
            if name == "metric":
                torch.testing.assert_close(loss, bound)
            self.assertGreaterEqual(float(loss), float(bound) - 1e-7)

    def test_dp(self):
        rng = random.Random(1926)
        costs = {(i, n): rng.randrange(1, 10001) for n in (1, 2) for i in range(25 - n)}

        def objective(p, coupled):
            skipped = set(p)
            total = sum(costs[i, 1] for i in p)
            for i in p:
                if i + 1 in skipped:
                    if i + 2 in skipped:
                        return float("inf")
                    if coupled:
                        total += costs[i, 2] - costs[i, 1] - costs[i + 1, 1]
            return total

        for coupled in (True, False):
            path = schedule(costs, coupled)
            self.assertEqual(len(set(path)), 6)
            best = min(
                objective(p, coupled) for p in itertools.combinations(range(24), 6)
            )
            self.assertEqual(objective(path, coupled), best)

    def test_stress(self):
        law = (0, 1, 4)
        self.assertEqual(replay("streak", "periodic", law)["slowdown"], 8 / 5)
        self.assertEqual(replay("static4", "zero", law)["slowdown"], 2)
        self.assertEqual(replay("aimd", "adaptive", law)["slowdown"], 5 / 4)
        self.assertAlmostEqual(
            replay("flat", "zero", law)["slowdown"], 10 / 9, delta=0.001
        )
        self.assertAlmostEqual(
            replay("credit", "zero", law)["slowdown"], 37 / 36, delta=0.001
        )
        self.assertAlmostEqual(
            replay("credit", "zero", (0, 5, 4))["slowdown"], 41 / 36, delta=0.002
        )

    def test_boundaries(self):
        report = evaluate(
            ["1" * 64, "0" * 64] * 64, dict(verify_us=[4] * 7, draft_us=list(range(7)))
        )
        self.assertEqual(report["hardware"]["law"], (0, 250, 1000))
        self.assertEqual(report["canonical"]["floor"], "37/36")
        for policy in report["canonical"]["table"]["live"].values():
            self.assertEqual(policy["progress"], 8192)
        self.assertEqual(replay("static4", ["11111"], (0, 1, 4))["ticks"], 8)
        self.assertEqual(replay("static4", ["11011"], (0, 1, 4))["ticks"], 13)


if __name__ == "__main__":
    unittest.main()
