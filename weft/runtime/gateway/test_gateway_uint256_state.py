"""Uint256 bounds and constructor state checks for the ledger simulator (#394)."""

from __future__ import annotations

import unittest

from weft.runtime.gateway.gateway import (
    MAX_UINT256,
    ZERO_ADDRESS,
    LedgerTriadSimulator,
    StructuralDisputeRecord,
)


def _record(**overrides: object) -> StructuralDisputeRecord:
    fields = {
        "dispute_id": 2,
        "reporting_harness": "0xHarness",
        "rogue_swarm": "0xRogue",
        "corrupted_weight_hash": "0xWeight",
        "tension_telemetry": 90.0,
    }
    fields.update(overrides)
    return StructuralDisputeRecord(**fields)  # type: ignore[arg-type]


class Uint256BoundTests(unittest.TestCase):
    def test_mint_up_to_the_maximum_and_no_further(self) -> None:
        sim = LedgerTriadSimulator(total_supply=0)
        sim.allocate_metabolic_seed(sim.governor_core, "0xSwarm", MAX_UINT256)
        self.assertEqual(sim.total_supply, MAX_UINT256)
        self.assertEqual(sim.balances["0xSwarm"], MAX_UINT256)
        with self.assertRaises(ValueError):
            sim.allocate_metabolic_seed(sim.governor_core, "0xSwarm", 1)
        self.assertEqual(sim.total_supply, MAX_UINT256)
        self.assertEqual(sim.balances["0xSwarm"], MAX_UINT256)

    def test_mint_past_the_maximum_refused_without_state_change(self) -> None:
        sim = LedgerTriadSimulator()
        before = (sim.total_supply, dict(sim.balances), list(sim.event_log))
        with self.assertRaises(ValueError):
            sim.allocate_metabolic_seed(sim.governor_core, "0xSwarm", MAX_UINT256 + 1)
        self.assertEqual(
            (sim.total_supply, dict(sim.balances), list(sim.event_log)), before
        )

    def test_constructor_supply_and_penalty_bounds(self) -> None:
        sim = LedgerTriadSimulator(
            total_supply=MAX_UINT256, critical_fraction_penalty=MAX_UINT256
        )
        self.assertEqual(sim.balances[sim.governor_core], MAX_UINT256)
        for kwargs in (
            {"total_supply": MAX_UINT256 + 1},
            {"critical_fraction_penalty": MAX_UINT256 + 1},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    LedgerTriadSimulator(**kwargs)

    def test_excision_value_and_creator_overflow(self) -> None:
        sim = LedgerTriadSimulator(
            total_supply=0, balances={"0xSwarm": 1000, "0xCreator": MAX_UINT256}
        )
        with self.assertRaises(ValueError):
            sim.execute_excision_valve(
                sim.governor_core, "0xSwarm", "0xCreator", MAX_UINT256 + 1, "0xW"
            )
        before = (dict(sim.balances), sim.total_supply, list(sim.event_log))
        with self.assertRaises(ValueError):
            sim.execute_excision_valve(
                sim.governor_core, "0xSwarm", "0xCreator", 100, "0xW"
            )
        self.assertEqual((dict(sim.balances), sim.total_supply, list(sim.event_log)), before)

    def test_excision_to_self_at_the_maximum_still_works(self) -> None:
        sim = LedgerTriadSimulator(total_supply=0, balances={"0xSwarm": MAX_UINT256})
        creator_share, burn_share = sim.execute_excision_valve(
            sim.governor_core, "0xSwarm", "0xSwarm", 100, "0xW"
        )
        self.assertEqual((creator_share, burn_share), (85, 15))
        self.assertEqual(sim.balances["0xSwarm"], MAX_UINT256 - 15)

    def test_slash_recipient_overflow_leaves_dispute_open(self) -> None:
        sim = LedgerTriadSimulator(
            balances={"0xRogue": 10**21, "0xCreator": MAX_UINT256}
        )
        sim.register_genotype("0xCreator", "0xW", "0xGen0")
        dispute_id = sim.report_tension_fracture("0xHarness", "0xRogue", "0xW", 90.0)
        before = (dict(sim.balances), list(sim.event_log))
        with self.assertRaises(ValueError):
            sim.adjudicate_tension_dispute(sim.governor_core, dispute_id, True)
        self.assertEqual((dict(sim.balances), list(sim.event_log)), before)
        self.assertFalse(sim.disputes[dispute_id].adjudicated)
        # The same dispute can still be dismissed after the refused slash.
        self.assertIsNone(
            sim.adjudicate_tension_dispute(sim.governor_core, dispute_id, False)
        )

    def test_split_remainder_vectors(self) -> None:
        # The shared remainder list from #44, at the current Python split.
        expected = {
            0: (0, 0),
            1: (1, 0),
            2: (2, 0),
            6: (6, 0),
            7: (6, 1),
            19: (17, 2),
            20: (17, 3),
            21: (18, 3),
        }
        for value, split in expected.items():
            with self.subTest(value=value):
                sim = LedgerTriadSimulator(total_supply=0, balances={"0xSwarm": value})
                self.assertEqual(
                    sim.execute_excision_valve(
                        sim.governor_core, "0xSwarm", "0xCreator", value, "0xW"
                    ),
                    split,
                )


class ConstructorStateTests(unittest.TestCase):
    def test_string_authorization_refused(self) -> None:
        with self.assertRaises(TypeError):
            LedgerTriadSimulator(authorized_harnesses={"0xH": "false"})  # type: ignore[dict-item]
        sim = LedgerTriadSimulator(authorized_harnesses={"0xH": False})
        sim.allocate_metabolic_seed(sim.governor_core, "0xSwarm", 1000)
        with self.assertRaises(PermissionError):
            sim.execute_excision_valve("0xH", "0xSwarm", "0xCreator", 100, "0xW")

    def test_bad_balances_refused(self) -> None:
        for balances in (
            {"0xSwarm": -5},
            {"0xSwarm": "100"},
            {"0xSwarm": True},
            {"0xSwarm": MAX_UINT256 + 1},
            {ZERO_ADDRESS: 10},
            {"0xSwarm": 10, " 0xSwarm ": 20},
        ):
            with self.subTest(balances=balances):
                with self.assertRaises(ValueError):
                    LedgerTriadSimulator(balances=balances)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            LedgerTriadSimulator(balances=[])  # type: ignore[arg-type]

    def test_bad_registries_and_lineage_refused(self) -> None:
        for kwargs in (
            {"registries": {"0xW": ZERO_ADDRESS}},
            {"registries": {"0xW": "  "}},
            {"lineage_dag": {"0xA": "0xA"}},
            {"lineage_dag": {"0xA": "0xMissing"}},
            {"lineage_dag": {"0xA": "0xB", "0xB": "0xA"}},
            {
                "registries": {"0xRoot": "0xCreator"},
                "lineage_dag": {"0xA": "0xB", "0xB": "0xRoot"},
                "max_lineage_depth": 2,
            },
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    LedgerTriadSimulator(**kwargs)  # type: ignore[arg-type]

    def test_valid_restored_lineage_resolves(self) -> None:
        sim = LedgerTriadSimulator(
            registries={"0xRoot": "0xCreator"},
            lineage_dag={"0xChild": "0xMid", "0xMid": "0xRoot"},
        )
        self.assertEqual(sim.get_creator("0xChild"), "0xCreator")

    def test_bad_disputes_refused(self) -> None:
        for disputes in (
            {1: "junk"},
            {2: object()},
            {-5: _record(dispute_id=1)},
            {0: _record(dispute_id=1)},
            {3: _record(dispute_id=2)},
        ):
            with self.subTest(disputes=disputes):
                with self.assertRaises((TypeError, ValueError)):
                    LedgerTriadSimulator(disputes=disputes)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            LedgerTriadSimulator(disputes=[])  # type: ignore[arg-type]

    def test_mutated_record_refused_on_restore(self) -> None:
        record = _record()
        record.adjudicated = True
        with self.assertRaises(ValueError):
            LedgerTriadSimulator(disputes={2: record})

    def test_bad_event_log_refused(self) -> None:
        with self.assertRaises(TypeError):
            LedgerTriadSimulator(event_log="junk")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            LedgerTriadSimulator(event_log=[{"event": "X"}, "junk"])  # type: ignore[list-item]
        sim = LedgerTriadSimulator(event_log=[{"event": "X"}])
        self.assertEqual(sim.event_log, [{"event": "X"}])

    def test_record_fields_checked_at_construction(self) -> None:
        for overrides in (
            {"dispute_id": 0},
            {"reporting_harness": ZERO_ADDRESS},
            {"rogue_swarm": "  "},
            {"corrupted_weight_hash": ""},
            {"tension_telemetry": float("nan")},
            {"adjudicated": True},
            {"adjudicated": True, "confirmed_malicious": True},
            {"adjudicated": True, "confirmed_malicious": False, "recipient": "0xR"},
            {"confirmed_malicious": False},
        ):
            with self.subTest(overrides=overrides):
                with self.assertRaises((TypeError, ValueError)):
                    _record(**overrides)
        with self.assertRaises(TypeError):
            _record(adjudicated="false")
        record = _record(tension_telemetry=90, reporting_harness=" 0xHarness ")
        self.assertEqual(record.tension_telemetry, 90.0)
        self.assertEqual(record.reporting_harness, "0xHarness")

    def test_valid_restored_state_still_operates(self) -> None:
        sim = LedgerTriadSimulator(
            balances={"0xRogue": 10**21},
            authorized_harnesses={"0xHarness": True},
            registries={"0xW": "0xCreator"},
            disputes={2: _record(corrupted_weight_hash="0xW")},
            event_log=[{"event": "TensionAlertLog", "disputeId": 2}],
        )
        self.assertEqual(sim.adjudicate_tension_dispute(sim.governor_core, 2, True), "0xCreator")
        self.assertEqual(sim.report_tension_fracture("0xHarness", "0xRogue", "0xW", 91.0), 3)


if __name__ == "__main__":
    unittest.main()
