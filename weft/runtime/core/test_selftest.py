#!/usr/bin/env python3
"""Boundary tests for selftest.py main().

The sub-checks are stubbed before the module loads, so these tests need
no torch, no shared memory, and no network. They pin what main() does
with a raising section, a malformed section, bad telemetry values, and
unknown arguments.
"""

import contextlib
import importlib.util
import io
import json
import math
import os
import sys
import types
import unittest


def _install_stubs():
    torch = types.ModuleType("torch")

    class Tensor(list):
        def clone(self):
            return Tensor(self)

        def __sub__(self, other):
            return Tensor([a - b for a, b in zip(self, other)])

        def item(self):
            return self[0]

    torch.tensor = lambda values: Tensor(values)
    torch.norm = lambda tensor: Tensor([math.sqrt(sum(x * x for x in tensor))])
    sys.modules["torch"] = torch

    plasm = types.ModuleType("weft_plasm")
    plasm.R_INVARIANT = 10.0
    plasm.run_plasm_cycle = lambda cycles=3: {"status": "PASS"}
    plasm.verify_weight_update_safety = _verify_safety
    plasm.weight_frobenius_size = lambda tensor: math.sqrt(sum(x * x for x in tensor))
    sys.modules["weft_plasm"] = plasm

    ic_vm = types.ModuleType("weft_ic_vm")
    ic_vm.run_ic_verification = lambda: {"status": "PASS"}
    sys.modules["weft_ic_vm"] = ic_vm

    daemon = types.ModuleType("weft_daemon")
    daemon.read_darwin_hardware_metrics = lambda: {"source": "unavailable", "ncpu": None}
    sys.modules["weft_daemon"] = daemon

    harvester = types.ModuleType("github_harvester")
    harvester.harvest_moissanite_telemetry = lambda out_dir: {
        "active_nodes": 19,
        "org_tension": 0.5,
        "gini_index": 0.2,
        "binary_frame_bytes": 64,
    }
    sys.modules["github_harvester"] = harvester


def _verify_safety(baseline, current, candidate, remaining_budget, update_cost,
                   max_baseline_distance=None):
    if remaining_budget == 50.0:
        return {"accepted": True, "baseline_distance": 200.0, "compared_sizes": 0.0}
    if remaining_budget == 1.0:
        return {"accepted": False, "remaining_budget": 1.0}
    if remaining_budget in (10.0, 0.0, float("inf")):
        return {"accepted": False}
    return {"accepted": True}


_install_stubs()
_HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "weft_core_selftest", os.path.join(_HERE, "selftest.py")
)
selftest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(selftest)


def _strict_loads(text):
    def reject(value):
        raise ValueError(value)

    return json.loads(text, parse_constant=reject)


class SelftestMainTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._saved = {
            name: getattr(selftest, name)
            for name in (
                "run_weight_safety_checks",
                "run_plasm_cycle",
                "run_ic_verification",
                "harvest_moissanite_telemetry",
                "read_darwin_hardware_metrics",
                "run_pages_seed_selftest",
                "verify_weight_update_safety",
            )
        }
        selftest.run_pages_seed_selftest = lambda: {"status": "PASS"}

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(selftest, name, value)

    def run_main(self, argv=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = selftest.main([] if argv is None else argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_valid_run_passes_with_the_same_summary_shape(self):
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        summary = _strict_loads(out)
        self.assertEqual(summary["overall_status"], "PASS")
        self.assertEqual(
            summary["moissanite_telemetry"],
            {
                "active_nodes": 19,
                "org_tension": 0.5,
                "gini_index": 0.2,
                "binary_frame_bytes": 64,
                "darwin_hardware": {"source": "unavailable", "ncpu": None},
            },
        )
        self.assertEqual(summary["weight_safety_checks"]["status"], "PASS")
        self.assertEqual(len(summary["weight_safety_checks"]["cases"]), 5)

    def test_unknown_arguments_run_nothing(self):
        selftest.run_plasm_cycle = lambda cycles=3: self.calls.append("plasm")
        code, out, err = self.run_main(["--bogus"])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--bogus", err)
        self.assertEqual(self.calls, [])

    def test_help_runs_nothing(self):
        selftest.run_plasm_cycle = lambda cycles=3: self.calls.append("plasm")
        code, out, _ = self.run_main(["--help"])
        self.assertEqual(code, 0)
        self.assertIn("usage:", out)
        self.assertEqual(self.calls, [])

    def test_raising_section_fails_and_the_rest_still_run(self):
        def boom(cycles=3):
            raise RuntimeError("plasm boom")

        selftest.run_plasm_cycle = boom
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        summary = _strict_loads(out)
        self.assertEqual(summary["overall_status"], "FAIL")
        self.assertEqual(summary["plasm_substrate"]["status"], "FAIL")
        self.assertIn("RuntimeError: plasm boom", summary["plasm_substrate"]["error"])
        self.assertEqual(summary["interaction_combinator_vm"]["status"], "PASS")
        self.assertEqual(summary["pages_seed"]["status"], "PASS")

    def test_malformed_sections_fail_instead_of_crashing(self):
        for label, patch in (
            ("no status", lambda: setattr(
                selftest, "run_plasm_cycle", lambda cycles=3: {"cycles": 3})),
            ("pages string", lambda: setattr(
                selftest, "run_pages_seed_selftest", lambda: "PASS")),
            ("lowercase status", lambda: setattr(
                selftest, "run_ic_verification", lambda: {"status": "pass"})),
        ):
            with self.subTest(label=label):
                self.tearDown()
                self.setUp()
                patch()
                code, out, _ = self.run_main()
                self.assertEqual(code, 1)
                self.assertEqual(_strict_loads(out)["overall_status"], "FAIL")

    def test_non_finite_metric_in_a_passing_section_fails(self):
        selftest.run_ic_verification = lambda: {"status": "PASS", "tension": float("inf")}
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        summary = _strict_loads(out)
        self.assertEqual(summary["interaction_combinator_vm"]["status"], "FAIL")
        self.assertIn("not finite", summary["interaction_combinator_vm"]["error"])

    def test_bad_telemetry_fails_the_overall_status(self):
        bad_payloads = (
            {"active_nodes": -3, "org_tension": float("nan"),
             "gini_index": 99, "binary_frame_bytes": 0},
            {"active_nodes": "19", "org_tension": "high",
             "gini_index": None, "binary_frame_bytes": "64"},
            {"active_nodes": 19},
            {"active_nodes": True, "org_tension": 0.5,
             "gini_index": 0.2, "binary_frame_bytes": 64},
        )
        for payload in bad_payloads:
            with self.subTest(payload=repr(payload)):
                selftest.harvest_moissanite_telemetry = lambda out_dir, p=payload: p
                code, out, _ = self.run_main()
                self.assertEqual(code, 1)
                summary = _strict_loads(out)
                self.assertEqual(summary["overall_status"], "FAIL")
                self.assertEqual(summary["moissanite_telemetry"]["status"], "FAIL")

    def test_hardware_raise_fails_telemetry_not_the_run(self):
        def boom():
            raise OSError("sysctl gone")

        selftest.read_darwin_hardware_metrics = boom
        code, out, _ = self.run_main()
        self.assertEqual(code, 1)
        summary = _strict_loads(out)
        self.assertEqual(summary["moissanite_telemetry"]["status"], "FAIL")
        self.assertIn("OSError: sysctl gone", summary["moissanite_telemetry"]["error"])
        self.assertEqual(summary["pages_seed"]["status"], "PASS")

    def test_first_safety_case_uses_compared_sizes(self):
        def verify(baseline, current, candidate, remaining_budget, update_cost,
                   max_baseline_distance=None):
            result = _verify_safety(
                baseline, current, candidate, remaining_budget, update_cost,
                max_baseline_distance,
            )
            if remaining_budget == 50.0:
                result = dict(result, compared_sizes=999.0)
            return result

        selftest.verify_weight_update_safety = verify
        result = selftest.run_weight_safety_checks()
        self.assertEqual(result["cases"][0]["status"], "FAIL")
        self.assertEqual(result["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
