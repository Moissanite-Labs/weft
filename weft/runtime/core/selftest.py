#!/usr/bin/env python3
"""
Syntactic Weft // Master Self-Test & Corpus Integrity Suite
Exercises:
  1. Stratified Apple Silicon Unified Memory Plasm (POSIX shm + PyTorch MPS)
  2. Lafont Interaction Combinator VM (CON/DUP/ERA reduction + cryptographic trace)
  3. Aywa WebGPU & Moissanite-Labs 19-Repository Telemetry Bridge
  4. Full 53-file Markdown Corpus + 4 Browser Transcripts + 5 Sandbox Widgets Audit
"""

import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WEFT_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "aywa")))

import torch

from weft_plasm import R_INVARIANT, run_plasm_cycle, verify_weight_update_safety, weight_frobenius_size
from weft_ic_vm import run_ic_verification
from weft_daemon import read_darwin_hardware_metrics
from github_harvester import harvest_moissanite_telemetry

def run_weight_safety_checks():
    """Observable safety invariants for baseline-distance and metabolic budget."""
    cases = []

    # 1) Matching Frobenius sizes after a large move: compared-sizes is 0, baseline distance is 200.
    baseline = torch.tensor([100.0, 0.0])
    current = torch.tensor([-100.0, 0.0])
    candidate = current.clone()
    compared = abs(weight_frobenius_size(candidate) - weight_frobenius_size(current))
    baseline_distance = float(torch.norm(candidate - baseline).item())
    trap = verify_weight_update_safety(
        baseline, current, candidate, remaining_budget=50.0, update_cost=1.0, max_baseline_distance=500.0
    )
    compared_sizes_would_pass = compared == 0.0
    cases.append({
        "name": "baseline_distance_with_matching_sizes",
        "compared_sizes": compared,
        "baseline_distance": baseline_distance,
        "compared_sizes_trap_would_hide_move": compared_sizes_would_pass and baseline_distance == 200.0,
        "uses_baseline_distance_not_compared_sizes": trap["baseline_distance"] == 200.0 and trap["compared_sizes"] == 0.0,
        "status": "PASS"
        if (
            compared_sizes_would_pass
            and baseline_distance == 200.0
            and trap["baseline_distance"] == 200.0
            and trap["compared_sizes"] == 0.0
        )
        else "FAIL",
    })

    # 2) Reject not-a-number weight state.
    nan_candidate = torch.tensor([float("nan"), 1.0])
    nan_res = verify_weight_update_safety(
        baseline, current, nan_candidate, remaining_budget=10.0, update_cost=1.0
    )
    cases.append({
        "name": "reject_nan_candidate",
        "accepted": nan_res["accepted"],
        "status": "PASS" if not nan_res["accepted"] else "FAIL",
    })

    # 3) Remaining budget 1 must not accept an update costing 2.5.
    # A rejected call leaves the budget at 1.0 (#210).
    underflow = verify_weight_update_safety(
        baseline, current, candidate, remaining_budget=1.0, update_cost=2.5, max_baseline_distance=500.0
    )
    cases.append({
        "name": "reject_negative_remaining_budget",
        "accepted": underflow["accepted"],
        "remaining_budget": underflow.get("remaining_budget"),
        "status": "PASS"
        if (not underflow["accepted"] and underflow.get("remaining_budget") == 1.0)
        else "FAIL",
    })

    # 4) Budget must be finite and positive before any update is accepted.
    exhausted = verify_weight_update_safety(
        baseline, current, candidate, remaining_budget=0.0, update_cost=0.5, max_baseline_distance=500.0
    )
    nonfinite = verify_weight_update_safety(
        baseline, current, candidate, remaining_budget=float("inf"), update_cost=0.5, max_baseline_distance=500.0
    )
    precondition_ok = not exhausted["accepted"] and not nonfinite["accepted"]
    cases.append({
        "name": "remaining_budget_precondition",
        "exhausted_accepted": exhausted["accepted"],
        "nonfinite_accepted": nonfinite["accepted"],
        "status": "PASS" if precondition_ok else "FAIL",
    })

    # Guardrail: within R_INVARIANT, legitimate updates still dispatch.
    small_step = torch.tensor([95.0, 10.0])
    within = verify_weight_update_safety(
        baseline, baseline, small_step, remaining_budget=25.0, update_cost=2.0, max_baseline_distance=R_INVARIANT
    )
    cases.append({
        "name": "accept_invariant_safe_update",
        "accepted": within["accepted"],
        "status": "PASS" if within["accepted"] else "FAIL",
    })

    status = "PASS" if all(c["status"] == "PASS" for c in cases) else "FAIL"
    return {"status": status, "cases": cases}


def run_pages_seed_selftest():
    aywa_dir = os.path.abspath(os.path.join(HERE, "..", "aywa"))
    module_path = os.path.join(aywa_dir, "site_selftest.py")
    if not os.path.isfile(module_path):
        return {"status": "FAIL", "error": f"missing site selftest module: {module_path}"}
    spec = importlib.util.spec_from_file_location("weft_site_selftest", module_path)
    if spec is None or spec.loader is None:
        return {"status": "FAIL", "error": "could not load site_selftest module spec"}
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.run_site_selftest()



