#!/usr/bin/env python3
"""Uint256 and zero-address edges for the ledger contracts (Refs #398, #44).

CI has no Solidity compiler or EVM, so this file does not compile or execute
the contracts. It pins two things that can be checked without one:

  - The creator-share formula in WeftTokenTissue.sol, modelled in Python,
    equals the exact floor of 85% at the uint256 edges where the old
    unchecked product wrapped, and at the ordinary amounts where the split
    must stay unchanged.
  - The source guards the contracts carry: the decomposed share computed
    before the unchecked block, the zero-address refusals in the token, and
    the zero-claimant refusal in ProvenanceRegistry.verifyAttribution.

Executed conformance stays with #44.
"""

from __future__ import annotations

import random
import re
import unittest
from pathlib import Path

LEDGER_DIR = Path(__file__).resolve().parents[1] / "ledger"
UINT256_MAX = 2**256 - 1


def _read(name: str) -> str:
    return (LEDGER_DIR / name).read_text(encoding="utf-8")


def _function_body(source: str, name: str) -> str:
    start = source.index(f"function {name}")
    brace = source.index("{", start)
    depth = 0
    for index in range(brace, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[brace : index + 1]
    raise AssertionError(f"unbalanced braces in {name}")


def _constants(source: str) -> tuple[int, int]:
    share = re.search(r"CREATOR_SHARE_BPS = (\d+);", source)
    denom = re.search(r"BPS_DENOMINATOR = (\d+);", source)
    assert share is not None and denom is not None
    return int(share.group(1)), int(denom.group(1))


class TestExcisionShareArithmetic(unittest.TestCase):
    def setUp(self) -> None:
        self.share_bps, self.denom = _constants(_read("WeftTokenTissue.sol"))

    def _decomposed(self, value: int) -> int:
        return (value // self.denom) * self.share_bps + (
            (value % self.denom) * self.share_bps
        ) // self.denom

    def _old_unchecked(self, value: int) -> int:
        return ((value * self.share_bps) % 2**256) // self.denom

    def test_share_constants_are_85_15(self) -> None:
        self.assertEqual((self.share_bps, self.denom), (8500, 10000))

    def test_ordinary_amounts_keep_the_old_split(self) -> None:
        # Includes the #44 remainder vectors. Amount 1 keeps share 0 here;
        # the simulator rounds it to 1, and that policy question stays open.
        for value in (0, 1, 2, 6, 7, 19, 20, 21, 100, 9999, 10000, 10001, 10**18):
            with self.subTest(value=value):
                self.assertEqual(self._decomposed(value), self._old_unchecked(value))
                self.assertEqual(
                    self._decomposed(value), (value * self.share_bps) // self.denom
                )

    def test_uint256_edges_where_the_old_product_wrapped(self) -> None:
        threshold = 2**256 // self.share_bps
        self.assertEqual(self._old_unchecked(threshold), self._decomposed(threshold))
        for value in (threshold + 1, 2**255, UINT256_MAX - 1, UINT256_MAX):
            with self.subTest(value=value):
                self.assertNotEqual(self._old_unchecked(value), self._decomposed(value))
                self.assertEqual(
                    self._decomposed(value), (value * self.share_bps) // self.denom
                )
        self.assertEqual(self._old_unchecked(2**255), 0)

    def test_decomposed_products_cannot_overflow(self) -> None:
        rng = random.Random(398)
        values = [UINT256_MAX, 2**255, 2**256 // self.share_bps + 1]
        values += [rng.getrandbits(rng.choice([8, 32, 64, 128, 200, 256])) for _ in range(2000)]
        for value in values:
            self.assertLessEqual((value // self.denom) * self.share_bps, UINT256_MAX)
            self.assertLess((value % self.denom) * self.share_bps, 85_000_000)
            self.assertEqual(
                self._decomposed(value), (value * self.share_bps) // self.denom
            )
            self.assertLessEqual(self._decomposed(value), value)


class TestContractSourceGuards(unittest.TestCase):
    def test_excision_share_is_decomposed_before_the_unchecked_block(self) -> None:
        body = _function_body(_read("WeftTokenTissue.sol"), "executeExcisionValve")
        self.assertIn("(value / BPS_DENOMINATOR) * CREATOR_SHARE_BPS", body)
        self.assertIn("((value % BPS_DENOMINATOR) * CREATOR_SHARE_BPS) / BPS_DENOMINATOR", body)
        self.assertNotIn("(value * CREATOR_SHARE_BPS)", body)
        self.assertLess(body.index("uint256 creatorShare"), body.index("unchecked"))

    def test_token_refuses_zero_addresses(self) -> None:
        source = _read("WeftTokenTissue.sol")
        guards = {
            "approve": 'require(spender != address(0), "ASL_ERROR: APPROVE_TO_ZERO_ADDRESS");',
            "executeExcisionValve": 'require(swarm != address(0), "ASL_ERROR: INVALID_SWARM_ADDRESS");',
            "setHarnessAuthorization": 'require(harness != address(0), "ASL_ERROR: INVALID_HARNESS_ADDRESS");',
            "slashRogueSwarm": 'require(recipient != address(0), "ASL_ERROR: INVALID_RECIPIENT_ADDRESS");',
        }
        for name, guard in guards.items():
            with self.subTest(function=name):
                self.assertIn(guard, _function_body(source, name))
        excision = _function_body(source, "executeExcisionValve")
        self.assertIn(
            'require(weightHash != bytes32(0), "ASL_ERROR: INVALID_WEIGHT_HASH");',
            excision,
        )

    def test_verify_attribution_refuses_the_zero_claimant(self) -> None:
        body = _function_body(_read("ProvenanceRegistry.sol"), "verifyAttribution")
        self.assertIn("if (claimant == address(0)) return false;", body)
        self.assertLess(body.index("claimant == address(0)"), body.index("for ("))


if __name__ == "__main__":
    unittest.main()
