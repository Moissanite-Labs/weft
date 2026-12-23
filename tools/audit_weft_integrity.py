#!/usr/bin/env python3
"""
Pipe-safe Markdown table splitter and two-tier tamper audit for certificate checkers.
(`tools/audit_weft_integrity.py`)
=======================================================================================
Two small utilities for the claims-ledger tooling carried by this repository:

  1. `split_markdown_table_row_pipe_safe(line)`. Splits a Markdown pipe-table row on
     unescaped `|` characters outside inline backtick code spans, so mathematical norm
     bars such as `` `|e_p| <= delta` `` and `\\|x\\|` escapes never split a cell.
     The naive `line.split("|")` truncates those cells and corrupts ledger rows.
  2. `probe_json_certificate_tamper_in_memory(cert_obj, verifier_fn)`. Two probes that
     show whether `verifier_fn` checks the mathematical witness rather than the outer
     SHA-256 alone. Probe 1 flips a nibble of the outer digest without changing the
     body. Probe 2 mutates one inner leaf at a time, nested fields included, AND
     recomputes a valid outer digest. A lazy hash-only verifier accepts every such
     mutation. A witness-checking verifier rejects the one its witness depends on.

The pattern was ported from the offline integrity layer of Foundation-0/project-asma
PR #80 (claims-ledger export, SHA-256 manifest check, checker audit) and adapted for
this repository. Derived from a peer bundle dropped 2026-11-13 (Gemini task agent,
Apache-2.0). Reviewed, trimmed and rewritten here. See issue #175 for the verification
and the reasons the rest of that bundle was not landed.

License: Apache-2.0. Mandate: No token. No sale. Nothing on-chain.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Callable, Dict, List, Optional


def _backtick_run(line: str, i: int) -> int:
    j = i
    while j < len(line) and line[j] == "`":
        j += 1
    return j - i


def _find_closing_run(line: str, start: int, width: int) -> int:
    """Index of the next backtick run of exactly `width` at or after `start`, or -1."""
    i = start
    while i < len(line):
        if line[i] == "`":
            run = _backtick_run(line, i)
            if run == width:
                return i
            i += run
            continue
        i += 1
    return -1


def split_markdown_table_row_pipe_safe(line: str) -> List[str]:
    """
    Splits a Markdown pipe-table row on unescaped `|` characters OUTSIDE backticked
    code spans (fixing the naive `line.split("|")` truncation on `` `|x|` `` norms).

    A run of N backticks opens a code span that only a later run of exactly N
    backticks closes, as in CommonMark, so `` ``|x|`` `` and `` `` `|` `` `` stay
    whole. Text inside a code span is copied verbatim, backslashes included.
    Outside a span, `\\|`, `` \\` `` and `\\\\` unescape to the next character. An
    opening run with no matching close is kept as a span to the end of the row,
    so a stray backtick never causes a split inside what may be code.
    """
    if not isinstance(line, str):
        raise ValueError(f"line must be a string, got {line!r}")
    if line.strip() == "":
        return []
    cells: List[str] = []
    buf: List[str] = []
    started_with_border = False
    saw_pipe = False
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n and line[i + 1] in ("|", "`", "\\"):
            buf.append(line[i + 1])
            i += 2
            continue
        if ch == "`":
            width = _backtick_run(line, i)
            close = _find_closing_run(line, i + width, width)
            if close < 0:
                buf.append(line[i:])
                i = n
                continue
            buf.append(line[i : close + width])
            i = close + width
            continue
        if ch == "|":
            if not saw_pipe and "".join(buf).strip() == "":
                started_with_border = True
            saw_pipe = True
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    # Always append the final segment, even when it is empty. An empty last
    # cell (`| a |  |`) is a real cell. Only the outer `| ... |` borders go:
    # one segment at the start when the row opens with a pipe, and one at
    # the end when nothing but spaces follows the last pipe.
    ended_with_border = saw_pipe and "".join(buf).strip() == ""
    cells.append("".join(buf).strip())
    if started_with_border:
        cells = cells[1:]
    if ended_with_border and cells:
        cells = cells[:-1]
    return cells


