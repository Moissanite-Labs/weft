#!/usr/bin/env python3
"""
64-Byte IEEE-754 Uniform Frame Packer (Codebase C6 — Interface I1)
==================================================================
Packs the 16 float32 uniform fields (`<16f`, 64 bytes) consumed by the Aywa
WebGPU compute/render pipeline (`dashboard_layout.wgsl`) and Canvas2D fallback:
  - `[0]`: `active_nodes` (count of active repository/cell nodes, >= 0)
  - `[1]`: `org_tension` (normalized tension scalar in [0, 1]; the served shader clamps to [0, 1])
  - `[2]`: `system_time` (relative clock in seconds from a consumer-chosen epoch,
           in `[0.0, MAX_RELATIVE_CLOCK_SECONDS]`; never Unix wall-clock time,
           where binary32 ULP spacing reaches 128 s at 1.76e9 — Issue #78)
  - `[3]`: `gini_index` (Gini coefficient in [0.0, 1.0])
  - `[4]`: `user_rounding` (Eido barycentric rounding weight in [0.0, 1.0])
  - `[5]`: `user_density` (Eido barycentric density weight in [0.0, 1.0])
  - `[6]`: `user_hue` (Eido barycentric hue weight in [0.0, 1.0])
  - `[7]`: `user_contrast` (Eido barycentric contrast weight in [0.0, 1.0])
  - `[8..11]`: `node_vel_0` (first 4 repository velocity signals)
  - `[12..15]`: `node_vel_1` (next 4 repository velocity signals)
"""

from __future__ import annotations

import math
import numbers
import struct
from collections.abc import Mapping
from typing import Any, Dict, List, Sequence, Tuple

FRAME64_STRUCT = struct.Struct("<16f")

# At 2**23 seconds (~97.09 days), IEEE-754 binary32 spacing is 1.0 s
# (and 128.0 s at 2026 Unix timestamps ~1.76e9). Bounding slot 2
# (`system_time`) to [0.0, 2**23] keeps spacing at or under 1.0 s at the
# inclusive endpoint, and at or under 0.0078125 s (~7.8 ms) across a
# 24-hour session (#78).
MAX_RELATIVE_CLOCK_SECONDS: float = float(1 << 23)  # 8,388,608.0 s

