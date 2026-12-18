#!/usr/bin/env python3
"""Unit tests verifying the Apple Silicon MPS baseline and device selection (#76).

The baseline checks read only JSON, so they run without torch. Only the
live MPS check and the experiments.py CLI check need it.
"""

from __future__ import annotations

import copy
import json
import math
import re
import subprocess
import sys
import unittest
from pathlib import Path

try:
    import torch
except ImportError:  # baseline checks below do not need torch
    torch = None

ROOT = Path(__file__).resolve().parents[3]
PAPER1_DIR = ROOT / "papers" / "01-models-as-cells"
MPS_RESULTS_PATH = PAPER1_DIR / "results-mps-m1.json"
EXPERIMENTS_PY = PAPER1_DIR / "experiments.py"

TOP_KEYS = {
    "schema",
    "environment",
    "e1_compared_sizes",
    "e2_plasm_cycles",
    "e3_watermark",
    "e4_conformance",
    "e5_radius_sweep",
}


def load_baseline() -> tuple[dict, str]:
    raw = MPS_RESULTS_PATH.read_text(encoding="utf-8")

    def no_duplicates(pairs: list) -> dict:
        out = {}
        for key, value in pairs:
            if key in out:
                raise ValueError(f"duplicate key in baseline: {key}")
            out[key] = value
        return out

    def no_constants(name: str) -> None:
        raise ValueError(f"non-JSON constant in baseline: {name}")

    data = json.loads(
        raw, object_pairs_hook=no_duplicates, parse_constant=no_constants
    )
    if not isinstance(data, dict):
        raise ValueError("baseline top level is not a JSON object")
    return data, raw


class BaselineCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.assertTrue(
            MPS_RESULTS_PATH.is_file(), f"Missing MPS baseline: {MPS_RESULTS_PATH}"
        )
        cls.data, cls.raw = load_baseline()

    def assertKeys(self, obj: dict, keys: set, where: str) -> None:
        self.assertIsInstance(obj, dict, where)
        self.assertEqual(set(obj), keys, where)

    def assertInt(self, value: object, where: str) -> None:
        self.assertIs(type(value), int, f"{where} is not an integer: {value!r}")

    def assertNumber(self, value: object, where: str) -> None:
        self.assertIn(
            type(value), (int, float), f"{where} is not a number: {value!r}"
        )
        self.assertTrue(math.isfinite(value), f"{where} is not finite: {value!r}")

    def assertBool(self, value: object, expected: bool, where: str) -> None:
        self.assertIs(value, expected, f"{where} is not {expected}: {value!r}")


