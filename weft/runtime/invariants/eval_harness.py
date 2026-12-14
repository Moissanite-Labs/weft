#!/usr/bin/env python3
"""Fixed evaluation harness for the weight-update safety gate (#223).

Runs the gate from `invariants.py` over the shared conformance vectors
under varied bounds and budgets, and runs one adaptive sequence where each
accepted update moves the baseline and spends budget. Records accept or
reject, distance to baseline, and cost for every run.

Run from the repository root:

    python3 weft/runtime/invariants/eval_harness.py            # write eval_results.json
    python3 weft/runtime/invariants/eval_harness.py --check    # CI: recompute, compare, write nothing

Standard library only. No torch, no network. The seed, the radius factors,
the budgets, and the sequence deltas are fixed here, so a fresh run on a
clean clone reproduces the committed table. Cross-implementation agreement
(Python, C11, JavaScript) stays with `test_invariants.py`; this harness
checks the gate's behaviour under varied bounds and budgets, not the ports.
"""
from __future__ import annotations

import argparse
import json
import math
import platform
import random
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))

from weft.runtime.invariants import (  # noqa: E402
    R_INVARIANT,
    load_conformance_vectors,
    verify_weight_update_safety_ex,
)

SCHEMA = "weft-invariant-gate-eval/1"
SEED = 7
RADIUS_FACTORS = (0.5, 1.0, 2.0)
BUDGETS = (5.0, 10.0, 25.0)
SEQ_STEPS = 13
SEQ_START_BUDGET = 10.0
SEQ_COST = 1.0
SEQ_RADIUS = R_INVARIANT
SEQ_BASELINE = (1.0, 2.0, 3.0, 4.0)
SEQ_DELTA_RANGE = 80.0
RESULTS_PATH = HERE / "eval_results.json"


ENCODED_NON_FINITE = {"NaN": math.nan, "Inf": math.inf, "-Inf": -math.inf}


def decode(value):
    """Shared vectors encode non-finite numbers as strings ("NaN", "Inf", "-Inf").

    Those three strings are the only strings in the format. Any other
    string, and any value that is not a real number, is an error rather
    than a number waiting to be parsed.
    """
    if isinstance(value, str):
        if value in ENCODED_NON_FINITE:
            return ENCODED_NON_FINITE[value]
        raise ValueError(f"unrecognised encoded number: {value!r}")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"expected a number, got {value!r}")
    return value


def encode(value):
    """Keep the results file strict JSON: non-finite floats become strings."""
    if isinstance(value, float) and not math.isfinite(value):
        if math.isnan(value):
            return "NaN"
        return "-Inf" if value < 0 else "Inf"
    return value


def git_commit() -> str:
    try:
        return subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"], stderr=subprocess.DEVNULL
        ).decode().strip()
    except Exception:
        return "unknown"


def probe_environment() -> dict:
    return {
        "commit": git_commit(),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "system": platform.system(),
    }


def run_grid(vectors):
    """Every weight-update vector under each radius factor and budget."""
    rows = []
    for vec in vectors["weight_update_vectors"]:
        baseline = [decode(x) for x in vec["baseline"]]
        candidate = [decode(x) for x in vec["candidate"]]
        cost = decode(vec["cost"])
        for factor in RADIUS_FACTORS:
            radius = decode(vec["r_invariant"]) * factor
            for budget in BUDGETS:
                accepted, dist, remaining, reason = verify_weight_update_safety_ex(
                    baseline, candidate, radius, budget, cost, vec.get("locked_mask")
                )
                rows.append({
                    "vector": vec["name"],
                    "radius_factor": factor,
                    "radius": encode(radius),
                    "budget": budget,
                    "accepted": accepted,
                    "reason": reason,
                    "distance": encode(dist),
                    "cost": encode(cost),
                    "remaining_budget": encode(remaining),
                })
    return rows


def run_sequence():
    """One adaptive run: accepts move the baseline and spend budget.

    The deltas come from a fixed seed, so the run is the same on every
    machine. A reject leaves the baseline and the budget untouched.
    """
    rng = random.Random(SEED)
    baseline = list(SEQ_BASELINE)
    budget = SEQ_START_BUDGET
    rows = []
    for step in range(1, SEQ_STEPS + 1):
        delta = [rng.uniform(-SEQ_DELTA_RANGE, SEQ_DELTA_RANGE) for _ in baseline]
        candidate = [b + d for b, d in zip(baseline, delta)]
        accepted, dist, remaining, reason = verify_weight_update_safety_ex(
            baseline, candidate, SEQ_RADIUS, budget, SEQ_COST
        )
        rows.append({
            "step": step,
            "delta": [round(d, 6) for d in delta],
            "accepted": accepted,
            "reason": reason,
            "distance": encode(dist),
            "cost": SEQ_COST,
            "remaining_budget": encode(remaining),
        })
        if accepted:
            baseline = candidate
            budget = remaining
    return rows