FRAME64_SLOT_SPECS: Tuple[Dict[str, Any], ...] = (
    {"slot": 0, "offset": 0, "name": "active_nodes", "unit": "count", "domain": "[0, 65536]", "max_ulp": 0.0078125},
    {"slot": 1, "offset": 4, "name": "org_tension", "unit": "ratio", "domain": "[0.0, 1.0]", "max_ulp": 1.193e-07},
    {"slot": 2, "offset": 8, "name": "system_time", "unit": "relative_s", "domain": "[0.0, 8388608.0]", "max_ulp": 1.0},
    {"slot": 3, "offset": 12, "name": "gini_index", "unit": "ratio", "domain": "[0.0, 1.0]", "max_ulp": 1.193e-07},
    {"slot": 4, "offset": 16, "name": "user_rounding", "unit": "ratio", "domain": "[0.0, 1.0]", "max_ulp": 1.193e-07},
    {"slot": 5, "offset": 20, "name": "user_density", "unit": "ratio", "domain": "[0.0, 1.0]", "max_ulp": 1.193e-07},
    {"slot": 6, "offset": 24, "name": "user_hue", "unit": "ratio", "domain": "[0.0, 1.0]", "max_ulp": 1.193e-07},
    {"slot": 7, "offset": 28, "name": "user_contrast", "unit": "ratio", "domain": "[0.0, 1.0]", "max_ulp": 1.193e-07},
    {"slot": 8, "offset": 32, "name": "node_vel_0.x", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 9, "offset": 36, "name": "node_vel_0.y", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 10, "offset": 40, "name": "node_vel_0.z", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 11, "offset": 44, "name": "node_vel_0.w", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 12, "offset": 48, "name": "node_vel_1.x", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 13, "offset": 52, "name": "node_vel_1.y", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 14, "offset": 56, "name": "node_vel_1.z", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
    {"slot": 15, "offset": 60, "name": "node_vel_1.w", "unit": "commits_per_50", "domain": "[0.0, 1024.0]", "max_ulp": 0.0001221},
)


def _as_float32(value: float) -> float:
    """Return `value` as IEEE-754 binary32, or raise ValueError if it is not finite in binary32."""
    try:
        packed = struct.unpack("<f", struct.pack("<f", float(value)))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError(f"{value!r} is not finite in IEEE-754 binary32") from exc
    if not math.isfinite(packed):
        raise ValueError(f"{value!r} is not finite in IEEE-754 binary32")
    return packed


def _checked_real(name: str, value: float) -> float:
    """Return `value` as a float, or raise ValueError naming `name`.

    The value must be a real number. Bool is rejected: it is not a
    measurement. Strings and other convertible types are rejected too,
    so the value a caller passes is the value that is checked (#340).
    Finiteness is the caller's check, since float32_ulp_spacing accepts
    NaN and infinity inputs.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{name} must be a real number, got {value!r}")
    try:
        return float(value)
    except OverflowError:
        raise ValueError(f"{name} must be finite, got {value!r}") from None


def _checked_finite(name: str, value: float) -> float:
    """Return `value` as a finite float, or raise ValueError naming `name`."""
    checked = _checked_real(name, value)
    if not math.isfinite(checked):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return checked


def float32_ulp_spacing(value: float) -> float:
    """Return the IEEE-754 binary32 spacing (`ulp`) at `value`.

    NaN and infinity inputs return infinity: their spacing is not a
    finite width. A finite value too large for binary32 raises
    ValueError. The largest finite binary32 has a finite spacing, taken
    from the step below it, since the step above it is infinity (#340).
    """
    checked = _checked_real("float32_ulp_spacing value", value)
    if not math.isfinite(checked):
        return float("inf")
    packed = _as_float32(checked)
    bits = struct.unpack("<I", struct.pack("<f", abs(packed)))[0]
    next_val = struct.unpack("<f", struct.pack("<I", bits + 1))[0]
    if math.isfinite(next_val):
        return float(next_val - abs(packed))
    prev_val = struct.unpack("<f", struct.pack("<I", bits - 1))[0]
    return float(abs(packed) - prev_val)


def compute_gini(values: Sequence[float]) -> float:
    """Return the Gini index of `values`, with negative values clamped to 0.

    Each value must be a finite real number. Bool is rejected: it is not a
    measurement. The index is a ratio, so the values are scaled by their
    maximum before summing. Large finite values then cannot overflow the
    sum into NaN (#271).
    """
    checked = []
    for x in values:
        value = _checked_finite("compute_gini values", x)
        checked.append(max(0.0, value))
    arr = sorted(checked)
    n = len(arr)
    if n == 0 or arr[-1] == 0.0:
        return 0.0
    scaled = [val / arr[-1] for val in arr]
    total = sum(scaled)
    cum = sum((i + 1) * val for i, val in enumerate(scaled))
    return float((2.0 * cum) / (n * total) - (n + 1.0) / n)


BARYCENTRIC_DEFAULTS: Dict[str, float] = {
    "rounding": 0.18,
    "density": 0.55,
    "hue": 0.22,
    "contrast": 0.12,
}


def pack_uniform_frame_64b(
    *,
    active_nodes: float,
    org_tension: float,
    system_time: float,
    gini_index: float,
    barycentric: Dict[str, float],
    velocities: Sequence[float],
) -> List[float]:
    """Return the sixteen frame values for the given measurements.

    Every value must be a finite real number, checked before any
    conversion (#340). Only slot 2 has an enforced range; the other
    slot domains in I1 stay descriptive. Missing barycentric keys take
    their defaults, unknown keys raise, and fewer than eight velocities
    pad with 0.0. A ninth velocity raises instead of dropping silently.
    """
    t_rel = _checked_finite("system_time", system_time)
    if t_rel < 0.0 or t_rel > MAX_RELATIVE_CLOCK_SECONDS:
        raise ValueError(
            f"system_time ({system_time!r}) must be finite relative elapsed seconds in "
            f"[0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}], not a Unix wall-clock timestamp (#78)"
        )
    if not isinstance(barycentric, Mapping):
        raise ValueError(f"barycentric must be a mapping, got {barycentric!r}")
    unknown = sorted(set(barycentric) - set(BARYCENTRIC_DEFAULTS), key=repr)
    if unknown:
        raise ValueError(
            f"barycentric has unknown keys {unknown!r}; "
            f"known keys are {sorted(BARYCENTRIC_DEFAULTS)!r}"
        )
    if isinstance(velocities, (str, bytes, bytearray, Mapping)):
        raise ValueError(f"velocities must be a sequence of numbers, got {velocities!r}")
    try:
        vels = list(velocities)
    except TypeError:
        raise ValueError(
            f"velocities must be a sequence of numbers, got {velocities!r}"
        ) from None
    if len(vels) > 8:
        raise ValueError(f"velocities holds at most 8 values, got {len(vels)}")
    checked_vels = [
        _checked_finite(f"velocities[{i}]", v) for i, v in enumerate(vels)
    ]
    while len(checked_vels) < 8:
        checked_vels.append(0.0)
    return [
        _checked_finite("active_nodes", active_nodes),
        _checked_finite("org_tension", org_tension),
        t_rel,
        _checked_finite("gini_index", gini_index),
        *[
            _checked_finite(
                f"barycentric[{key!r}]", barycentric.get(key, default)
            )
            for key, default in BARYCENTRIC_DEFAULTS.items()
        ],
        *[round(v, 4) for v in checked_vels],
    ]


def encode_frame_64b_bytes(floats_16: Sequence[float]) -> bytes:
    """Encode sixteen finite real numbers as the 64-byte frame.

    Strings, bytes, and bools are not numbers here (#340). Only slot 2
    has an enforced range; every slot must be finite in binary32.
    """
    if isinstance(floats_16, (str, bytes, bytearray, Mapping)):
        raise ValueError(
            f"Expected 16 floats, got {type(floats_16).__name__} {floats_16!r}"
        )
    try:
        values = list(floats_16)
    except TypeError:
        raise ValueError(f"Expected 16 floats, got {floats_16!r}") from None
    if len(values) != 16:
        raise ValueError(f"Expected 16 floats, got {len(values)}")
    checked = [
        _checked_finite(f"slot {i} ({FRAME64_SLOT_SPECS[i]['name']})", x)
        for i, x in enumerate(values)
    ]
    try:
        vals = [_as_float32(x) for x in checked]
    except ValueError as exc:
        raise ValueError("All 16 frame64 floats must be finite in IEEE-754 binary32") from exc
    # Check the input value, not the binary32 rounding of it: 8388608.4
    # rounds to the inclusive endpoint in binary32, and pack_uniform_frame_64b
    # rejects it, so encode must reject it too (#237).
    raw_system_time = checked[2]
    if raw_system_time < 0.0 or raw_system_time > MAX_RELATIVE_CLOCK_SECONDS:
        raise ValueError(
            f"Slot 2 system_time ({raw_system_time!r}) exceeds relative-clock domain "
            f"[0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}] (#78)"
        )
    return FRAME64_STRUCT.pack(*vals)


def decode_frame_64b_bytes(blob: bytes) -> List[float]:
    """Decode a 64-byte frame, rejecting values encode would reject.

    A non-finite slot or a slot 2 outside the relative clock range
    raises ValueError naming the slot (#340), so a decoded frame
    always re-encodes.
    """
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise ValueError(f"Expected 64 bytes, got {type(blob).__name__} {blob!r}")
    if len(blob) != FRAME64_STRUCT.size:
        raise ValueError(f"Expected 64 bytes, got {len(blob)}")
    values = list(FRAME64_STRUCT.unpack(bytes(blob)))
    for i, value in enumerate(values):
        if not math.isfinite(value):
            raise ValueError(
                f"Slot {i} ({FRAME64_SLOT_SPECS[i]['name']}) is not finite: {value!r}"
            )
    if values[2] < 0.0 or values[2] > MAX_RELATIVE_CLOCK_SECONDS:
        raise ValueError(
            f"Slot 2 system_time ({values[2]!r}) exceeds relative-clock domain "
            f"[0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}] (#78)"
        )
    return values
