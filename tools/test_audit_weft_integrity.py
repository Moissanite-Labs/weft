#!/usr/bin/env python3
"""Unit tests for `tools/audit_weft_integrity.py` (pipe-safe parser + 2-tier tamper probe)."""

from __future__ import annotations

import math
import unittest

from tools.audit_weft_integrity import (
    canonical_json_sha256,
    probe_json_certificate_tamper_in_memory,
    split_markdown_table_row_pipe_safe,
)


def _strict_verifier(cert: dict) -> bool:
    """A witness-checking verifier: valid outer hash AND a consistent inner claim."""
    if canonical_json_sha256(cert) != cert.get("certificate_sha256"):
        return False
    return cert.get("claim_ok") is True


def _lazy_hash_only_verifier(cert: dict) -> bool:
    """A verifier that trusts the outer SHA-256 alone."""
    return cert.get("certificate_sha256") == canonical_json_sha256(cert)


def _sample_cert() -> dict:
    cert = {"claim_ok": True, "bound_q": "1/60", "witness": "short_rational_witness"}
    cert["certificate_sha256"] = canonical_json_sha256(cert)
    return cert


class TestPipeSafeSplit(unittest.TestCase):
    def test_preserves_norm_bars_and_escapes(self) -> None:
        row = "| P01 | VERIFIED | Error `|e_p| <= delta` and norm \\|x\\| <= 1 | Replay `python3 verify.py` |"
        cells = split_markdown_table_row_pipe_safe(row)
        self.assertEqual(len(cells), 4)
        self.assertEqual(cells[0], "P01")
        self.assertEqual(cells[1], "VERIFIED")
        self.assertIn("`|e_p| <= delta`", cells[2])
        self.assertIn("|x|", cells[2])
        self.assertEqual(cells[3], "Replay `python3 verify.py`")

    def test_plain_row_unchanged(self) -> None:
        self.assertEqual(
            split_markdown_table_row_pipe_safe("| a | b | c |"),
            ["a", "b", "c"],
        )

    def test_unbalanced_backtick_treated_as_code_span(self) -> None:
        cells = split_markdown_table_row_pipe_safe("| `x | y |")
        self.assertEqual(cells, ["`x | y |"])


    def test_double_backtick_span_stays_one_cell(self) -> None:
        # Review 5907258856 item 3: a run of backticks opens a span that only
        # a run of the same length closes.
        self.assertEqual(
            split_markdown_table_row_pipe_safe("| a | ``|x|`` | b |"),
            ["a", "``|x|``", "b"],
        )

    def test_double_backtick_span_holds_single_backtick(self) -> None:
        self.assertEqual(
            split_markdown_table_row_pipe_safe("| a | `` `|` `` | b |"),
            ["a", "`` `|` ``", "b"],
        )

    def test_backslash_kept_inside_code_span(self) -> None:
        self.assertEqual(
            split_markdown_table_row_pipe_safe("| a | `\\|` | b |"),
            ["a", "`\\|`", "b"],
        )

    def test_escape_outside_code_span_still_applies(self) -> None:
        self.assertEqual(
            split_markdown_table_row_pipe_safe("| a \\| b | c |"),
            ["a | b", "c"],
        )

    def test_empty_cells_are_kept(self) -> None:
        cases = [
            ("| a |  |", ["a", ""]),
            ("|  | b |", ["", "b"]),
            ("|  |  |", ["", ""]),
            ("||", [""]),
            ("a||", ["a", ""]),
            ("| a | b |", ["a", "b"]),
            ("a | b", ["a", "b"]),
            ("", []),
        ]
        for row, expected in cases:
            with self.subTest(row=row):
                self.assertEqual(split_markdown_table_row_pipe_safe(row), expected)


def _seal(cert: dict) -> dict:
    cert = dict(cert)
    cert["certificate_sha256"] = canonical_json_sha256(cert)
    return cert


def _claim_only_verifier(cert: dict) -> bool:
    """Checks the hash and `claim_ok`, ignores the input flag `active`."""
    if canonical_json_sha256(cert) != cert.get("certificate_sha256"):
        return False
    return cert.get("claim_ok") is True