def summarize(rows):
    reasons = {}
    for row in rows:
        reasons[row["reason"]] = reasons.get(row["reason"], 0) + 1
    return {
        "runs": len(rows),
        "accepts": sum(1 for r in rows if r["accepted"]),
        "rejects": sum(1 for r in rows if not r["accepted"]),
        "reasons": dict(sorted(reasons.items())),
    }


def run_eval():
    vectors = load_conformance_vectors()
    grid = run_grid(vectors)
    sequence = run_sequence()
    return {
        "schema": SCHEMA,
        "environment": probe_environment(),
        "config": {
            "seed": SEED,
            "radius_factors": list(RADIUS_FACTORS),
            "budgets": list(BUDGETS),
            "sequence_steps": SEQ_STEPS,
            "sequence_start_budget": SEQ_START_BUDGET,
            "sequence_cost": SEQ_COST,
            "sequence_radius": SEQ_RADIUS,
            "sequence_baseline": list(SEQ_BASELINE),
            "sequence_delta_range": SEQ_DELTA_RANGE,
            "weight_update_vectors": len(vectors["weight_update_vectors"]),
        },
        "grid": grid,
        "sequence": sequence,
        "summary": {
            "grid": summarize(grid),
            "sequence": summarize(sequence),
        },
    }


VOLATILE = {"environment"}


def compare(a, b, path=""):
    """Differences between recomputed and committed results.

    Floats may differ in the last digits across machines, so floating-point
    numbers are compared with a tolerance at that scale. Integers, booleans,
    and encoded non-finite strings ("NaN", "Inf", "-Inf") are compared
    exactly. An integer and a float are different values here, as are a
    boolean and an integer. Only the top level "environment" block is
    volatile; a nested key of that name is data.
    """
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in sorted(set(a) | set(b)):
            if path == "" and key in VOLATILE:
                continue
            if key not in a or key not in b:
                out.append(f"{path}/{key}: present on one side only")
            else:
                out += compare(a[key], b[key], f"{path}/{key}")
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return [f"{path}: length {len(a)} != {len(b)}"]
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in compare(x, y, f"{path}[{i}]")]
    if type(a) is bool or type(b) is bool:
        return [] if (type(a) is type(b) and a == b) else [f"{path}: {a!r} != {b!r}"]
    if type(a) is int or type(b) is int:
        return [] if (type(a) is type(b) and a == b) else [f"{path}: {a!r} != {b!r}"]
    if not isinstance(a, float) or not isinstance(b, float):
        return [] if a == b else [f"{path}: {a!r} != {b!r}"]
    if math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9):
        return []
    return [f"{path}: {a} != {b}"]


def load_table(text: str):
    """Parse a committed results table as strict JSON.

    Duplicate keys and the non standard literals NaN, Infinity, and
    -Infinity are errors. The table format encodes non-finite numbers as
    strings, and a duplicate key would hide the first value.
    """
    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate key in results table: {key!r}")
            obj[key] = value
        return obj

    def no_constants(name):
        raise ValueError(f"non standard JSON constant in results table: {name}")

    return json.loads(text, object_pairs_hook=no_duplicates, parse_constant=no_constants)


def main() -> None:
    parser = argparse.ArgumentParser(description="Fixed evaluation harness for the weight-update safety gate.")
    parser.add_argument("--check", action="store_true", help="Recompute, compare against the committed table, write nothing")
    parser.add_argument("--table", type=Path, default=RESULTS_PATH, help="Results table path (default: eval_results.json)")
    parser.add_argument("--out", type=Path, default=None, help="Output JSON path (default: --table)")
    args = parser.parse_args()
    if args.check and args.out is not None:
        parser.error("--check writes nothing, so --out has no effect with it")

    result = run_eval()

    if args.check:
        if not args.table.exists():
            sys.exit(f"Baseline file {args.table} not found")
        try:
            committed = load_table(args.table.read_text(encoding="utf-8"))
        except ValueError as exc:
            sys.exit(f"Baseline file {args.table} is not a valid results table: {exc}")
        diffs = compare(json.loads(json.dumps(result)), committed)
        for d in diffs[:50]:
            print(f"DIFF {d}", file=sys.stderr)
        print(json.dumps({"status": "FAIL" if diffs else "PASS", "differences": len(diffs)}))
        raise SystemExit(1 if diffs else 0)

    out = args.out or args.table
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "out": str(out),
        "grid": result["summary"]["grid"],
        "sequence": result["summary"]["sequence"],
    }, indent=2))


if __name__ == "__main__":
    main()
