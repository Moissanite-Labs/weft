#!/usr/bin/env python3
"""
Weft Invariants Gate (Codebase C2 — Interface I3)
=================================================
Pure, zero-side-effect safety predicates shared across:
  - C1 (`weft/runtime/plasm/`): mitotic weight update gate
  - C3 (`weft/runtime/ic/`): metabolic valve reduction gate
  - C5 (`weft/runtime/gateway/`): off-chain excision monitor

Provenance:
  - Repaired from `weft/terrafab-calc.md:50-100` (C header) and `weft/README.md:389-504`.
  - Fixes Issue #2 (saved-baseline distance `||W_cand - W_base||_F <= r_invariant`
    instead of the compared-sizes trap `| ||W_cand|| - ||W_base|| |`) and M6
    (pre-check `budget >= cost > 0` before decrementing budget; reject NaN/Inf).
"""

from __future__ import annotations

import json
import math
import numbers
from numbers import Integral
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Sequence, Tuple

R_INVARIANT: float = 120.0
TENSION_MAX: float = 85.0
HOMEOSTATIC_TENSION_MIN: float = 15.0
HOMEOSTATIC_TENSION_MAX: float = 35.0
ROYALTY_UPSTREAM_BPS: int = 1500
ROYALTY_WEAVER_BPS: int = 8500

VECTORS_PATH = Path(__file__).resolve().parent / "vectors.json"


