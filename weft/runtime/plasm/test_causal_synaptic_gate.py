"""Unit tests for causal synaptic routing, quorum check, 2-channel gate, and mid-rank normalization."""
from __future__ import annotations

from fractions import Fraction
import math
import unittest

from weft.runtime.plasm.causal_synaptic_gate import (
    certify_two_channel_margin_over_drift_range,
    certify_two_channel_mitosis_farkas,
    check_crushing_quorum_transition,
    normalize_shard_midranks,
    route_causal_synaptic_flow,
    single_channel_floating_drift_margin,
    verify_two_channel_mitosis_certificate,
)


class TestCausalSynapticGate(unittest.TestCase):
    def test_parent_gated_routing_blocks_orphan_secondary_hop_and_certifies_cut(self) -> None:
        receptors = [(0, True), (1, True), (2, False), (3, True)]
        cert = route_causal_synaptic_flow(
            num_rungs=2,
            intact_receptors=receptors,
            primary_matches=[(1, 0), (2, 2)],
            secondary_hops=[(1, 1), (2, 3)],
            conserved_parent_rungs={1},
        )
        self.assertTrue(cert.primal_dual_verified)
        self.assertTrue(cert.flow_conservation_verified)
        self.assertTrue(cert.capacity_bounds_verified)
        self.assertEqual(cert.max_flow, 2)
        self.assertEqual(cert.cut_capacity, 2)
        self.assertEqual(cert.blocked_secondary_hops, 1)
        self.assertEqual(cert.dropped_broken_or_unknown_primary_hops, 1)
        self.assertEqual(cert.total_rejected_hops, 2)

    def test_one_based_and_sparse_receptor_ids_do_not_alias_sink(self) -> None:
        # Exact regression for receptor_id == len(intact_receptors) aliasing sink.
        cert_1based = route_causal_synaptic_flow(
            num_rungs=1,
            intact_receptors=[(1, True), (2, True)],
            primary_matches=[(1, 2), (1, 2), (1, 2)],
            secondary_hops=[],
            conserved_parent_rungs=set(),
        )
        self.assertTrue(cert_1based.primal_dual_verified)
        self.assertEqual(cert_1based.max_flow, 1)
        self.assertEqual(cert_1based.cut_capacity, 1)

        cert_sparse = route_causal_synaptic_flow(
            num_rungs=1,
            intact_receptors=[(0, True), (5, True)],
            primary_matches=[(1, 5), (1, 0)],
            secondary_hops=[],
            conserved_parent_rungs=set(),
        )
        self.assertTrue(cert_sparse.primal_dual_verified)
        self.assertEqual(cert_sparse.max_flow, 2)

        with self.assertRaises(ValueError):
            route_causal_synaptic_flow(
                num_rungs=1,
                intact_receptors=[(0, True), (0, False)],
                primary_matches=[(1, 0)],
                secondary_hops=[],
                conserved_parent_rungs=set(),
            )

    def test_uniform_rung_bounds_and_complete_rejection_counts(self) -> None:
        cert = route_causal_synaptic_flow(
            num_rungs=1,
            intact_receptors=[(0, True), (1, False)],
            primary_matches=[(0, 0), (2, 0)],
            secondary_hops=[(99, 0), (1, 1), (1, 0)],
            conserved_parent_rungs={99},
        )
        self.assertTrue(cert.primal_dual_verified)
        self.assertEqual(cert.max_flow, 0)
        self.assertEqual(cert.dropped_out_of_range_primary_hops, 2)
        self.assertEqual(cert.dropped_out_of_range_secondary_hops, 1)
        # Both rung-1 secondary hops have unconserved parent (even though receptor 1 is broken).
        self.assertEqual(cert.blocked_secondary_hops, 2)
        self.assertEqual(cert.total_rejected_hops, 5)

        cert_broken_sec = route_causal_synaptic_flow(
            num_rungs=1,
            intact_receptors=[(0, False)],
            primary_matches=[],
            secondary_hops=[(1, 0)],
            conserved_parent_rungs={1},
        )
        self.assertEqual(cert_broken_sec.max_flow, 0)
        self.assertEqual(cert_broken_sec.dropped_broken_or_unknown_secondary_hops, 1)
        self.assertEqual(cert_broken_sec.total_rejected_hops, 1)

    def test_crushing_quorum_detects_sticky_mirage(self) -> None:
        mirage = check_crushing_quorum_transition(2, 5, 2, quorum_req=9, aura_drain=3)
        self.assertTrue(mirage["sticky_would_admit"])
        self.assertTrue(mirage["crushed_by_gate_slam"])
        self.assertEqual(mirage["required_locked_floor"], 7)
        safe = check_crushing_quorum_transition(9, 0, 0, quorum_req=9, aura_drain=3)
        self.assertTrue(safe["turn_end_quorum_holds"])

    def test_single_channel_impossibility_and_two_channel_certificate(self) -> None:
        # Exercise real module function across p = k/20.
        for k in range(1, 21):
            p = Fraction(k, 20)
            gap = single_channel_floating_drift_margin(
                p_seed=p,
                r_drift_null=Fraction(19, 1),
                r_drift_mitosis=Fraction(11, 1),
                c_mitosis=Fraction(1, 4),
            )
            self.assertLess(gap, Fraction(1, 60))

        # eps_star explicitly depends on r_drift (19/160 at r=1, 19/240 at r=11, 1/16 at r=19).
        expected = [
            (Fraction(1, 1), Fraction(19, 160)),
            (Fraction(11, 1), Fraction(19, 240)),
            (Fraction(19, 1), Fraction(1, 16)),
        ]
        for r_val, want_eps in expected:
            cert = certify_two_channel_mitosis_farkas(Fraction(1, 20), r_val, Fraction(1, 4))
            self.assertEqual(cert["eps_star"], want_eps)
            self.assertTrue(cert["certified_above_ceiling"])
            self.assertTrue(
                verify_two_channel_mitosis_certificate(cert, Fraction(1, 20), r_val, Fraction(1, 4))
            )

        # Range certification over r in [1, 19] binds at worst-case endpoint r=19 (1/16 > 1/60).
        rng = certify_two_channel_margin_over_drift_range(
            Fraction(1, 20), Fraction(1, 1), Fraction(19, 1), Fraction(1, 4)
        )
        self.assertEqual(rng["min_eps_star"], Fraction(1, 16))
        self.assertEqual(rng["max_eps_star"], Fraction(19, 160))
        self.assertTrue(rng["certified_for_all_r_in_range"])

        # Negative case: large r_drift pushes eps_star below 1/60 ceiling.
        uncert = certify_two_channel_mitosis_farkas(Fraction(1, 20), Fraction(200, 1), Fraction(1, 4))
        self.assertFalse(uncert["certified_above_ceiling"])
        self.assertIsNone(uncert["farkas_dual_witness"])
        self.assertTrue(
            verify_two_channel_mitosis_certificate(uncert, Fraction(1, 20), Fraction(200, 1), Fraction(1, 4))
        )
        # Forged claim on an uncertifiable instance must fail verification.
        forged = dict(uncert)
        forged["certified_above_ceiling"] = True
        forged["farkas_dual_witness"] = {
            "dual_normal": (Fraction(0, 1), Fraction(1, 1)),
            "l1_norm": Fraction(1, 1),
            "separating_threshold": uncert["u_channel"] / 2,
            "certified_l_inf_margin": uncert["eps_star"],
            "slack_above_ceiling": uncert["slack_above_ceiling"],
        }
        self.assertFalse(
            verify_two_channel_mitosis_certificate(forged, Fraction(1, 20), Fraction(200, 1), Fraction(1, 4))
        )

        # Invalid parameters must raise ValueError (not ZeroDivisionError).
        with self.assertRaises(ValueError):
            certify_two_channel_mitosis_farkas(Fraction(1, 2), Fraction(-1, 1), Fraction(1, 4))
        with self.assertRaises(ValueError):
            certify_two_channel_mitosis_farkas(Fraction(1, 20), Fraction(0, 1), Fraction(1, 4))
        with self.assertRaises(ValueError):
            certify_two_channel_mitosis_farkas(Fraction(1, 20), Fraction(11, 1), Fraction(-1, 4))

    def test_shard_midrank_normalization_monotone_invariance_and_nan_rejection(self) -> None:
        raw = {"a": [0.1, 0.4, 0.9], "b": [10.2, 10.5, 11.0]}
        shifted = {"a": [-4.9, -4.6, -4.1], "b": [100.2, 100.5, 101.0]}
        exp_scaled = {"a": [math.exp(x) for x in raw["a"]], "b": [math.exp(x) for x in raw["b"]]}
        self.assertEqual(normalize_shard_midranks(raw), normalize_shard_midranks(shifted))
        self.assertEqual(normalize_shard_midranks(raw), normalize_shard_midranks(exp_scaled))

        for bad in ([float("nan"), 0.3, 0.1], [0.3, float("nan"), 0.1], [0.1, float("inf")], [float("-inf")]):
            with self.assertRaises(ValueError):
                normalize_shard_midranks({"x": bad})


if __name__ == "__main__":
    unittest.main()