MAX_JSON_DEPTH = 512


def _has_lone_surrogate(text: str) -> bool:
    return any(0xD800 <= ord(ch) <= 0xDFFF for ch in text)


def _json_shape_error(value: Any, path: str = "certificate", depth: int = 0) -> Optional[str]:
    """First place `value` falls outside the JSON shape, or None.

    The shape is None, bool, int, finite float, string, list, and dict
    with string keys, nested at most MAX_JSON_DEPTH levels. A tuple, a
    set, an int key, or a non-finite float would be converted or dropped
    by a JSON round trip, so two different objects could share one
    digest, or the hashed bytes would hold a literal that is not JSON.
    A lone surrogate, which `json.loads` makes from a `"\\ud800"`
    escape, cannot be encoded as UTF-8, so it is outside the shape too.
    Nesting past the limit is outside the shape, so a deep object gets
    an error here instead of a RecursionError from the walk or the
    encoder.
    """
    if depth > MAX_JSON_DEPTH:
        return f"{path} is nested deeper than {MAX_JSON_DEPTH} levels"
    if value is None or isinstance(value, (bool, int)):
        return None
    if isinstance(value, str):
        if _has_lone_surrogate(value):
            return f"{path} holds a lone surrogate, which UTF-8 cannot carry"
        return None
    if isinstance(value, float):
        return None if math.isfinite(value) else f"{path} is not a finite number"
    if isinstance(value, list):
        for idx, item in enumerate(value):
            error = _json_shape_error(item, f"{path}[{idx}]", depth + 1)
            if error is not None:
                return error
        return None
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                return f"{path} has a non-string key {key!r}"
            if _has_lone_surrogate(key):
                return f"{path} has a key holding a lone surrogate, which UTF-8 cannot carry"
            error = _json_shape_error(item, f"{path}[{key!r}]", depth + 1)
            if error is not None:
                return error
        return None
    return f"{path} holds a {type(value).__name__}, which JSON cannot carry"


def canonical_json_sha256(obj: Dict[str, Any], digest_key: str = "certificate_sha256") -> str:
    if not isinstance(obj, dict):
        raise ValueError(f"obj must be a dict, got {obj!r}")
    if not isinstance(digest_key, str):
        raise ValueError(f"digest_key must be a string, got {digest_key!r}")
    error = _json_shape_error(obj, "obj")
    if error is not None:
        raise ValueError(error)
    body = {k: v for k, v in obj.items() if k != digest_key}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


Path = List[Any]

# Field names that read as a conclusion rather than an input. Only used to order
# the probe-2 mutations so verdicts are tried first; every leaf is still tried.
_VERDICT_TOKENS = ("ok", "valid", "verified", "verdict", "holds", "claim", "feasible", "pass", "accept", "certif")
_BOUND_TOKENS = ("eps_star", "bound", "flow", "score", "deficit", "commits", "max", "min")
_RATIONAL_RE = re.compile(r"-?\d+/\d+")
MAX_PROBE2_MUTATIONS = 512


def _is_rational(value: Any) -> bool:
    """True for a `num/den` string with a non-zero denominator.

    `1/0` is not a rational. Mutating it to `2/0` would let a verifier that
    only rejects a zero denominator pass as if it checked the witness.
    """
    if not isinstance(value, str) or not _RATIONAL_RE.fullmatch(value):
        return False
    return int(value.split("/")[1]) != 0


def _is_zero_denominator_rational(value: Any) -> bool:
    """True for a `num/0` string. Mutating it as a plain string would
    make it malformed, and a verifier that only rejects a zero
    denominator would pass as if it checked the witness."""
    return (
        isinstance(value, str)
        and _RATIONAL_RE.fullmatch(value) is not None
        and int(value.split("/")[1]) == 0
    )


