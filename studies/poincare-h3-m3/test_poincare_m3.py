"""Geometry, negative controls and byte-for-byte CLI parity."""

import ast
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import numpy as np

STUDY = Path(__file__).resolve().parent
if str(STUDY) not in sys.path:
    sys.path.insert(0, str(STUDY))

import m3
import poincare_h3 as h3
import verify


class TestBall(unittest.TestCase):
    def test_no_rms_even_at_zero_and_near_boundary(self):
        x = np.array([[[0., 0., 0.], [1e300, -1e300, 1e300]]])
        with patch.object(h3, "_rms", side_effect=RuntimeError("RMSNorm used")):
            for state in h3.causal_run(x, [np.eye(3)], bits=4):
                np.testing.assert_array_equal(state[0, 0], np.zeros(3))
                self.assertTrue(np.all(np.sum(state**2, axis=-1) < 1))

    def test_mobius_inverse_and_conformal_factor(self):
        rng = np.random.default_rng(93)
        a, x = h3.lift(rng.normal(size=(2, 15, 3)))
        moved = h3.mobius(a, x)
        np.testing.assert_allclose(h3.mobius(-a, moved), x, atol=2e-14, rtol=0)
        aa, xx, ax = [np.sum(u*v, axis=-1) for u, v in ((a, a), (x, x), (a, x))]
        np.testing.assert_allclose(1 - np.sum(moved**2, axis=-1),
                                   (1-aa)*(1-xx)/(1 + 2*ax + aa*xx), atol=1e-14)

    def test_boundary_matches_sphere(self):
        axis = np.eye(3)
        field = np.roll(axis, 1, axis=0)
        np.testing.assert_array_equal(h3.poincare_h3(axis, 0*field), axis)
        np.testing.assert_allclose(h3.poincare_h3(axis, field), h3.bounded_llg(axis, field),
                                   atol=1e-15, rtol=0)

    def test_mobius_rejects_antipodal_singularity(self):
        a, b = np.eye(3)[:2]
        np.testing.assert_array_equal(h3.mobius(a, b), a)
        with self.assertRaisesRegex(ValueError, "singular"):
            h3.mobius(a, np.stack([b, -a]))
        near_boundary = np.nextafter(1., 0.) * a
        with self.assertRaisesRegex(ValueError, "singular"):
            h3.mobius(near_boundary, -near_boundary)

    def test_per_row_quantisation(self):
        for bits in (4, 8):
            hi = 2**(bits-1) - 1
            row = np.array([hi, .5, 1.5, -2.5])
            values = np.stack([row, row * 1024, 0*row])
            quantised = h3.quantise(values, bits)
            np.testing.assert_array_equal(quantised[0], [hi, 0, 2, -2])
            np.testing.assert_array_equal(quantised[1], quantised[0] * 1024)
            np.testing.assert_array_equal(quantised[2], np.zeros(4))

    def test_quantise_rejects_nonfinite_values(self):
        for bits in (4, 8):
            for value in (np.nan, np.inf, -np.inf):
                with self.subTest(bits=bits, value=value):
                    with self.assertRaisesRegex(ValueError, "finite"):
                        h3.quantise(np.array([[0., 1.], [2., value]]), bits)

    def test_signed_zero_prefix_change_and_dead_state(self):
        states = np.zeros((7, 24, 3))
        with self.assertRaisesRegex(RuntimeError, "insensitive"):
            verify.prefix_changes(states)
        for index, cut in enumerate(verify.CUTS, 1):
            states[index, cut] = 1
        states[-1, 0, 0] = -0.
        self.assertEqual(verify.prefix_changes(states), 1)


class TestMemory(unittest.TestCase):
    def test_projector_conjugacy(self):
        rng = np.random.default_rng(9)
        x = np.linalg.qr(rng.normal(size=(12, 4)))[0]
        q = np.linalg.qr(rng.normal(size=(12, 12)))[0]
        p = np.eye(12) - x @ x.T
        moved = np.eye(12) - (q @ x) @ (q @ x).T
        np.testing.assert_allclose(moved, q @ p @ q.T, atol=1e-15, rtol=0)
        key = rng.normal(size=12)
        self.assertAlmostEqual(np.linalg.norm(moved @ q @ key), np.linalg.norm(p @ key))

    def test_wy_product_and_cycle(self):
        vectors = np.random.default_rng(42).normal(size=(7, 5))
        direct = np.eye(5)
        for h in vectors:
            direct = direct @ (np.eye(5) - 2*np.outer(h, h)/(h @ h))
        np.testing.assert_allclose(m3.compact_wy(vectors), direct, atol=2e-15, rtol=0)
        np.testing.assert_array_equal(m3.wy_cycle(), np.roll(np.eye(5), 1, axis=0))
        with self.assertRaises(ValueError):
            m3.compact_wy([np.zeros(5)])

    def test_edits_attain_varying_angle_law_and_preserve_anchors(self):
        a, u, target = np.eye(3)
        lengths = [0, .25, .7, 1]
        layers = [m3.Layer.prepare(np.eye(3), np.sqrt(1-r*r)*a + r*u, a[:, None])
                  for r in lengths]
        for tau in (0, .12, .9):
            edits, stats = m3.inject(layers, target, tau)
            actual = sum(edit @ layer.inputs for edit, layer in zip(edits, layers, strict=True))
            expected = min(1, tau*sum(lengths))
            self.assertAlmostEqual(stats["recall"], expected)
            np.testing.assert_allclose(actual[:, 0], target*expected, atol=1e-15, rtol=0)
            np.testing.assert_array_equal(actual[:, 1], np.zeros(3))
            for edit in edits:
                self.assertLessEqual(np.linalg.norm(edit), tau)
        with self.assertRaises(ValueError):
            m3.inject(layers, target, -.1)
        with self.assertRaises(ValueError):
            m3.Layer.prepare(np.eye(3), u, np.column_stack((a, a)))


class TestVerifier(unittest.TestCase):
    def test_no_bare_assertions(self):
        for name in ("verify.py", "poincare_h3.py", "m3.py"):
            tree = ast.parse((STUDY / name).read_text(encoding="utf-8"))
            self.assertFalse(any(isinstance(node, ast.Assert) for node in ast.walk(tree)))

    def test_r4(self):
        outputs = [subprocess.check_output([sys.executable, "-I", *flags, str(STUDY / "verify.py")])
                   for flags in (("-B",), ("-O", "-B"), ("-B", "-W", "error"))]
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])
        report = json.loads(outputs[0])
        self.assertEqual(report["projections"], "synthetic")
        self.assertEqual(report["poincare_h3"]["a3_checks"], 2160)
        self.assertEqual(report["poincare_h3"]["a3_bit_changes"], 0)
        memory = report["m3"]
        self.assertLess(memory["max_depth_gap"], 1e-14)
        self.assertLessEqual(memory["max_anchor"], 1e-14)
        self.assertEqual(memory["threshold"], 14)
        self.assertEqual(memory["local_full_8"], 15)
        self.assertAlmostEqual(memory["shared_recall_8"], .6)
        self.assertAlmostEqual(memory["local_capacity_8"], 1.104904, places=6)


if __name__ == "__main__":
    unittest.main()
