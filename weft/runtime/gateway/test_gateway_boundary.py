"""Boundary checks for the gateway RPC guard and ledger simulator (#304)."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from weft.runtime.gateway.gateway import (
    ZERO_BYTES32,
    LedgerTriadSimulator,
    StructuralDisputeRecord,
    load_gateway_private_key,
    validate_rpc_endpoint,
)


class RpcEndpointBoundaryTests(unittest.TestCase):
    def test_valid_endpoints_still_pass(self) -> None:
        self.assertEqual(
            validate_rpc_endpoint("http://127.0.0.1:8545"), "http://127.0.0.1:8545"
        )
        self.assertEqual(
            validate_rpc_endpoint("http://localhost"), "http://localhost"
        )
        self.assertEqual(
            validate_rpc_endpoint("https://rpc.example.org/v3/key", allow_remote=True),
            "https://rpc.example.org/v3/key",
        )

    def test_invalid_port_rejected(self) -> None:
        for url in (
            "http://127.0.0.1:99999",
            "http://127.0.0.1:abc",
            "http://127.0.0.1:-1",
            "http://127.0.0.1:0",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validate_rpc_endpoint(url)

    def test_missing_host_rejected_even_when_remote_allowed(self) -> None:
        for url in ("http:///path", "https://:8545"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validate_rpc_endpoint(url, allow_remote=True)

    def test_whitespace_and_control_characters_rejected(self) -> None:
        for url in (
            " http://127.0.0.1:8545",
            "http://127.0.0.1:8545 ",
            "http://127.0.0.1:8545\n",
            "http://127.0.0.1\t:8545",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    validate_rpc_endpoint(url)

    def test_remote_host_still_refused_without_allow_remote(self) -> None:
        with self.assertRaises(PermissionError):
            validate_rpc_endpoint("https://rpc.example.org:8545")


class PrivateKeyBoundaryTests(unittest.TestCase):
    def test_bad_variable_name_rejected(self) -> None:
        for name in (123, None, "", "   "):
            with self.subTest(name=name):
                with self.assertRaises(TypeError):
                    load_gateway_private_key(name)  # type: ignore[arg-type]

    def test_value_still_read_and_stripped(self) -> None:
        with mock.patch.dict(os.environ, {"WEFT_TEST_KEY": "  abc  "}):
            self.assertEqual(load_gateway_private_key("WEFT_TEST_KEY"), "abc")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(load_gateway_private_key("WEFT_TEST_KEY"))


class IdentityBoundaryTests(unittest.TestCase):
    def test_padded_weight_hash_is_the_same_genotype(self) -> None:
        sim = LedgerTriadSimulator()
        sim.register_genotype("0xCreatorA", "0xW1", "0xGen0")
        with self.assertRaises(ValueError):
            sim.register_genotype("0xCreatorB", " 0xW1 ", "0xGen0")
        self.assertEqual(list(sim.registries), ["0xW1"])
        self.assertEqual(sim.get_creator(" 0xW1 "), "0xCreatorA")

    def test_padded_governor_and_caller_match(self) -> None:
        sim = LedgerTriadSimulator(governor_core=" 0xGov ")
        self.assertEqual(sim.governor_core, "0xGov")
        sim.allocate_metabolic_seed("0xGov", " 0xSwarm ", 10)
        self.assertEqual(sim.balances["0xSwarm"], 10)
        self.assertNotIn(" 0xSwarm ", sim.balances)

    def test_padded_harness_authorization_applies(self) -> None:
        sim = LedgerTriadSimulator()
        sim.set_harness_authorization(sim.governor_core, " 0xHarness ", True)
        sim.allocate_metabolic_seed(sim.governor_core, "0xSwarm", 1000)
        creator_share, _ = sim.execute_excision_valve(
            "0xHarness", "0xSwarm", "0xCreator", 100, "0xW1"
        )
        self.assertGreater(creator_share, 0)

    def test_genotype_root_must_be_a_non_empty_string(self) -> None:
        sim = LedgerTriadSimulator()
        for root in (None, 7, "", "   "):
            with self.subTest(root=root):
                with self.assertRaises(ValueError):
                    sim.register_genotype("0xCreatorA", "0xW1", root)  # type: ignore[arg-type]
        self.assertEqual(sim.registries, {})

    def test_zero_genotype_root_stays_allowed(self) -> None:
        sim = LedgerTriadSimulator()
        sim.register_genotype("0xCreatorA", "0xW1", ZERO_BYTES32)
        self.assertEqual(sim.get_creator("0xW1"), "0xCreatorA")

    def test_get_creator_unknown_input_returns_none(self) -> None:
        sim = LedgerTriadSimulator()
        for value in (["x"], None, 7, "", "   ", "0xMissing"):
            with self.subTest(value=value):
                self.assertIsNone(sim.get_creator(value))  # type: ignore[arg-type]


class DisputeIdBoundaryTests(unittest.TestCase):
    def _funded_sim(self, **kwargs: object) -> LedgerTriadSimulator:
        sim = LedgerTriadSimulator(**kwargs)  # type: ignore[arg-type]
        sim.allocate_metabolic_seed(sim.governor_core, "0xRogue", 10**21)
        return sim

    def test_ids_start_at_one_and_move_forward(self) -> None:
        sim = self._funded_sim()
        self.assertEqual(sim.report_tension_fracture("0xH", "0xRogue", "0xW", 90.0), 1)
        self.assertEqual(sim.report_tension_fracture("0xH", "0xRogue", "0xW", 91.0), 2)

    def test_existing_record_is_not_overwritten(self) -> None:
        existing = StructuralDisputeRecord(
            dispute_id=2,
            reporting_harness="0xH",
            rogue_swarm="0xRogue",
            corrupted_weight_hash="0xW",
            tension_telemetry=90.0,
        )
        sim = self._funded_sim(disputes={2: existing})
        dispute_id = sim.report_tension_fracture("0xH", "0xRogue", "0xW", 90.0)
        self.assertEqual(dispute_id, 3)
        self.assertIs(sim.disputes[2], existing)

    def test_removed_id_is_not_reused(self) -> None:
        sim = self._funded_sim()
        first = sim.report_tension_fracture("0xH", "0xRogue", "0xW", 90.0)
        del sim.disputes[first]
        second = sim.report_tension_fracture("0xH", "0xRogue", "0xW", 91.0)
        self.assertEqual(second, first + 1)


if __name__ == "__main__":
    unittest.main()