def _mutable_leaves(node: Any, path: Path, out: List[Path]) -> None:
    if isinstance(node, dict):
        for k in sorted(node.keys(), key=str):
            _mutable_leaves(node[k], path + [k], out)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _mutable_leaves(item, path + [idx], out)
    elif isinstance(node, bool) or isinstance(node, int) or isinstance(node, float):
        out.append(path)
    elif isinstance(node, str) and not _is_zero_denominator_rational(node):
        out.append(path)


def _leaf_rank(path: Path) -> tuple:
    names = [str(p).lower() for p in path if isinstance(p, str)]
    last = names[-1] if names else ""
    if any(tok in last for tok in _VERDICT_TOKENS):
        tier = 0
    elif any(tok in last for tok in _BOUND_TOKENS):
        tier = 1
    else:
        tier = 2
    return (tier, len(path), [str(p) for p in path])


def _get_path(obj: Any, path: Path) -> Any:
    for p in path:
        obj = obj[p]
    return obj


def _mutate_leaf(obj: Any, path: Path) -> bool:
    parent = _get_path(obj, path[:-1])
    key = path[-1]
    v = parent[key]
    if isinstance(v, bool):
        parent[key] = not v
    elif isinstance(v, int):
        parent[key] = v + 1
    elif isinstance(v, float):
        if not math.isfinite(v):
            return False
        mutated = v + 1.0 if abs(v) < 1e15 else v * 2.0
        # Doubling a float near the maximum overflows to inf, which no JSON
        # certificate can carry. Halve instead. The value still changes.
        parent[key] = mutated if math.isfinite(mutated) else v / 2.0
    elif _is_rational(v):
        num_s, den_s = v.split("/")
        parent[key] = f"{int(num_s) + 1}/{den_s}"
    elif isinstance(v, str) and not _is_zero_denominator_rational(v):
        if v == "":
            parent[key] = "x"
        else:
            parent[key] = v[:-1] + ("y" if v[-1] == "x" else "x")
    else:
        return False
    return True


def _accepts(verifier_fn: Callable[[Dict[str, Any]], bool], cert: Dict[str, Any]) -> bool:
    """True only if the verifier returns True. A raise counts as a rejection."""
    try:
        return verifier_fn(cert) is True
    except Exception:
        return False