def _nested_claim_verifier(cert: dict) -> bool:
    """Checks the hash and a verdict nested under `witness`."""
    if canonical_json_sha256(cert) != cert.get("certificate_sha256"):
        return False
    witness = cert.get("witness")
    return isinstance(witness, dict) and witness.get("claim_ok") is True


class TestTwoTierTamperProbe(unittest.TestCase):
    def test_strict_verifier_passes_both_probes(self) -> None:
        res = probe_json_certificate_tamper_in_memory(_sample_cert(), _strict_verifier)
        self.assertTrue(res["ok"], res)

    def test_lazy_hash_only_verifier_caught_by_probe_2(self) -> None:
        res = probe_json_certificate_tamper_in_memory(_sample_cert(), _lazy_hash_only_verifier)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")

    def test_base_certificate_rejected(self) -> None:
        bad = _sample_cert()
        bad["claim_ok"] = False
        res = probe_json_certificate_tamper_in_memory(bad, _strict_verifier)
        self.assertEqual(res["reason"], "baseline_certificate_rejected")

    def test_input_flag_ahead_of_verdict_is_not_hash_only(self) -> None:
        # Review 5907258856 item 1: `active` sorts before `claim_ok`. A checker
        # that enforces `claim_ok` and ignores `active` is not hash-only.
        cert = _seal({"active": True, "claim_ok": True})
        res = probe_json_certificate_tamper_in_memory(cert, _claim_only_verifier)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["rejected_path"], ["claim_ok"])

    def test_nested_verdict_is_visited(self) -> None:
        cert = _seal({"version": 1, "witness": {"claim_ok": True}})
        res = probe_json_certificate_tamper_in_memory(cert, _nested_claim_verifier)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["rejected_path"], ["witness", "claim_ok"])

    def test_nested_hash_only_reports_every_mutated_path(self) -> None:
        cert = _seal({"version": 1, "witness": {"claim_ok": True}})
        res = probe_json_certificate_tamper_in_memory(cert, _lazy_hash_only_verifier)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")
        self.assertIn(["witness", "claim_ok"], res["mutated_paths"])
        self.assertIn(["version"], res["mutated_paths"])

    def test_float_only_bound_hash_only_is_caught(self) -> None:
        cert = _seal({"eps_bound": 0.25})
        res = probe_json_certificate_tamper_in_memory(cert, _lazy_hash_only_verifier)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")
        self.assertEqual(res["mutated_paths"], [["eps_bound"]])

    def test_named_verdict_paths_must_each_be_enforced(self) -> None:
        cert = _seal({"active": True, "claim_ok": True})
        res = probe_json_certificate_tamper_in_memory(
            cert, _claim_only_verifier, verdict_paths=[["claim_ok"], ["active"]]
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")
        self.assertEqual(res["mutated_path"], ["active"])

    def test_missing_digest_returns_reason(self) -> None:
        # Review 5907258856 item 2.
        res = probe_json_certificate_tamper_in_memory(
            {"claim_ok": True}, lambda c: c.get("claim_ok") is True
        )
        self.assertEqual(res, {"ok": False, "reason": "digest_missing"})

    def test_empty_digest_returns_reason(self) -> None:
        res = probe_json_certificate_tamper_in_memory(
            {"claim_ok": True, "certificate_sha256": ""}, lambda c: c.get("claim_ok") is True
        )
        self.assertEqual(res, {"ok": False, "reason": "digest_empty"})

    def test_non_string_digest_returns_reason(self) -> None:
        res = probe_json_certificate_tamper_in_memory(
            {"claim_ok": True, "certificate_sha256": 7}, lambda c: c.get("claim_ok") is True
        )
        self.assertEqual(res, {"ok": False, "reason": "digest_not_a_string"})

    def test_empty_verdict_paths_does_not_pass(self) -> None:
        res = probe_json_certificate_tamper_in_memory(
            _sample_cert(), _lazy_hash_only_verifier, verdict_paths=[]
        )
        self.assertEqual(res, {"ok": False, "reason": "verdict_paths_empty"})

    def test_malformed_verdict_paths_return_reason(self) -> None:
        for verdict_paths in (123, "claim_ok", ["claim_ok"], [[]], [[True]], [[1.5]]):
            with self.subTest(verdict_paths=verdict_paths):
                res = probe_json_certificate_tamper_in_memory(
                    _sample_cert(),
                    _lazy_hash_only_verifier,
                    verdict_paths=verdict_paths,
                )
                self.assertEqual(
                    res, {"ok": False, "reason": "verdict_paths_malformed"}
                )

    def test_non_object_certificate_returns_reason(self) -> None:
        for cert in (7, None, ["claim_ok"], "claim_ok"):
            with self.subTest(cert=cert):
                res = probe_json_certificate_tamper_in_memory(
                    cert, lambda c: True
                )
                self.assertEqual(
                    res, {"ok": False, "reason": "certificate_not_an_object"}
                )

    def test_large_float_mutation_stays_finite(self) -> None:
        cert = _seal({"bound": 1e308})
        seen = []

        def verifier(candidate: dict) -> bool:
            seen.append(candidate.get("bound"))
            return _lazy_hash_only_verifier(candidate)

        res = probe_json_certificate_tamper_in_memory(cert, verifier)
        self.assertFalse(res["ok"], res)
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")
        self.assertTrue(all(math.isfinite(value) for value in seen), seen)
        self.assertIn(5e307, seen)

    def test_zero_denominator_rational_is_not_mutable(self) -> None:
        cert = _seal({"bound_q": "1/0"})
        res = probe_json_certificate_tamper_in_memory(
            cert, _lazy_hash_only_verifier
        )
        self.assertEqual(
            res, {"ok": False, "reason": "no_mutable_semantic_field_found"}
        )


class TestJsonShapeBoundary(unittest.TestCase):
    def test_split_rejects_non_string_line(self) -> None:
        for line in (None, 7, b"| a | b |", ["| a |"]):
            with self.subTest(line=line):
                with self.assertRaisesRegex(ValueError, "line must be a string"):
                    split_markdown_table_row_pipe_safe(line)

    def test_canonical_rejects_values_json_cannot_carry(self) -> None:
        cases = (
            [1, 2],
            {"x": (1, 2)},
            {"x": {1, 2}},
            {1: "a"},
            {"x": float("nan")},
            {"x": float("inf")},
            {"x": {"y": float("-inf")}},
            {"x": [1, b"bytes"]},
        )
        for obj in cases:
            with self.subTest(obj=repr(obj)):
                with self.assertRaises(ValueError):
                    canonical_json_sha256(obj)

    def test_canonical_rejects_non_string_digest_key(self) -> None:
        with self.assertRaisesRegex(ValueError, "digest_key must be a string"):
            canonical_json_sha256({"claim_ok": True}, digest_key=123)

    def test_probe_returns_reason_for_non_json_certificate(self) -> None:
        for cert in (
            {"claim_ok": True, "s": {1}},
            {"claim_ok": True, "pair": (1, 2)},
            {1: True},
            {"score": float("nan")},
        ):
            with self.subTest(cert=repr(cert)):
                res = probe_json_certificate_tamper_in_memory(cert, lambda c: True)
                self.assertFalse(res["ok"])
                self.assertEqual(res["reason"], "certificate_not_json")

    def test_probe_returns_reason_for_bad_digest_key_and_verifier(self) -> None:
        cert = _sample_cert()
        res = probe_json_certificate_tamper_in_memory(
            cert, _strict_verifier, digest_key=123
        )
        self.assertEqual(res, {"ok": False, "reason": "digest_key_not_a_string"})
        res = probe_json_certificate_tamper_in_memory(cert, "yes")
        self.assertEqual(res, {"ok": False, "reason": "verifier_not_callable"})

    def test_negative_verdict_path_step_is_malformed(self) -> None:
        cert = _seal({"claim_ok": True, "xs": [1, 2]})
        res = probe_json_certificate_tamper_in_memory(
            cert, _strict_verifier, verdict_paths=[["xs", -1]]
        )
        self.assertEqual(res, {"ok": False, "reason": "verdict_paths_malformed"})


class TestStringLeavesAndBaselineCopy(unittest.TestCase):
    def test_string_only_hash_only_is_caught(self) -> None:
        cert = _seal({"verdict": "holds", "witness": "abc"})
        res = probe_json_certificate_tamper_in_memory(cert, _lazy_hash_only_verifier)
        self.assertFalse(res["ok"], res)
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")
        self.assertIn(["verdict"], res["mutated_paths"])
        self.assertIn(["witness"], res["mutated_paths"])

    def test_named_string_verdict_must_be_enforced(self) -> None:
        cert = _seal({"verdict": "holds", "bound": 3})

        def checks_bound(candidate: dict) -> bool:
            return _lazy_hash_only_verifier(candidate) and candidate.get("bound") == 3

        res = probe_json_certificate_tamper_in_memory(
            cert, checks_bound, verdict_paths=[["verdict"]]
        )
        self.assertEqual(
            res,
            {
                "ok": False,
                "reason": "rehashed_semantic_tamper_accepted",
                "mutated_path": ["verdict"],
            },
        )

        def checks_verdict(candidate: dict) -> bool:
            return _lazy_hash_only_verifier(candidate) and candidate.get("verdict") == "holds"

        res = probe_json_certificate_tamper_in_memory(
            cert, checks_verdict, verdict_paths=[["verdict"]]
        )
        self.assertTrue(res["ok"], res)

    def test_empty_string_leaf_is_mutated(self) -> None:
        cert = _seal({"verdict": ""})
        res = probe_json_certificate_tamper_in_memory(cert, _lazy_hash_only_verifier)
        self.assertEqual(res["reason"], "rehashed_semantic_tamper_accepted")
        self.assertEqual(res["mutated_paths"], [["verdict"]])

    def test_digest_is_not_a_verdict_path(self) -> None:
        res = probe_json_certificate_tamper_in_memory(
            _sample_cert(),
            _strict_verifier,
            verdict_paths=[["certificate_sha256"]],
        )
        self.assertEqual(
            res,
            {
                "ok": False,
                "reason": "verdict_path_not_mutable",
                "mutated_path": ["certificate_sha256"],
            },
        )

    def test_baseline_call_cannot_rewrite_the_certificate(self) -> None:
        cert = _seal({"claim_ok": True})
        before = dict(cert)

        def mutating(candidate: dict) -> bool:
            if (
                "seen" not in candidate
                and candidate.get("claim_ok") is True
                and _lazy_hash_only_verifier(candidate)
            ):
                candidate["seen"] = 1
                candidate["claim_ok"] = False
                return True
            return _strict_verifier(candidate)

        res = probe_json_certificate_tamper_in_memory(cert, mutating)
        self.assertEqual(cert, before)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["rejected_path"], ["claim_ok"])

    def test_lone_surrogate_is_outside_the_json_shape(self) -> None:
        for obj in ({"note": "\ud800"}, {"\ud800": 1}, {"xs": ["\udfff"]}):
            with self.subTest(obj=repr(obj)):
                with self.assertRaises(ValueError):
                    canonical_json_sha256(obj)
        cert = {"claim_ok": True, "note": "\ud800", "certificate_sha256": "0" * 64}
        res = probe_json_certificate_tamper_in_memory(cert, lambda c: True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "certificate_not_json")

    def test_deep_nesting_returns_a_reason(self) -> None:
        cert: dict = {"claim_ok": True}
        cur = cert
        for _ in range(2000):
            cur["x"] = {}
            cur = cur["x"]
        cert["certificate_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            canonical_json_sha256(cert)
        res = probe_json_certificate_tamper_in_memory(cert, lambda c: True)
        self.assertFalse(res["ok"])
        self.assertEqual(res["reason"], "certificate_not_json")



if __name__ == "__main__":
    unittest.main()
