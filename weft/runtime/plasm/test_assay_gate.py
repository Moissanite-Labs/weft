"""Tests for weft/runtime/plasm/assay_gate.py."""

from __future__ import annotations

import unittest
from fractions import Fraction as F

from weft.runtime.plasm.assay_gate import anchored_assay_gate, observed_fraction


class TestAnchoredAssayGate(unittest.TestCase):
    P1, P2 = F(1, 20), F(3, 8)

    def test_two_mixtures_alone_cannot_separate_bleed_from_conversion(self) -> None:
        for p in (self.P1, self.P2, F(1, 2), F(9, 10)):
            bleed = observed_fraction(p, F(6), F(0), F(1, 2))
            conversion = observed_fraction(p, F(6), F(1, 2), F(0))
            self.assertEqual(bleed, conversion)

    def test_anchor_alpha_separates_the_two_worlds(self) -> None:
        y = [observed_fraction(p, F(6), F(0), F(1, 2)) for p in (self.P1, self.P2)]
        bleed = anchored_assay_gate(F(1, 2), self.P1, y[0], self.P2, y[1])
        conversion = anchored_assay_gate(F(0), self.P1, y[0], self.P2, y[1])
        self.assertEqual((bleed["r"], bleed["c"]), (F(6), F(0)))
        self.assertEqual((conversion["r"], conversion["c"]), (F(6), F(1, 2)))

    def test_recovers_parameters_exactly_over_a_grid(self) -> None:
        for r in (F(1), F(3, 2), F(11)):
            for c in (F(0), F(1, 4), F(9, 10)):
                for alpha in (F(0), F(3, 20), F(2, 5)):
                    y1 = observed_fraction(self.P1, r, c, alpha)
                    y2 = observed_fraction(self.P2, r, c, alpha)
                    out = anchored_assay_gate(alpha, self.P1, y1, self.P2, y2)
                    self.assertEqual((out["r"], out["c"]), (r, c))

    def test_wrong_alpha_gives_a_wrong_split(self) -> None:
        # The limit stated in the module docstring: the split depends on alpha.
        y1 = observed_fraction(self.P1, F(6), F(1, 4), F(1, 10))
        y2 = observed_fraction(self.P2, F(6), F(1, 4), F(1, 10))
        out = anchored_assay_gate(F(0), self.P1, y1, self.P2, y2)
        self.assertNotEqual(out["c"], F(1, 4))

    def test_forward_model_rejects_out_of_model_arguments(self) -> None:
        bad = (
            (F(-1, 2), F(2), F(0), F(0)),  # p below 0
            (F(3, 2), F(2), F(0), F(0)),  # p above 1
            (F(1, 2), F(-2), F(0), F(0)),  # negative selection
            (F(1, 2), F(-1), F(0), F(0)),  # denominator zero on main
            (F(1, 2), F(1), F(2), F(0)),  # c above 1
            (F(1, 2), F(1), F(-1), F(0)),  # c below 0
            (F(1, 2), F(1), F(0), F(2)),  # alpha above 1
            (F(1, 2), F(1), F(0), F(-1)),  # alpha below 0
            (F(1), F(0), F(0), F(0)),  # no items left to score
        )
        for args in bad:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):
                    observed_fraction(*args)

    def test_forward_model_keeps_defined_endpoints(self) -> None:
        self.assertEqual(observed_fraction(F(0), F(0), F(1, 4), F(0)), F(1, 4))
        self.assertEqual(observed_fraction(F(1), F(2), F(0), F(0)), F(1))
        self.assertEqual(observed_fraction(F(1, 2), F(1), F(1), F(0)), F(1))
        self.assertEqual(observed_fraction(F(1, 2), F(1), F(0), F(1)), F(1))
        self.assertEqual(
            observed_fraction(F(1, 2), F(2), F(1, 4), F(1, 10)), F(31, 40)
        )

    def test_rejects_floats_and_out_of_model_inputs(self) -> None:
        y = observed_fraction(self.P1, F(2), F(0), F(0))
        with self.assertRaises(TypeError):
            anchored_assay_gate(0.0, self.P1, y, self.P2, y)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            anchored_assay_gate(F(1), self.P1, y, self.P2, y)
        with self.assertRaises(ValueError):
            anchored_assay_gate(F(0), self.P1, y, self.P1, y)
        with self.assertRaises(ValueError):
            anchored_assay_gate(F(0), F(0), y, self.P2, y)
        with self.assertRaises(ValueError):
            anchored_assay_gate(F(0), self.P1, F(1), self.P2, y)

    def test_rejects_impossible_recovered_parameters(self) -> None:
        # Every input is a fraction in range, but the recovered selection
        # factor is r = -3/10. Selection cannot amplify by a negative factor.
        with self.assertRaises(ValueError):
            anchored_assay_gate(F(0), F(1, 4), F(9, 10), F(3, 4), F(1, 10))
        # The observed fraction sits below the anchor bleed, so the deflated
        # fraction is -1 and the recovered conversion rate is c = -1.
        with self.assertRaises(ValueError):
            anchored_assay_gate(F(1, 2), F(1, 4), F(0), F(3, 4), F(0))


if __name__ == "__main__":
    unittest.main()