def probe_json_certificate_tamper_in_memory(
    cert_obj: Dict[str, Any],
    verifier_fn: Callable[[Dict[str, Any]], bool],
    *,
    digest_key: str = "certificate_sha256",
    verdict_paths: Optional[List[Path]] = None,
) -> Dict[str, Any]:
    """
    Two-tier tamper audit for a certificate-like JSON object:

      - Probe 1 (Hash flip). Flips nibble 0 of `digest_key` without changing the body.
        A missing, empty or non-string digest returns a reason instead of raising.
      - Probe 2 (Re-hashed semantic leaf mutation). Walks every boolean, integer,
        float and string leaf, nested objects and lists included, mutates one leaf
        at a time and recomputes `digest_key` validly. A `num/den` string mutates
        as a rational. Any other string changes its last character.

    Without `verdict_paths`, probe 2 fails with `rehashed_semantic_tamper_accepted`
    only when the verifier accepts every single-leaf mutation, so the field the
    witness depends on has been tried. The result lists `mutated_paths`. If any
    mutation is rejected the probe passes and reports that leaf as `rejected_path`.
    With `verdict_paths`, each named leaf must be rejected after mutation; the first
    accepted one is reported as `mutated_path`.

    Returns {"ok": True, "probes_passed": 2, ...} only if both tiers are rejected.
    An empty or malformed `verdict_paths`, a non-object certificate, a
    certificate holding a value JSON cannot carry, a non-string
    `digest_key`, and a non-callable verifier return a reason instead of
    a pass or a raise. An empty list would otherwise run
    zero probe-2 mutations and still report both probes passed.
    """
    if not isinstance(cert_obj, dict):
        return {"ok": False, "reason": "certificate_not_an_object"}
    if verdict_paths is not None:
        if isinstance(verdict_paths, (list, tuple)) and len(verdict_paths) == 0:
            return {"ok": False, "reason": "verdict_paths_empty"}
        if not isinstance(verdict_paths, (list, tuple)) or any(
            not isinstance(path, (list, tuple))
            or len(path) == 0
            or any(
                not isinstance(step, (str, int))
                or isinstance(step, bool)
                or (isinstance(step, int) and step < 0)
                for step in path
            )
            for path in verdict_paths
        ):
            return {"ok": False, "reason": "verdict_paths_malformed"}
    if not isinstance(digest_key, str):
        return {"ok": False, "reason": "digest_key_not_a_string"}
    if not callable(verifier_fn):
        return {"ok": False, "reason": "verifier_not_callable"}
    shape_error = _json_shape_error(cert_obj)
    if shape_error is not None:
        return {"ok": False, "reason": "certificate_not_json", "detail": shape_error}
    # The baseline call gets a copy, like the tamper calls. A verifier
    # that writes into the object it is handed must not rewrite the
    # caller's certificate or plant a field for probe 2 to reject.
    if not _accepts(verifier_fn, json.loads(json.dumps(cert_obj))):
        return {"ok": False, "reason": "baseline_certificate_rejected"}

    # Probe 1: Outer hash nibble flip
    if digest_key not in cert_obj:
        return {"ok": False, "reason": "digest_missing"}
    old_sha = cert_obj[digest_key]
    if not isinstance(old_sha, str):
        return {"ok": False, "reason": "digest_not_a_string"}
    if old_sha == "":
        return {"ok": False, "reason": "digest_empty"}
    t_hash = json.loads(json.dumps(cert_obj))
    t_hash[digest_key] = ("0" if old_sha[0] != "0" else "1") + old_sha[1:]
    if _accepts(verifier_fn, t_hash):
        return {"ok": False, "reason": "hash_tamper_accepted"}

    # Probe 2: single-leaf semantic mutation + valid outer SHA-256 recomputation.
    body = {k: v for k, v in cert_obj.items() if k != digest_key}

    def tamper(path: Path) -> Optional[Dict[str, Any]]:
        t_sem = json.loads(json.dumps(cert_obj))
        if not _mutate_leaf(t_sem, path):
            return None
        t_sem[digest_key] = canonical_json_sha256(t_sem, digest_key=digest_key)
        return t_sem

    if verdict_paths is not None:
        for path in verdict_paths:
            path = list(path)
            if path == [digest_key]:
                # Mutating the digest and then recomputing it erases the
                # mutation. The digest is probe 1's field, not a verdict.
                return {"ok": False, "reason": "verdict_path_not_mutable", "mutated_path": path}
            try:
                t_sem = tamper(path)
            except (KeyError, IndexError, TypeError):
                return {"ok": False, "reason": "verdict_path_not_found", "mutated_path": path}
            if t_sem is None:
                return {"ok": False, "reason": "verdict_path_not_mutable", "mutated_path": path}
            if _accepts(verifier_fn, t_sem):
                return {"ok": False, "reason": "rehashed_semantic_tamper_accepted", "mutated_path": path}
        return {"ok": True, "probes_passed": 2, "rejected_paths": [list(p) for p in verdict_paths]}

    leaves: List[Path] = []
    _mutable_leaves(body, [], leaves)
    leaves.sort(key=_leaf_rank)
    if len(leaves) > MAX_PROBE2_MUTATIONS:
        return {"ok": False, "reason": "too_many_semantic_fields", "field_count": len(leaves)}
    tried: List[Path] = []
    for path in leaves:
        t_sem = tamper(path)
        if t_sem is None:
            continue
        tried.append(path)
        if not _accepts(verifier_fn, t_sem):
            return {"ok": True, "probes_passed": 2, "rejected_path": path}
    if not tried:
        return {"ok": False, "reason": "no_mutable_semantic_field_found"}
    return {"ok": False, "reason": "rehashed_semantic_tamper_accepted", "mutated_paths": tried}
