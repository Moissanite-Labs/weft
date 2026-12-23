#!/usr/bin/env python3
"""
SYM-2P positional packet codec for Aywa telemetry → shader uniform mapping.
Extracted from weft/design/craft.md and weft/design/build.md.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

_METRIC_NAME_RE = re.compile(r"[A-Za-z0-9_]+")


def encode_sym2p_line(
    *,
    role: int = 1,
    action_state: int = 3,
    sequence: int = 1,
    metrics: dict[str, float | int],
) -> str:
    """Encode one SYM-2P line.

    Field widths follow weft/design/craft.md:136-145: the role and action/state
    fields are single bytes written as two hex digits (``0x01`` -> ``01``), and
    the sequence ID is a four-digit decimal packet number (``0042`` is packet 42).
    """
    if type(role) is not int or not 0 <= role <= 0xFF:
        raise ValueError(f"role must be a byte (0-255), got {role!r}")
    if type(action_state) is not int or not 0 <= action_state <= 0xFF:
        raise ValueError(f"action_state must be a byte (0-255), got {action_state!r}")
    if type(sequence) is not int or not 0 <= sequence <= 9999:
        raise ValueError(f"sequence must fit four decimal digits (0-9999), got {sequence!r}")
    if not isinstance(metrics, dict):
        raise ValueError(f"metrics must be a dict, got {type(metrics).__name__}")
    for key, value in metrics.items():
        if not isinstance(key, str) or _METRIC_NAME_RE.fullmatch(key) is None:
            raise ValueError(f"metric name must match [A-Za-z0-9_]+, got {key!r}")
        if type(value) not in (int, float):
            raise ValueError(f"metric {key} must be an int or float, got {value!r}")
        try:
            finite = math.isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError(f"metric {key} must be finite, got {value!r}")
    parts = " ".join(f"({key} {value})" for key, value in metrics.items())
    payload = f"[s-exp {parts}]"
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f":{role:02x}:{action_state:02x}:{sequence:04d}{payload}{digest}"


# Signed decimal with optional fraction and exponent (Python float repr can emit 1e-05).
# ASCII digits only: Python \d also matches Unicode decimal digits, which
# float() reads, and the browser parser rejects them. The encoder emits ASCII.
_METRIC_VALUE = r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?"
_METRIC_RE = re.compile(rf"\(([A-Za-z0-9_]+) ({_METRIC_VALUE})\)")
# The whole line, in the only form the encoder produces: two hex digits, colon,
# two hex digits, colon, four decimal digits, the payload, then either nothing
# or the 64-character hash. The hash covers the payload only, so the header and
# anything after the hash need this check to mean anything.
_LINE_RE = re.compile(
    rf":([0-9a-fA-F]{{2}}):([0-9a-fA-F]{{2}}):([0-9]{{4}})"
    rf"(\[s-exp(?: |(?: \([A-Za-z0-9_]+ {_METRIC_VALUE}\))+|)\])"
    rf"([0-9a-fA-F]{{64}})?"
)


def parse_sym2p_line(line: str) -> dict[str, Any]:
    if not isinstance(line, str):
        raise ValueError(f"SYM-2P line must be a str, got {type(line).__name__}")
    # ASCII whitespace only, matching the browser parser: str.strip() also
    # removes U+0085 and U+001C, which JavaScript trim() keeps.
    match = _LINE_RE.fullmatch(line.strip(" \t\n\v\f\r"))
    if match is None:
        raise ValueError("SYM-2P line is malformed")
    role = int(match.group(1), 16)
    action_state = int(match.group(2), 16)
    sequence = int(match.group(3), 10)
    payload_for_hash = match.group(4)
    claimed_hash = match.group(5) or ""
    computed = hashlib.sha256(payload_for_hash.encode("utf-8")).hexdigest()
    metrics: dict[str, float] = {}
    for metric in _METRIC_RE.finditer(payload_for_hash):
        name = metric.group(1)
        if name in metrics:
            raise ValueError(f"SYM-2P metric {name} appears more than once")
        value = float(metric.group(2))
        if not math.isfinite(value):
            raise ValueError(f"SYM-2P metric {name} must be finite")
        metrics[name] = value
    return {
        "role": role,
        "action_state": action_state,
        "sequence": sequence,
        "metrics": metrics,
        "hash_present": bool(claimed_hash),
        # A line without a hash is unverified, not valid.
        "hash_valid": bool(claimed_hash) and claimed_hash == computed,
    }


def telemetry_payload_from_harvest(data: dict[str, Any]) -> str:
    # Check before converting. int() and float() would truncate a
    # fractional node count, convert strings and bools, and raise bare
    # TypeError or OverflowError, so the encoder check on the converted
    # values never sees the original input. Missing keys used to
    # default to zero, which encodes an empty or misspelled harvest
    # as a clean packet. Extra keys stay allowed: a harvest dict
    # carries source, frame, and packet fields beside these three.
    # No value range is enforced. The I1 domains stay descriptive.
    if not isinstance(data, dict):
        raise ValueError(f"harvest data must be a dict, got {type(data).__name__}")
    for key in ("active_nodes", "org_tension", "gini_index"):
        if key not in data:
            raise ValueError(f"harvest data is missing {key}")
    nodes = data["active_nodes"]
    # The frame slot holds the count as a float, so an integral float
    # such as 19.0 is the same count. A fraction is not.
    if type(nodes) is float and nodes.is_integer():
        nodes = int(nodes)
    if type(nodes) is not int:
        raise ValueError(f"active_nodes must be a whole number, got {data['active_nodes']!r}")
    metrics: dict[str, float | int] = {"active_nodes": nodes}
    for key, name in (("org_tension", "tension"), ("gini_index", "gini")):
        value = data[key]
        if type(value) not in (int, float):
            raise ValueError(f"{key} must be an int or float, got {value!r}")
        try:
            finite = math.isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError(f"{key} must be finite, got {value!r}")
        metrics[name] = float(value)
    return encode_sym2p_line(sequence=1, metrics=metrics)


if __name__ == "__main__":
    sample = encode_sym2p_line(metrics={"active_nodes": 19, "tension": 0.24, "gini": 0.28})
    parsed = parse_sym2p_line(sample)
    print(sample)
    print(parsed)

encode_sym2p = encode_sym2p_line
parse_sym2p = parse_sym2p_line
