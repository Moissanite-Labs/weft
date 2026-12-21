#!/usr/bin/env python3
"""Admin-path guards for TensionGovernor.sol (Refs #400, #44).

CI has no Solidity compiler or EVM, so this file does not compile or
execute the contract. It pins the source shape the fix in #400 adds:

  - an event from each admin change that used to leave no log entry,
  - the mint return value checked in allocateMetabolicSeed,
  - a named refusal before the core contracts are set, on the paths
    that call into them,
  - a zero harness refused in changeHarnessVerification,
  - a contract comment that claims only what the policy does.

Executed conformance stays with #44.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

LEDGER_DIR = Path(__file__).resolve().parents[1] / "ledger"


def _read() -> str:
    return (LEDGER_DIR / "TensionGovernor.sol").read_text(encoding="utf-8")


def _function(source: str, name: str) -> tuple[str, str]:
    """Return the signature line and the body of one contract function."""
    start = source.index(f"function {name}(")
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start:brace], source[brace : index + 1]
    raise AssertionError(f"unbalanced braces in {name}")


class TestGovernorAdminEvents(unittest.TestCase):
    def test_admin_events_are_declared(self) -> None:
        source = _read()
        for declaration in (
            "event CoreContractsSet(address indexed tokenTissue, address indexed provenanceRegistry);",
            "event IndependentAdjudicatorPolicySet(bool enforced);",
            "event WeaverCoreTransferred(address indexed previousWeaver, address indexed newWeaver);",
        ):
            with self.subTest(declaration=declaration):
                self.assertIn(declaration, source)

    def test_admin_changes_emit_their_event(self) -> None:
        source = _read()
        emits = {
            "setCoreContracts": "emit CoreContractsSet(_tokenTissue, _provenanceRegistry);",
            "setIndependentAdjudicatorPolicy": "emit IndependentAdjudicatorPolicySet(enforced);",
            "transferWeaverCore": "emit WeaverCoreTransferred(previousWeaver, newWeaver);",
        }
        for name, emit in emits.items():
            with self.subTest(function=name):
                _, body = _function(source, name)
                self.assertIn(emit, body)

    def test_weaver_transfer_records_the_previous_weaver(self) -> None:
        _, body = _function(_read(), "transferWeaverCore")
        self.assertIn("address previousWeaver = technicalWeaverCore;", body)
        self.assertLess(
            body.index("address previousWeaver"),
            body.index("technicalWeaverCore = newWeaver;"),
        )


class TestGovernorGuards(unittest.TestCase):
    def test_mint_return_value_is_checked(self) -> None:
        _, body = _function(_read(), "allocateMetabolicSeed")
        self.assertIn("require(", body)
        self.assertIn("tokenTissue.mintMetabolicAllocation(recipient, value)", body)
        self.assertIn('"ASL_ERROR: MINT_ALLOCATION_FAILED"', body)
        # The bare call that discarded the result is gone.
        self.assertIsNone(
            re.search(
                r"^\s*tokenTissue\.mintMetabolicAllocation\(recipient, value\);",
                body,
                re.M,
            )
        )

    def test_core_contracts_guard_is_named_and_shared(self) -> None:
        source = _read()
        self.assertIn("modifier coreContractsSet()", source)
        self.assertIn('"ASL_ERROR: CORE_CONTRACTS_NOT_SET"', source)
        for name in ("allocateMetabolicSeed", "changeHarnessVerification"):
            with self.subTest(function=name):
                signature, _ = _function(source, name)
                self.assertIn("coreContractsSet", signature)

    def test_confirmed_adjudication_refuses_before_setup(self) -> None:
        _, body = _function(_read(), "adjudicateTensionDispute")
        self.assertIn('"ASL_ERROR: CORE_CONTRACTS_NOT_SET"', body)
        # The refusal lands before the dispute is marked adjudicated and
        # before either external call. The rejected path needs no guard,
        # so the check sits inside the confirmMalicious branch.
        self.assertLess(
            body.index("CORE_CONTRACTS_NOT_SET"),
            body.index("dispute.adjudicated = true;"),
        )
        self.assertLess(
            body.index("CORE_CONTRACTS_NOT_SET"),
            body.index("provenanceRegistry.getCreator"),
        )

    def test_zero_harness_is_refused(self) -> None:
        _, body = _function(_read(), "changeHarnessVerification")
        guard = 'require(harness != address(0), "ASL_ERROR: INVALID_HARNESS_ADDRESS");'
        self.assertIn(guard, body)
        self.assertLess(
            body.index(guard),
            body.index("tokenTissue.setHarnessAuthorization"),
        )

    def test_comment_claims_only_what_the_policy_does(self) -> None:
        source = _read()
        self.assertNotIn("cannot self-award a slash", source)
        self.assertIn("It is not a separation of powers", source)


if __name__ == "__main__":
    unittest.main()