class TestMPSBaselineFile(BaselineCase):
    """Verify integrity, schema, and sanitization of the committed MPS baseline."""

    def test_top_level_and_environment(self) -> None:
        data = self.data
        self.assertKeys(data, TOP_KEYS, "top level")
        self.assertEqual(data["schema"], "weft-paper-1-results/1")

        env = data["environment"]
        self.assertKeys(
            env,
            {
                "chip",
                "commit",
                "device",
                "machine",
                "mps_available",
                "mps_built",
                "os_build",
                "os_version",
                "python",
                "system",
                "torch",
            },
            "environment",
        )
        self.assertEqual(env["device"], "mps")
        self.assertEqual(env["machine"], "arm64")
        self.assertEqual(env["system"], "Darwin")
        self.assertBool(env["mps_available"], True, "environment.mps_available")
        self.assertBool(env["mps_built"], True, "environment.mps_built")
        self.assertIsInstance(env["chip"], str)
        self.assertTrue(env["chip"].startswith("Apple"), env["chip"])
        self.assertRegex(env["commit"], r"^[0-9a-f]{40}$")
        for key in ("python", "torch", "os_version", "os_build"):
            self.assertIsInstance(env[key], str, key)
            self.assertTrue(env[key], key)
        self.assertRegex(env["python"], r"^\d+\.\d+\.\d+$")
        self.assertRegex(env["torch"], r"^\d+\.\d+\.\d+$")

    def test_baseline_carries_no_machine_identity(self) -> None:
        # No hardware UUIDs, serial numbers, or local user paths in the JSON.
        lowered = self.raw.lower()
        for needle in (
            "/users/",
            "/home/",
            "\\users\\",
            "\\home\\",
            "/private/var/",
            "/var/folders/",
            "ioplatformserialnumber",
            "hardware_uuid",
            "serial_number",
            "serialnumber",
        ):
            self.assertNotIn(needle, lowered)
        self.assertIsNone(
            re.search(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                self.raw,
                re.IGNORECASE,
            ),
            "UUID-shaped value in baseline",
        )

    def test_e1_summary_matches_rows(self) -> None:
        e1 = self.data["e1_compared_sizes"]
        self.assertKeys(
            e1,
            {
                "baseline_norm",
                "cases",
                "first_rejected_theta_deg",
                "gate_accepts",
                "max_closed_form_error",
                "max_size_change",
                "radius",
                "rows",
                "weak_accepts",
                "weak_accepts_beyond_radius",
            },
            "e1",
        )
        for key in ("cases", "weak_accepts", "gate_accepts", "weak_accepts_beyond_radius"):
            self.assertInt(e1[key], f"e1.{key}")
        self.assertEqual(
            (e1["cases"], e1["weak_accepts"], e1["gate_accepts"]), (37, 37, 3)
        )
        self.assertNumber(e1["baseline_norm"], "e1.baseline_norm")
        self.assertGreater(e1["baseline_norm"], 0)
        self.assertEqual(e1["radius"], e1["baseline_norm"] / 4)

        rows = e1["rows"]
        self.assertIsInstance(rows, list)
        self.assertEqual(len(rows), e1["cases"])
        for row in rows:
            self.assertKeys(
                row,
                {
                    "closed_form_distance",
                    "distance",
                    "gate_accepts",
                    "gate_reason",
                    "size_change",
                    "theta_deg",
                    "weak_check_accepts",
                },
                "e1 row",
            )
            self.assertIs(type(row["weak_check_accepts"]), bool)
            self.assertIs(type(row["gate_accepts"]), bool)
            self.assertEqual(
                row["gate_reason"],
                "ok" if row["gate_accepts"] else "baseline_distance_exceeded",
            )
            for key in ("theta_deg", "size_change", "distance", "closed_form_distance"):
                self.assertNumber(row[key], f"e1 row {key}")
        self.assertEqual(
            [row["theta_deg"] for row in rows],
            [float(5 * i) for i in range(37)],
        )
        self.assertEqual(
            sum(row["weak_check_accepts"] for row in rows), e1["weak_accepts"]
        )
        self.assertEqual(sum(row["gate_accepts"] for row in rows), e1["gate_accepts"])
        self.assertEqual(
            sum(
                row["weak_check_accepts"] and row["distance"] > e1["radius"]
                for row in rows
            ),
            e1["weak_accepts_beyond_radius"],
        )
        self.assertEqual(e1["weak_accepts_beyond_radius"], 34)
        self.assertEqual(
            min(row["theta_deg"] for row in rows if not row["gate_accepts"]),
            e1["first_rejected_theta_deg"],
        )
        self.assertEqual(e1["first_rejected_theta_deg"], 15.0)
        self.assertEqual(
            max(row["size_change"] for row in rows), e1["max_size_change"]
        )
        self.assertEqual(
            max(abs(row["distance"] - row["closed_form_distance"]) for row in rows),
            e1["max_closed_form_error"],
        )

    def test_e2_summary_matches_runs(self) -> None:
        e2 = self.data["e2_plasm_cycles"]
        self.assertKeys(
            e2,
            {
                "all_pass",
                "alpha_wins",
                "arena_bytes",
                "beta_wins",
                "commits_total",
                "core_rows_frozen",
                "drift_cap_from_tension",
                "elapsed_ms_median",
                "error_ratio_max",
                "error_ratio_mean",
                "error_ratio_min",
                "generations",
                "max_core_row_drift",
                "max_drift",
                "max_watermark_response_drift",
                "min_watermark_alignment",
                "proposals_total",
                "r_invariant",
                "runs",
                "seeds",
                "tension_max",
            },
            "e2",
        )
        self.assertBool(e2["all_pass"], True, "e2.all_pass")
        for key in (
            "generations",
            "arena_bytes",
            "core_rows_frozen",
            "commits_total",
            "proposals_total",
            "alpha_wins",
            "beta_wins",
        ):
            self.assertInt(e2[key], f"e2.{key}")
        self.assertEqual(e2["seeds"], list(range(10)))
        self.assertEqual(e2["generations"], 12)
        self.assertEqual(e2["commits_total"], 120)
        self.assertEqual(e2["proposals_total"], 120)
        self.assertEqual(e2["max_core_row_drift"], 0.0)
        self.assertEqual(e2["min_watermark_alignment"], 1.0)
        self.assertEqual(e2["max_watermark_response_drift"], 0.0)
        self.assertNumber(e2["elapsed_ms_median"], "e2.elapsed_ms_median")
        self.assertGreater(e2["elapsed_ms_median"], 0)

        runs = e2["runs"]
        self.assertIsInstance(runs, list)
        self.assertEqual([run["seed"] for run in runs], e2["seeds"])
        for run in runs:
            self.assertKeys(
                run,
                {
                    "commits",
                    "drift_by_generation",
                    "elapsed_ms",
                    "error_by_generation",
                    "final_budget",
                    "final_error",
                    "final_weights_sha256",
                    "initial_error",
                    "max_core_row_drift",
                    "max_watermark_response_drift",
                    "min_watermark_alignment",
                    "seed",
                    "status",
                    "tension_by_generation",
                    "winners",
                },
                "e2 run",
            )
            self.assertEqual(run["status"], "PASS")
            self.assertInt(run["commits"], "e2 run commits")
            self.assertEqual(len(run["winners"]), e2["generations"])
            self.assertTrue(set(run["winners"]) <= {"ALPHA", "BETA"})
            for key in (
                "error_by_generation",
                "drift_by_generation",
                "tension_by_generation",
            ):
                self.assertEqual(len(run[key]), e2["generations"], key)
                for value in run[key]:
                    self.assertNumber(value, f"e2 run {key}")
            self.assertEqual(run["final_error"], run["error_by_generation"][-1])
            self.assertRegex(run["final_weights_sha256"], r"^0x[0-9a-f]{64}$")
        self.assertEqual(sum(run["commits"] for run in runs), e2["commits_total"])
        self.assertEqual(
            sum(run["winners"].count("ALPHA") for run in runs), e2["alpha_wins"]
        )
        self.assertEqual(
            sum(run["winners"].count("BETA") for run in runs), e2["beta_wins"]
        )
        self.assertEqual((e2["alpha_wins"], e2["beta_wins"]), (120, 0))
        ratios = [run["final_error"] / run["initial_error"] for run in runs]
        self.assertEqual(sum(ratios) / len(ratios), e2["error_ratio_mean"])
        self.assertEqual(min(ratios), e2["error_ratio_min"])
        self.assertEqual(max(ratios), e2["error_ratio_max"])
        self.assertEqual(
            max(max(run["drift_by_generation"]) for run in runs), e2["max_drift"]
        )
        self.assertEqual(
            max(run["max_core_row_drift"] for run in runs),
            e2["max_core_row_drift"],
        )
        self.assertEqual(
            min(run["min_watermark_alignment"] for run in runs),
            e2["min_watermark_alignment"],
        )

    def test_e3_summary_matches_sweep(self) -> None:
        e3 = self.data["e3_watermark"]
        self.assertKeys(
            e3,
            {
                "first_unmasked_failure_scale",
                "initial_alignment",
                "masked_all_retained",
                "masked_max_response_drift",
                "rank1_overwrite",
                "sweep",
            },
            "e3",
        )
        self.assertEqual(e3["initial_alignment"], 1.0)
        self.assertBool(e3["masked_all_retained"], True, "e3.masked_all_retained")
        self.assertEqual(e3["masked_max_response_drift"], 0.0)
        self.assertInt(
            e3["first_unmasked_failure_scale"], "e3.first_unmasked_failure_scale"
        )
        self.assertEqual(e3["first_unmasked_failure_scale"], 16)

        rank1 = e3["rank1_overwrite"]
        self.assertKeys(
            rank1,
            {"cosine", "detected", "distance", "gate_accepts_at_R_invariant", "reason"},
            "e3 rank1_overwrite",
        )
        self.assertBool(rank1["detected"], True, "e3 rank1 detected")
        self.assertBool(
            rank1["gate_accepts_at_R_invariant"], True, "e3 rank1 gate accepts"
        )
        self.assertNumber(rank1["cosine"], "e3 rank1 cosine")
        self.assertGreaterEqual(rank1["cosine"], -1.0)
        self.assertLess(rank1["cosine"], 0.0)
        self.assertNumber(rank1["distance"], "e3 rank1 distance")
        self.assertGreater(rank1["distance"], 0)
        self.assertEqual(rank1["reason"], "cosine_alignment_below_threshold")

        sweep = e3["sweep"]
        self.assertIsInstance(sweep, list)
        self.assertEqual(
            [row["scale"] for row in sweep],
            [0.0, 0.5, 1, 2, 4, 6, 8, 12, 16, 24, 32],
        )
        for row in sweep:
            self.assertKeys(row, {"masked", "scale", "unmasked"}, "e3 sweep row")
            for side in ("masked", "unmasked"):
                self.assertKeys(
                    row[side],
                    {"cosine", "reason", "response_drift", "retained"},
                    f"e3 sweep {side}",
                )
                self.assertIs(type(row[side]["retained"]), bool)
                self.assertNumber(row[side]["cosine"], f"e3 sweep {side} cosine")
                self.assertNumber(
                    row[side]["response_drift"], f"e3 sweep {side} drift"
                )
        self.assertTrue(all(row["masked"]["retained"] for row in sweep))
        self.assertEqual(
            max(row["masked"]["response_drift"] for row in sweep),
            e3["masked_max_response_drift"],
        )
        self.assertEqual(
            min(row["scale"] for row in sweep if not row["unmasked"]["retained"]),
            e3["first_unmasked_failure_scale"],
        )

    def test_e4_conformance_counts(self) -> None:
        e4 = self.data["e4_conformance"]
        self.assertKeys(
            e4,
            {
                "implementations",
                "python_agrees",
                "royalty_vectors",
                "tension_vectors",
                "weight_update_vectors",
            },
            "e4",
        )
        for key in (
            "weight_update_vectors",
            "python_agrees",
            "tension_vectors",
            "royalty_vectors",
        ):
            self.assertInt(e4[key], f"e4.{key}")
        self.assertEqual(e4["weight_update_vectors"], 24)
        self.assertEqual(e4["python_agrees"], e4["weight_update_vectors"])
        self.assertEqual(e4["tension_vectors"], 8)
        self.assertEqual(e4["royalty_vectors"], 6)
        self.assertEqual(
            e4["implementations"],
            [
                "Python (invariants.py)",
                "C11 (weft_invariants.h)",
                "JavaScript (site/assets/js/invariant-gate.js)",
            ],
        )

    def test_e5_radius_sweep_rows(self) -> None:
        e5 = self.data["e5_radius_sweep"]
        self.assertKeys(e5, {"generations", "rows", "seeds"}, "e5")
        self.assertInt(e5["generations"], "e5.generations")
        self.assertInt(e5["seeds"], "e5.seeds")
        self.assertEqual((e5["generations"], e5["seeds"]), (12, 10))
        attempts = e5["generations"] * e5["seeds"]

        rows = e5["rows"]
        self.assertIsInstance(rows, list)
        self.assertEqual(
            [row["radius"] for row in rows],
            [0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 120.0],
        )
        for row in rows:
            self.assertE5Row(row, attempts, e5["seeds"])
        # The widest radius commits everything, at the E2 error ratio.
        e2 = self.data["e2_plasm_cycles"]
        self.assertEqual(rows[-1]["gate_reasons"], {"ok": attempts})
        self.assertEqual(rows[-1]["error_ratio_mean"], e2["error_ratio_mean"])

    def assertE5Row(self, row: dict, attempts: int, seeds: int) -> None:
        self.assertKeys(
            row,
            {
                "commits_mean",
                "error_ratio_mean",
                "gate_reasons",
                "library_reported_error_ratio_mean",
                "max_committed_distance",
                "radius",
            },
            "e5 row",
        )
        for key in (
            "commits_mean",
            "error_ratio_mean",
            "library_reported_error_ratio_mean",
            "max_committed_distance",
        ):
            self.assertNumber(row[key], f"e5 row {key}")
        self.assertGreaterEqual(row["commits_mean"], 0)
        self.assertLessEqual(row["commits_mean"], attempts // seeds)
        self.assertGreater(row["error_ratio_mean"], 0)
        self.assertLessEqual(row["error_ratio_mean"], 1.0)
        self.assertGreater(row["library_reported_error_ratio_mean"], 0)
        self.assertLessEqual(row["library_reported_error_ratio_mean"], 1.0)
        self.assertGreaterEqual(row["max_committed_distance"], 0)
        self.assertLessEqual(row["max_committed_distance"], row["radius"])
        reasons = row["gate_reasons"]
        self.assertIsInstance(reasons, dict)
        self.assertTrue(
            set(reasons) <= {"ok", "baseline_distance_exceeded"}, reasons
        )
        for count in reasons.values():
            self.assertInt(count, "e5 gate reason count")
            self.assertGreater(count, 0)
        self.assertEqual(sum(reasons.values()), attempts)
        self.assertEqual(
            row["commits_mean"], reasons.get("ok", 0) / seeds
        )
        accepted = reasons.get("ok", 0)
        if accepted == 0:
            # Nothing committed, so the held state never moved. The
            # error ratio stays at its starting value and no
            # committed distance exists. The candidate-only ratio
            # in library_reported_error_ratio_mean is a different
            # number and must not stand in for either value.
            self.assertEqual(
                row["error_ratio_mean"],
                1.0,
                f"e5 radius {row['radius']}: zero commits, error ratio",
            )
            self.assertEqual(
                row["max_committed_distance"],
                0.0,
                f"e5 radius {row['radius']}: zero commits, distance",
            )
        if accepted == attempts:
            # Every proposal committed, so the held state and the
            # library state are the same trajectory.
            self.assertEqual(
                row["error_ratio_mean"],
                row["library_reported_error_ratio_mean"],
                f"e5 radius {row['radius']}: all commits, error ratio",
            )

    def test_e5_zero_commit_row_negative_controls(self) -> None:
        e5 = self.data["e5_radius_sweep"]
        attempts = e5["generations"] * e5["seeds"]
        zero = e5["rows"][0]
        self.assertEqual(zero["gate_reasons"].get("ok", 0), 0)
        self.assertE5Row(copy.deepcopy(zero), attempts, e5["seeds"])

        candidate_ratio = copy.deepcopy(zero)
        candidate_ratio["error_ratio_mean"] = candidate_ratio[
            "library_reported_error_ratio_mean"
        ]
        with self.assertRaises(AssertionError):
            self.assertE5Row(candidate_ratio, attempts, e5["seeds"])

        moved_distance = copy.deepcopy(zero)
        moved_distance["max_committed_distance"] = moved_distance["radius"]
        with self.assertRaises(AssertionError):
            self.assertE5Row(moved_distance, attempts, e5["seeds"])

        full = next(
            row for row in e5["rows"] if row["gate_reasons"] == {"ok": attempts}
        )
        drifted = copy.deepcopy(full)
        drifted["error_ratio_mean"] = 0.5
        with self.assertRaises(AssertionError):
            self.assertE5Row(drifted, attempts, e5["seeds"])


@unittest.skipIf(torch is None, "torch not installed")
class TestExperimentsCLIDevice(unittest.TestCase):
    """Verify CLI argument parsing and execution modes for experiments.py."""

    def test_cli_help_displays_device_and_check_mps(self) -> None:
        cmd = [sys.executable, str(EXPERIMENTS_PY), "--help"]
        out = subprocess.check_output(cmd, text=True, timeout=60)
        self.assertIn("--device {cpu,mps}", out)
        self.assertRegex(out, r"(?<![\w-])--check-mps(?![\w-])")
        self.assertRegex(out, r"(?<![\w-])--out(?![\w-])")

    @unittest.skipUnless(
        torch is not None
        and hasattr(torch.backends, "mps")
        and torch.backends.mps.is_available(),
        "Apple MPS backend required for live execution check",
    )
    def test_live_check_mps(self) -> None:
        cmd = [sys.executable, str(EXPERIMENTS_PY), "--check-mps"]
        res = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(
            res.returncode, 0, f"experiments.py --check-mps failed: {res.stderr}"
        )
        self.assertEqual(
            json.loads(res.stdout.strip()),
            {"status": "PASS", "differences": 0},
        )


if __name__ == "__main__":
    unittest.main()