def _json_shape_error(value, path="result"):
    """Name the first value strict JSON cannot hold, or None."""
    if value is None or isinstance(value, (bool, str)):
        return None
    if isinstance(value, int):
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else f"{path} is not finite: {value!r}"
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            error = _json_shape_error(item, f"{path}[{index}]")
            if error is not None:
                return error
        return None
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                return f"{path} has a non-string key: {key!r}"
            error = _json_shape_error(item, f"{path}.{key}")
            if error is not None:
                return error
        return None
    return f"{path} is not JSON data: {type(value).__name__}"


def _run_section(name, run):
    """Run one section. A raise or a malformed result is a FAIL section,
    so the remaining sections still run and the summary still prints."""
    try:
        result = run()
    except Exception as exc:
        return {"status": "FAIL", "error": f"{name} raised {type(exc).__name__}: {exc}"}
    if not isinstance(result, dict):
        return {
            "status": "FAIL",
            "error": f"{name} returned {type(result).__name__}, expected a dict with a status",
        }
    if result.get("status") not in ("PASS", "FAIL"):
        return {
            "status": "FAIL",
            "error": f"{name} returned status {result.get('status')!r}, expected PASS or FAIL",
        }
    error = _json_shape_error(result)
    if error is not None:
        return {"status": "FAIL", "error": f"{name} {error}"}
    return result


def _telemetry_section():
    """Harvest telemetry and hardware, checking the fields the summary
    prints. Returns (section, ok). A valid section keeps the shape the
    summary has always printed."""
    try:
        # Write harvester output to a throwaway directory so a test run never
        # rewrites tracked files (moissanite_telemetry.json/.bin, telemetry.jsonl).
        with tempfile.TemporaryDirectory(prefix="weft-selftest-") as scratch:
            moiss_res = harvest_moissanite_telemetry(scratch)
        hw_res = read_darwin_hardware_metrics()
    except Exception as exc:
        return {"status": "FAIL", "error": f"telemetry raised {type(exc).__name__}: {exc}"}, False
    if not isinstance(moiss_res, dict):
        return {"status": "FAIL", "error": "telemetry harvest returned "
                f"{type(moiss_res).__name__}, expected a dict"}, False
    active_nodes = moiss_res.get("active_nodes")
    org_tension = moiss_res.get("org_tension")
    gini_index = moiss_res.get("gini_index")
    binary_frame_bytes = moiss_res.get("binary_frame_bytes")
    problems = []
    if isinstance(active_nodes, bool) or not isinstance(active_nodes, int) or active_nodes < 0:
        problems.append(f"active_nodes is {active_nodes!r}, expected a non-negative integer")
    if isinstance(org_tension, bool) or not isinstance(org_tension, (int, float)) \
            or not math.isfinite(org_tension):
        problems.append(f"org_tension is {org_tension!r}, expected a finite number")
    if isinstance(gini_index, bool) or not isinstance(gini_index, (int, float)) \
            or not math.isfinite(gini_index) or not 0.0 <= gini_index <= 1.0:
        problems.append(f"gini_index is {gini_index!r}, expected a finite number from 0 to 1")
    if isinstance(binary_frame_bytes, bool) or binary_frame_bytes != 64:
        problems.append(f"binary_frame_bytes is {binary_frame_bytes!r}, expected 64")
    if not isinstance(hw_res, dict):
        problems.append(f"darwin_hardware is {type(hw_res).__name__}, expected a dict")
    else:
        error = _json_shape_error(hw_res, "darwin_hardware")
        if error is not None:
            problems.append(error)
    if problems:
        return {"status": "FAIL", "error": "; ".join(problems)}, False
    section = {
        "active_nodes": active_nodes,
        "org_tension": org_tension,
        "gini_index": gini_index,
        "binary_frame_bytes": binary_frame_bytes,
        "darwin_hardware": hw_res,
    }
    return section, True


USAGE = "usage: selftest.py [-h|--help]  (no other arguments)"


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv in (["-h"], ["--help"]):
        print(USAGE)
        return 0
    if argv:
        print(f"selftest.py: unknown arguments: {' '.join(argv)}", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2

    safety_res = _run_section("weight_safety_checks", run_weight_safety_checks)
    plasm_res = _run_section("plasm_substrate", lambda: run_plasm_cycle(cycles=3))
    ic_res = _run_section("interaction_combinator_vm", run_ic_verification)
    telemetry_res, telemetry_ok = _telemetry_section()
    pages_res = _run_section("pages_seed", run_pages_seed_selftest)

    overall = telemetry_ok and all(
        section["status"] == "PASS"
        for section in [safety_res, plasm_res, ic_res, pages_res]
    )
    summary = {
        "overall_status": "PASS" if overall else "FAIL",
        "weight_safety_checks": safety_res,
        "plasm_substrate": plasm_res,
        "interaction_combinator_vm": ic_res,
        "moissanite_telemetry": telemetry_res,
        "corpus_audit": "moved to Moissanite-Labs/weft-corpus (scripts/check_corpus.py)",
        "pages_seed": pages_res,
    }
    print(json.dumps(summary, indent=2, allow_nan=False))
    return 0 if overall else 1

if __name__ == "__main__":
    sys.exit(main())