def _checked_real(value: Any) -> Optional[float]:
    """Return value as a float, or None if it is not a real number.

    Bool is excluded: True is not a budget of 1.0. A real value too large
    for float comes back as a signed infinity, so the finite checks below
    reject it instead of raising OverflowError.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    try:
        return float(value)
    except OverflowError:
        return math.inf if value > 0 else -math.inf


def _flatten_floats(arr: Any) -> Iterable[float]:
    """Flatten nested lists, numpy arrays, or torch tensors into Python floats."""
    if hasattr(arr, "detach"):
        arr = arr.detach().cpu().reshape(-1).tolist()
    elif hasattr(arr, "reshape"):
        arr = arr.reshape(-1).tolist()
    if isinstance(arr, (list, tuple)):
        for item in arr:
            if isinstance(item, (list, tuple)):
                yield from _flatten_floats(item)
            elif isinstance(item, str):
                yield float(item)
            else:
                yield float(item)
    else:
        yield float(arr)


def _f32_bits(val: float) -> int:
    import struct
    return struct.unpack("<I", struct.pack("<f", float(val)))[0]


def _masked_frobenius_distance_f64(
    baseline_w: Sequence[float],
    candidate_w: Sequence[float],
    locked_mask: Optional[Sequence[int]],
) -> Tuple[bool, float]:
    """Neumaier scaled binary64 accumulation matching `weft_frobenius_distance_masked_f64`."""
    scale = 0.0
    ssq = 1.0
    comp = 0.0
    for i, (b, c) in enumerate(zip(baseline_w, candidate_w)):
        if not (math.isfinite(b) and math.isfinite(c)):
            return False, float("inf")
        if locked_mask is not None and locked_mask[i] != 0:
            if not (b == 0.0 and c == 0.0):
                try:
                    bits_match = _f32_bits(b) == _f32_bits(c)
                except OverflowError:
                    # A locked value beyond the float32 range cannot be
                    # compared in the gate's float32 world, so refuse it
                    # instead of throwing. The C11 path takes float
                    # arrays, so the same value refuses there too.
                    return False, float("inf")
                if not bits_match:
                    return False, float("inf")
            continue
        abs_diff = abs(float(c) - float(b))
        if abs_diff == 0.0:
            continue
        if scale < abs_diff:
            ratio = scale / abs_diff
            ratio_sq = ratio * ratio
            ssq = 1.0 + ssq * ratio_sq
            comp = comp * ratio_sq
            scale = abs_diff
        else:
            ratio = abs_diff / scale
            term = ratio * ratio
            t = ssq + term
            comp += (ssq - t) + term if abs(ssq) >= term else (term - t) + ssq
            ssq = t
    dist = 0.0 if scale == 0.0 else scale * math.sqrt(ssq + comp)
    if not math.isfinite(dist):
        return False, float("inf")
    return True, dist


def _deduct_budget_monotone(b_val: float, c_val: float) -> float:
    """Deduct positive `c_val <= b_val` with a 1-ULP monotone floor matching C11 `nextafterf`."""
    next_budget = b_val - c_val
    if next_budget >= b_val:
        next_budget = math.nextafter(b_val, -math.inf)
    return next_budget


def _torch_frobenius_norm_f64(tensor: Any) -> float:
    """Overflow/underflow-safe float64 Frobenius norm for torch tensors on CPU."""
    import torch

    flat = tensor.detach().cpu().to(torch.float64).reshape(-1)
    if flat.numel() == 0:
        return 0.0
    scale = float(torch.max(torch.abs(flat)).item())
    if not math.isfinite(scale) or scale == 0.0:
        return scale
    return scale * float(torch.linalg.norm(flat / scale).item())


def verify_weight_update_safety_ex(
    baseline_w: Any,
    candidate_w: Any,
    r_invariant: float,
    current_budget: float,
    step_cost: float,
    locked_mask: Optional[Sequence[int]] = None,
) -> Tuple[bool, float, float, str]:
    """
    Evaluate the baseline-relative Frobenius distance and metabolic budget gate.

    Returns `(accepted, baseline_distance, remaining_budget, reason)`.
    Notice that on rejection the caller's budget is not consumed
    (`remaining_budget == current_budget`), on every reject path. A negative
    cost therefore cannot mint budget, and a rejected call cannot drive the
    budget negative.
    """
    b_val = _checked_real(current_budget)
    c_val = _checked_real(step_cost)
    r_val = _checked_real(r_invariant)
    if b_val is None or c_val is None or r_val is None:
        return False, float("inf"), b_val if b_val is not None else float("nan"), "non_finite_parameters"

    if not (math.isfinite(b_val) and math.isfinite(c_val) and math.isfinite(r_val)):
        return False, float("inf"), b_val, "non_finite_parameters"
    if c_val <= 0.0:
        return False, float("inf"), b_val, "non_positive_budget_or_cost"
    if b_val <= 0.0 or r_val < 0.0:
        return False, float("inf"), b_val, "non_positive_budget_or_cost"
    if b_val < c_val:
        return False, float("inf"), b_val, "insufficient_metabolic_budget"

    # Fast path for torch tensors when available (unmasked only; shared JSON mask cases use lists)
    if locked_mask is None and hasattr(baseline_w, "detach") and hasattr(candidate_w, "detach"):
        import torch
        if baseline_w.shape != candidate_w.shape or baseline_w.numel() == 0:
            return False, float("inf"), b_val, "shape_mismatch"
        if not bool(torch.isfinite(baseline_w).all().item() and torch.isfinite(candidate_w).all().item()):
            return False, float("inf"), b_val, "non_finite_weights"
        # Subtract and accumulate in float64, as the list path does. In float32 the
        # norm can round a move that is over the radius down to an accept (#213).
        # On CPU, because MPS tensors cannot convert to float64.
        diff = candidate_w.detach().cpu().to(torch.float64) - baseline_w.detach().cpu().to(torch.float64)
        dist = _torch_frobenius_norm_f64(diff)
        if not math.isfinite(dist):
            return False, float("inf"), b_val, "non_finite_weights"
        if dist > r_val:
            return False, dist, b_val, "baseline_distance_exceeded"
        return True, dist, _deduct_budget_monotone(b_val, c_val), "ok"

    base_flat = list(_flatten_floats(baseline_w))
    cand_flat = list(_flatten_floats(candidate_w))
    if len(base_flat) != len(cand_flat) or len(base_flat) == 0:
        return False, float("inf"), b_val, "shape_mismatch"
    if locked_mask is not None and len(locked_mask) != len(base_flat):
        return False, float("inf"), b_val, "shape_mismatch"
    if locked_mask is not None and any(
        not isinstance(entry, Integral) for entry in locked_mask
    ):
        # The mask is integer typed (uint8_t in the C header). A fractional
        # entry such as 0.9 must not truncate to 0 and unlock a frozen
        # weight, and a NaN entry must reject here instead of raising in
        # the distance walk. Bool entries count as integers.
        return False, float("inf"), b_val, "invalid_locked_mask"

    dist_ok, dist = _masked_frobenius_distance_f64(base_flat, cand_flat, locked_mask)

    if not dist_ok:
        return False, float("inf"), b_val, "non_finite_weights"
    dist_out = float(dist)
    if dist > float(r_val):
        return False, dist_out, b_val, "baseline_distance_exceeded"

    return True, dist_out, _deduct_budget_monotone(b_val, c_val), "ok"


def _frobenius_norm(arr: Any) -> float:
    if hasattr(arr, "detach"):
        return _torch_frobenius_norm_f64(arr)
    vals = list(_flatten_floats(arr))
    if any(math.isnan(v) for v in vals):
        return float("nan")
    return math.hypot(*vals)


def verify_weight_update_safety(
    baseline_weights: Any,
    current_weights: Any,
    candidate_weights: Any,
    remaining_budget: float,
    update_cost: float,
    max_baseline_distance: float = R_INVARIANT,
) -> Dict[str, Any]:
    """
    Refuse a weight update unless the remaining budget is finite and positive,
    the candidate is numeric, and drift is measured from the stored baseline
    (not the size delta between current and candidate weights).
    """
    compared_sizes = abs(
        _frobenius_norm(candidate_weights) - _frobenius_norm(current_weights)
    )

    budget_val = _checked_real(remaining_budget)
    if budget_val is None or not math.isfinite(budget_val):
        return {
            "accepted": False,
            "reason": "remaining_budget_not_finite",
            "compared_sizes": compared_sizes,
            "remaining_budget": budget_val if budget_val is not None else float("nan"),
        }
    remaining_budget = budget_val
    if remaining_budget <= 0:
        return {
            "accepted": False,
            "reason": "remaining_budget_exhausted",
            "compared_sizes": compared_sizes,
            "remaining_budget": remaining_budget,
        }
    cost_val = _checked_real(update_cost)
    if cost_val is None or not math.isfinite(cost_val) or cost_val <= 0:
        return {
            "accepted": False,
            "reason": "update_cost_not_finite",
            "compared_sizes": compared_sizes,
            "remaining_budget": remaining_budget,
        }

    accepted, dist, rem, reason = verify_weight_update_safety_ex(
        baseline_weights,
        candidate_weights,
        max_baseline_distance,
        remaining_budget,
        cost_val,
    )
    if reason == "non_finite_weights":
        return {
            "accepted": False,
            "reason": "baseline_distance_not_finite",
            "compared_sizes": compared_sizes,
            "baseline_distance": float("nan"),
            "remaining_budget": remaining_budget,
        }
    if reason == "insufficient_metabolic_budget":
        return {
            "accepted": False,
            "reason": "remaining_budget_underflow",
            "compared_sizes": compared_sizes,
            "baseline_distance": dist,
            "remaining_budget": rem,
        }
    if not accepted:
        return {
            "accepted": False,
            "reason": reason,
            "compared_sizes": compared_sizes,
            "baseline_distance": dist,
            "remaining_budget": remaining_budget,
        }
    return {
        "accepted": True,
        "reason": "ok",
        "compared_sizes": compared_sizes,
        "baseline_distance": dist,
        "remaining_budget": rem,
    }


def verify_tension_bound(
    tension: float,
    max_tension: float = TENSION_MAX,
    homeostatic_min: float = HOMEOSTATIC_TENSION_MIN,
    homeostatic_max: float = HOMEOSTATIC_TENSION_MAX,
) -> Dict[str, Any]:
    """Check whether organizational/cellular tension is within the invariant bound."""
    t_checked = _checked_real(tension)
    m_checked = _checked_real(max_tension)
    lo_checked = _checked_real(homeostatic_min)
    hi_checked = _checked_real(homeostatic_max)
    t_val = t_checked if t_checked is not None else float("nan")
    m_val = m_checked if m_checked is not None else float("nan")
    if (
        t_checked is None
        or m_checked is None
        or lo_checked is None
        or hi_checked is None
        or not (
            math.isfinite(t_val)
            and math.isfinite(m_val)
            and math.isfinite(lo_checked)
            and math.isfinite(hi_checked)
        )
        or t_val < 0.0
    ):
        return {
            "accepted": False,
            "homeostatic": False,
            "excision_triggered": True,
            "tension": t_val,
            "max_tension": m_val,
            "reason": "negative_or_non_finite_tension",
        }
    accepted = t_val <= m_val
    homeostatic = lo_checked <= t_val <= hi_checked
    return {
        "accepted": accepted,
        "homeostatic": homeostatic,
        "excision_triggered": not accepted,
        "tension": t_val,
        "max_tension": m_val,
        "reason": "ok" if accepted else "tension_exceeds_max",
    }


def compute_royalty_split(
    gross_wei: int,
    upstream_bps: int = ROYALTY_UPSTREAM_BPS,
) -> Dict[str, int]:
    """Compute the 15% upstream / 85% weaver metabolic valve split in integer wei."""
    if type(gross_wei) is not int or type(upstream_bps) is not int:
        # int(...) would silently truncate a float, coerce a string, and
        # read True as 1. Wei amounts are integers; anything else is a
        # caller error, matching the gateway amount check.
        raise ValueError("gross_wei and upstream_bps must be integers")
    gross = gross_wei
    bps = upstream_bps
    if gross < 0 or not (0 <= bps <= 10000):
        raise ValueError("gross_wei must be >= 0 and upstream_bps in [0, 10000]")
    upstream = (gross * bps) // 10000
    weaver = gross - upstream
    return {
        "gross_wei": gross,
        "upstream_bps": bps,
        "upstream_wei": upstream,
        "weaver_wei": weaver,
    }


def load_conformance_vectors() -> Dict[str, Any]:
    with VECTORS_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)
