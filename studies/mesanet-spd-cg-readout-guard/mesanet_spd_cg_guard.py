#!/usr/bin/env python3
"""Exact pure-Q MesaNet LDLT SPD guard, bimodal CG stagnation detector, and spectral cap verifier.

Zero-dependency pure Python 3 stdlib module using exact rational arithmetic (`fractions.Fraction`).
Provides:
  1. Exact rational symmetric positive-definite (SPD) guard via root-free LDLT decomposition.
  2. Exact Conjugate Gradient (CG) solver with strict quadratic energy descent, pairwise residual
     orthogonality, A-conjugacy enforcement, and adaptive relative-residual stopping.
  3. Exact IEEE-754 round-to-nearest-even (RNE) BF16 simulator (normal + subnormal clamp) and
     CG residual-stagnation detector comparing recurred vs true recomputed residuals.
  4. Spectral condition-number cap verifier for decay-bounded Gram recurrences and BF16 vs FP32
     condition-precision cliff certification.
  5. Deterministic self-checking CLI (`--check --json`, `--write`) verifying all exact witnesses,
     deep semantic negative controls, AST purity, and committed JSON certificate parity.
"""

from __future__ import annotations

import argparse
import ast
from collections.abc import Mapping, Sequence
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any

SCHEMA_VERSION = "weft.study.mesanet_spd_cg_readout_guard.v1"
CERTIFICATE_FILENAME = "mesanet_spd_guard_certificate.json"

ZERO = Fraction(0, 1)
ONE = Fraction(1, 1)
TWO = Fraction(2, 1)

DEFAULT_SPEC: dict[str, Any] = {
    "lambda_min_q": "1/4",
    "b_gamma_q": "399/400",
    "cg_tol_eps_q": "1/10000",
    "cg_test_dims": [2, 3, 4, 6, 8, 12, 16],
    "fixed_cg_steps": 30,
    "min_step_cut_factor": 2,
    "bug1_early_dim": 4,
    "bug1_fixed30_dim": 32,
    "bimodal_head_count": 16,
    "bimodal_head_dim": 32,
    "bf16_mantissa_bits": 7,
    "fp32_mantissa_bits": 23,
    "bf16_witness_h_q": [
        ["1027/8", "515/256"],
        ["515/256", "65/2048"],
    ],
    "bf16_stagnation_a2_q": [
        ["257/4", "48/1"],
        ["48/1", "145/4"],
    ],
    "bf16_stagnation_q2_q": ["1/1", "-1/1"],
    "bf16_stagnation_steps": 10,
    "screaming_max_steps_t": 2000,
    "screaming_kappa_cap_q": "1601/1",
}

BANNED_PY_MODULES = frozenset({
    "torch",
    "numpy",
    "scipy",
    "sympy",
    "math",
    "cmath",
    "decimal",
    "random",
    "ctypes",
    "pickle",
    "marshal",
    "operator",
    "importlib",
    "builtins",
})

BANNED_PY_CALLS = frozenset({
    "float",
    "complex",
    "eval",
    "exec",
    "compile",
    "getattr",
    "setattr",
    "delattr",
    "vars",
    "globals",
    "locals",
    "breakpoint",
    "import_module",
    "pow",
    "round",
    "divmod",
})

BANNED_DUNDER_ATTRS = frozenset({
    "__import__",
    "__subclasses__",
    "__globals__",
    "__code__",
    "__builtins__",
    "__getattribute__",
    "__new__",
    "__truediv__",
    "__rtruediv__",
    "__itruediv__",
    "__pow__",
    "__rpow__",
    "__ipow__",
    "__float__",
    "__complex__",
    "_getframe",
})

MAX_JSON_BYTES = 1_048_576


class GuardViolationError(ValueError):
    """Fail-closed exception raised when any SPD, CG, BF16, spectral, or hygiene invariant fails."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


def require_guard(condition: bool, code: str, message: str) -> None:
    """Fail-closed invariant check replacing bare assert statements."""
    if not condition:
        raise GuardViolationError(code, message)


def is_strict_int(val: Any) -> bool:
    """Return True iff val is an int and not a bool."""
    return type(val) is int


def pow_int(base: int, exp: int) -> int:
    """Exact non-negative integer exponentiation without '**'."""
    require_guard(is_strict_int(base), "ERR_BAD_INT", f"Base must be strict int, got {type(base).__name__}")
    require_guard(is_strict_int(exp) and exp >= 0, "ERR_BAD_EXP", f"Exponent must be non-negative int, got {exp!r}")
    acc = 1
    b = base
    e = exp
    while e > 0:
        if e % 2 == 1:
            acc = acc * b
        e = e // 2
        if e > 0:
            b = b * b
    return acc


def q_inv(val: Fraction) -> Fraction:
    """Exact rational multiplicative inverse without true division '/'."""
    require_guard(isinstance(val, Fraction), "ERR_BAD_Q", f"Expected Fraction, got {type(val).__name__}")
    require_guard(val != ZERO, "ERR_ZERO_DIV", "Zero denominator in rational inversion")
    if val.numerator < 0:
        return Fraction(-val.denominator, -val.numerator)
    return Fraction(val.denominator, val.numerator)


def q_div(lhs: Fraction, rhs: Fraction) -> Fraction:
    """Exact rational quotient lhs / rhs using integer numerator/denominator arithmetic."""
    require_guard(isinstance(lhs, Fraction) and isinstance(rhs, Fraction), "ERR_BAD_Q", "Expected Fraction operands")
    return lhs * q_inv(rhs)


def parse_q(text: Any) -> Fraction:
    """Parse canonical 'num/den' rational string strictly into Fraction."""
    require_guard(type(text) is str, "ERR_BAD_Q_STR", f"Expected rational string, got {type(text).__name__}")
    parts = text.split("/")
    require_guard(len(parts) == 2, "ERR_BAD_Q_STR", f"Malformed rational string: {text!r}")
    num_s, den_s = parts[0], parts[1]
    require_guard(bool(re.fullmatch(r"-?[0-9]+", num_s)), "ERR_BAD_Q_STR", f"Invalid numerator: {text!r}")
    require_guard(bool(re.fullmatch(r"[0-9]+", den_s)), "ERR_BAD_Q_STR", f"Invalid denominator: {text!r}")
    try:
        num = int(num_s)
        den = int(den_s)
    except ValueError as exc:
        raise GuardViolationError("ERR_BAD_Q_STR", f"Rational string too large: {text[:32]!r}") from exc
    require_guard(den > 0, "ERR_BAD_Q_STR", f"Zero denominator in {text!r}")
    value = Fraction(num, den)
    require_guard(q_to_str(value) == text, "ERR_BAD_Q_STR", f"Non-canonical rational string: {text!r}")
    return value


def q_to_str(val: Fraction) -> str:
    """Format Fraction as canonical reduced 'numerator/denominator' string."""
    require_guard(isinstance(val, Fraction), "ERR_BAD_Q", f"Expected Fraction, got {type(val).__name__}")
    return f"{val.numerator}/{val.denominator}"


def sha256_bytes(data: bytes) -> str:
    """Hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def canonical_json_bytes(payload: Mapping[str, Any]) -> bytes:
    """Deterministic ASCII canonical JSON serialization of a strict JSON payload.

    Only dict, list, str, int, bool, and None values are accepted, with string
    dict keys. Anything else is rejected instead of being coerced, so the
    bytes always parse back through parse_strict_json.
    """
    require_guard(isinstance(payload, dict), "ERR_BAD_CANONICAL_JSON", "Payload must be a JSON object")
    active: set[int] = set()
    stack: list[tuple[Any, bool]] = [(payload, False)]
    while stack:
        value, leaving = stack.pop()
        if leaving:
            active.discard(id(value))
            continue
        if isinstance(value, (dict, list)):
            require_guard(
                id(value) not in active,
                "ERR_BAD_CANONICAL_JSON",
                "Circular JSON payload rejected",
            )
            active.add(id(value))
            stack.append((value, True))
            if isinstance(value, dict):
                for key, item in value.items():
                    require_guard(type(key) is str, "ERR_BAD_CANONICAL_JSON", f"JSON object key must be str, got {type(key).__name__}")
                    stack.append((item, False))
            else:
                for item in value:
                    stack.append((item, False))
        elif value is None or type(value) in (str, int, bool):
            pass
        else:
            raise GuardViolationError("ERR_BAD_CANONICAL_JSON", f"Value is not strict JSON: {type(value).__name__}")
    try:
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    except (ValueError, RecursionError) as exc:
        raise GuardViolationError("ERR_BAD_CANONICAL_JSON", f"Payload cannot be rendered as canonical JSON: {exc}") from exc


def certificate_payload_sha256(payload: Mapping[str, Any]) -> str:
    """Compute SHA-256 over certificate payload excluding 'certificate_sha256'."""
    filtered = {k: v for k, v in payload.items() if k != "certificate_sha256"}
    return sha256_bytes(canonical_json_bytes(filtered))


def parse_strict_json(raw_text: str) -> Any:
    """Parse JSON strictly rejecting floats, NaN/Infinity constants, and duplicate keys."""
    def reject_const(val: str) -> Any:
        raise GuardViolationError("ERR_NON_FINITE_JSON", f"Non-finite JSON constant rejected: {val}")

    def reject_float(val: str) -> Any:
        raise GuardViolationError("ERR_FLOAT_JSON", f"Floating-point JSON value rejected: {val}")

    def no_dup_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise GuardViolationError("ERR_DUP_JSON_KEY", f"Duplicate JSON key rejected: {k}")
            out[k] = v
        return out

    require_guard(type(raw_text) is str, "ERR_JSON_PARSE", f"JSON text must be str, got {type(raw_text).__name__}")
    try:
        return json.loads(
            raw_text,
            parse_constant=reject_const,
            parse_float=reject_float,
            object_pairs_hook=no_dup_pairs,
        )
    except GuardViolationError:
        raise
    except json.JSONDecodeError as exc:
        raise GuardViolationError("ERR_JSON_PARSE", f"Malformed JSON: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise GuardViolationError("ERR_JSON_PARSE", f"Malformed JSON: {exc}") from exc


def read_regular_utf8_nofollow(path: Path) -> str:
    """Read a regular non-symlink UTF-8 file with LF-only and byte-size enforcement."""
    require_guard(isinstance(path, Path), "ERR_BAD_PATH", "Path must be pathlib.Path")
    try:
        lst = os.lstat(str(path))
    except OSError as exc:
        raise GuardViolationError("ERR_FILE_MISSING", f"Cannot stat {path.name}: {exc}") from exc
    require_guard(not stat.S_ISLNK(lst.st_mode), "ERR_SYMLINK_FORBIDDEN", f"Symlink rejected: {path.name}")
    require_guard(stat.S_ISREG(lst.st_mode), "ERR_NOT_REGULAR_FILE", f"Non-regular file rejected: {path.name}")
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW
    except AttributeError:
        flags = os.O_RDONLY
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        raise GuardViolationError("ERR_FILE_OPEN", f"Cannot open {path.name}: {exc}") from exc
    try:
        fst = os.fstat(fd)
        require_guard(stat.S_ISREG(fst.st_mode), "ERR_NOT_REGULAR_FILE", f"Opened non-regular file: {path.name}")
        require_guard(fst.st_size <= MAX_JSON_BYTES, "ERR_FILE_TOO_LARGE", f"File exceeds {MAX_JSON_BYTES} bytes: {path.name}")
        chunks: list[bytes] = []
        total = 0
        while True:
            buf = os.read(fd, 65536)
            if not buf:
                break
            total = total + len(buf)
            require_guard(total <= MAX_JSON_BYTES, "ERR_FILE_TOO_LARGE", f"File read exceeds {MAX_JSON_BYTES} bytes")
            chunks.append(buf)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    require_guard(b"\r" not in raw, "ERR_CRLF_FORBIDDEN", f"CRLF detected in {path.name}")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GuardViolationError("ERR_BAD_UTF8", f"Invalid UTF-8 in {path.name}: {exc}") from exc


def _check_scope_dup_defs(scope_node: ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
    seen: set[str] = set()
    stack = list(reversed(scope_node.body))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name in seen:
                raise GuardViolationError("ERR_AST_DUP_DEF", f"Duplicate definition {node.name}")
            seen.add(node.name)
            _check_scope_dup_defs(node)
        else:
            for child in reversed(list(ast.iter_child_nodes(node))):
                stack.append(child)


def check_pure_q_ast(source_text: str, filename: str) -> dict[str, Any]:
    """Verify Python source contains zero bare asserts, floats, '/', '**', or banned calls."""
    require_guard(type(source_text) is str, "ERR_AST_PARSE", f"Source text must be str, got {type(source_text).__name__}")
    try:
        tree = ast.parse(source_text, filename=filename)
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise GuardViolationError("ERR_AST_PARSE", f"Source does not parse in {filename}: {exc}") from exc
    _check_scope_dup_defs(tree)
    node_count = 0
    for node in ast.walk(tree):
        node_count = node_count + 1
        if isinstance(node, ast.Assert):
            raise GuardViolationError("ERR_AST_BARE_ASSERT", f"Bare assert forbidden in {filename}")
        if isinstance(node, ast.Div):
            raise GuardViolationError("ERR_AST_TRUE_DIV", f"True division '/' forbidden in {filename}")
        if isinstance(node, ast.Pow):
            raise GuardViolationError("ERR_AST_POW", f"Power operator '**' forbidden in {filename}")
        if isinstance(node, ast.Constant):
            if type(node.value).__name__ in ("float", "complex"):
                raise GuardViolationError("ERR_AST_FLOAT", f"Float/complex literal forbidden in {filename}")
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_mod = alias.name.split(".")[0]
                if root_mod in BANNED_PY_MODULES:
                    raise GuardViolationError("ERR_AST_BANNED_IMPORT", f"Banned import {alias.name}")
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root_mod = mod.split(".")[0]
            if root_mod in BANNED_PY_MODULES:
                raise GuardViolationError("ERR_AST_BANNED_IMPORT", f"Banned import-from {mod}")
            for alias in node.names:
                if alias.name in BANNED_PY_CALLS or alias.name in BANNED_DUNDER_ATTRS:
                    raise GuardViolationError("ERR_AST_BANNED_SYMBOL", f"Banned symbol import {alias.name}")
                if node.level and alias.name.split(".")[0] in BANNED_PY_MODULES:
                    raise GuardViolationError("ERR_AST_BANNED_IMPORT", f"Banned relative import {alias.name}")
        if isinstance(node, ast.Attribute):
            if node.attr in BANNED_DUNDER_ATTRS or node.attr in BANNED_PY_CALLS:
                raise GuardViolationError("ERR_AST_BANNED_ATTR", f"Banned attribute {node.attr}")
            if isinstance(node.value, ast.Name) and node.value.id in BANNED_PY_MODULES:
                raise GuardViolationError("ERR_AST_BANNED_MOD_ATTR", f"Banned module attr {node.value.id}.{node.attr}")
        if isinstance(node, ast.Name):
            if node.id in BANNED_PY_CALLS or node.id in BANNED_DUNDER_ATTRS:
                raise GuardViolationError("ERR_AST_BANNED_NAME", f"Banned identifier {node.id}")
    return {"filename": filename, "ast_clean": True, "ast_nodes_scanned": node_count}


# ---------------------------------------------------------------------------
# Exact Rational Linear Algebra & Root-Free LDLT SPD Guard
# ---------------------------------------------------------------------------

def require_q_value(val: Any, label: str) -> Fraction:
    """Require one exact Fraction value, with a coded refusal for any other type."""
    require_guard(
        isinstance(val, Fraction),
        "ERR_BAD_Q",
        f"{label} must be Fraction, got {type(val).__name__}",
    )
    return val


def require_q_vector(vec: Any, label: str) -> list[Fraction]:
    """Require a list or tuple of Fraction values and return it as a list copy."""
    require_guard(
        isinstance(vec, (list, tuple)),
        "ERR_BAD_Q",
        f"{label} must be a list or tuple of Fraction values, got {type(vec).__name__}",
    )
    return [require_q_value(item, label) for item in vec]


def require_q_matrix(mat: Any, label: str) -> list[list[Fraction]]:
    """Require a list or tuple of Fraction rows and return it as list copies."""
    require_guard(
        isinstance(mat, (list, tuple)),
        "ERR_BAD_Q",
        f"{label} must be a list or tuple of Fraction rows, got {type(mat).__name__}",
    )
    return [require_q_vector(row, label) for row in mat]


def dot_q(u: Sequence[Fraction], v: Sequence[Fraction]) -> Fraction:
    """Exact inner product over Q."""
    u = require_q_vector(u, "dot_q left vector")
    v = require_q_vector(v, "dot_q right vector")
    require_guard(len(u) == len(v), "ERR_DIM_MISMATCH", "dot_q dimension mismatch")
    acc = ZERO
    for a, b in zip(u, v):
        if a != ZERO and b != ZERO:
            acc = acc + a * b
    return acc


def norm_sq_q(v: Sequence[Fraction]) -> Fraction:
    """Exact squared Euclidean norm over Q."""
    return dot_q(v, v)


def vec_add_q(u: Sequence[Fraction], v: Sequence[Fraction]) -> list[Fraction]:
    """Exact vector addition over Q."""
    u = require_q_vector(u, "vec_add_q left vector")
    v = require_q_vector(v, "vec_add_q right vector")
    require_guard(len(u) == len(v), "ERR_DIM_MISMATCH", "vec_add_q dimension mismatch")
    return [a + b for a, b in zip(u, v)]


def vec_sub_q(u: Sequence[Fraction], v: Sequence[Fraction]) -> list[Fraction]:
    """Exact vector subtraction over Q."""
    u = require_q_vector(u, "vec_sub_q left vector")
    v = require_q_vector(v, "vec_sub_q right vector")
    require_guard(len(u) == len(v), "ERR_DIM_MISMATCH", "vec_sub_q dimension mismatch")
    return [a - b for a, b in zip(u, v)]


def vec_scale_q(c: Fraction, v: Sequence[Fraction]) -> list[Fraction]:
    """Exact scalar-vector product over Q."""
    c = require_q_value(c, "vec_scale_q scalar")
    v = require_q_vector(v, "vec_scale_q vector")
    return [c * a for a in v]


def mat_vec_q(A: Sequence[Sequence[Fraction]], x: Sequence[Fraction]) -> list[Fraction]:
    """Exact matrix-vector product over Q."""
    A = require_q_matrix(A, "mat_vec_q matrix")
    x = require_q_vector(x, "mat_vec_q vector")
    return [dot_q(row, x) for row in A]


def mat_add_q(A: Sequence[Sequence[Fraction]], B: Sequence[Sequence[Fraction]]) -> list[list[Fraction]]:
    """Exact matrix addition over Q."""
    A = require_q_matrix(A, "mat_add_q left matrix")
    B = require_q_matrix(B, "mat_add_q right matrix")
    require_guard(len(A) == len(B), "ERR_DIM_MISMATCH", "mat_add_q row mismatch")
    return [vec_add_q(ra, rb) for ra, rb in zip(A, B)]


def mat_scale_q(c: Fraction, A: Sequence[Sequence[Fraction]]) -> list[list[Fraction]]:
    """Exact scalar-matrix product over Q."""
    c = require_q_value(c, "mat_scale_q scalar")
    A = require_q_matrix(A, "mat_scale_q matrix")
    return [vec_scale_q(c, row) for row in A]


def outer_q(u: Sequence[Fraction], v: Sequence[Fraction]) -> list[list[Fraction]]:
    """Exact outer product u v^T over Q."""
    u = require_q_vector(u, "outer_q left vector")
    v = require_q_vector(v, "outer_q right vector")
    return [[a * b for b in v] for a in u]


def id_mat_q(n: int) -> list[list[Fraction]]:
    """Exact n x n identity matrix over Q."""
    require_guard(is_strict_int(n) and n > 0, "ERR_BAD_DIM", f"Identity dimension must be positive int, got {n!r}")
    return [[ONE if i == j else ZERO for j in range(n)] for i in range(n)]


def diag_mat_q(d: Sequence[Fraction]) -> list[list[Fraction]]:
    """Exact diagonal matrix from sequence of Fractions."""
    d = require_q_vector(d, "diag_mat_q diagonal")
    n = len(d)
    require_guard(n > 0, "ERR_BAD_DIM", "Diagonal matrix must be non-empty")
    return [[d[i] if i == j else ZERO for j in range(n)] for i in range(n)]


def phi2_q(A: Sequence[Sequence[Fraction]], q: Sequence[Fraction], x: Sequence[Fraction]) -> Fraction:
    """Twice the quadratic CG energy: phi2(x) = x^T A x - 2 q^T x."""
    return dot_q(x, mat_vec_q(A, x)) - TWO * dot_q(q, x)


def ldlt_decompose_q(A: Sequence[Sequence[Fraction]]) -> tuple[list[list[Fraction]], list[Fraction]]:
    """Compute exact root-free LDLT factorization of symmetric SPD matrix A over Q.

    Fails closed with GuardViolationError if A is empty, ragged/non-square, non-symmetric,
    or exhibits any non-positive diagonal pivot D[j] <= 0.
    """
    A = require_q_matrix(A, "ldlt_decompose_q matrix")
    n = len(A)
    require_guard(n > 0, "ERR_EMPTY_MATRIX", "Matrix must be non-empty")
    for row in A:
        require_guard(len(row) == n, "ERR_NON_SQUARE", "Matrix must be square")
    for i in range(n):
        for j in range(i + 1, n):
            require_guard(A[i][j] == A[j][i], "ERR_NON_SYMMETRIC", f"Matrix asymmetry at ({i},{j})")
    L = [[ONE if i == j else ZERO for j in range(n)] for i in range(n)]
    D = [ZERO] * n
    for j in range(n):
        s = A[j][j]
        for k in range(j):
            if L[j][k] != ZERO:
                s = s - L[j][k] * L[j][k] * D[k]
        require_guard(s > ZERO, "ERR_NON_SPD_PIVOT", f"Non-positive LDLT pivot at index {j}: {s}")
        D[j] = s
        inv_dj = q_inv(D[j])
        for i in range(j + 1, n):
            t = A[i][j]
            for k in range(j):
                if L[i][k] != ZERO and L[j][k] != ZERO:
                    t = t - L[i][k] * L[j][k] * D[k]
            L[i][j] = t * inv_dj
    return L, D


def ldlt_spd_guard(A: Sequence[Sequence[Fraction]]) -> bool:
    """Return True iff A is non-empty, square, symmetric, and strictly positive definite over Q."""
    try:
        ldlt_decompose_q(A)
        return True
    except GuardViolationError:
        return False


def require_spd_q(M: Sequence[Sequence[Fraction]], label: str) -> tuple[list[list[Fraction]], list[Fraction]]:
    """Fail-closed SPD guard returning exact (L, D) factors."""
    try:
        return ldlt_decompose_q(M)
    except GuardViolationError as exc:
        raise GuardViolationError("ERR_NOT_SPD", f"{label} must be symmetric SPD ({exc.code}: {exc.message})") from exc


def verify_orthogonal_residual_pair_q(r_i: Sequence[Fraction], r_j: Sequence[Fraction]) -> None:
    """Require exact residual orthogonality r_i^T r_j == 0."""
    require_guard(dot_q(r_i, r_j) == ZERO, "ERR_CG_NON_ORTHOGONAL", "CG residuals lost exact orthogonality")


def verify_a_conjugate_ap_q(p_i: Sequence[Fraction], ap_j: Sequence[Fraction]) -> None:
    """Require exact A-conjugacy p_i^T (A p_j) == 0."""
    require_guard(dot_q(p_i, ap_j) == ZERO, "ERR_CG_NON_CONJUGATE", "CG directions lost exact A-conjugacy")


def verify_cg_energy_descent_q(phi_new: Fraction, phi_prev: Fraction) -> None:
    """Require strict quadratic energy decrease phi2(x_{k+1}) < phi2(x_k)."""
    phi_new = require_q_value(phi_new, "phi_new")
    phi_prev = require_q_value(phi_prev, "phi_prev")
    require_guard(phi_new < phi_prev, "ERR_CG_ENERGY_INCREASE", "CG energy failed strict decrease")


def cg_solve_exact(
    A: Sequence[Sequence[Fraction]],
    q: Sequence[Fraction],
    *,
    x0: Sequence[Fraction] | None = None,
    max_steps: int | None = None,
    tol_rel_sq: Fraction | None = None,
) -> dict[str, Any]:
    """Exact pure-Q Conjugate Gradient solver with full Krylov invariant checks."""
    q = require_q_vector(q, "cg_solve_exact RHS vector")
    n = len(q)
    require_guard(n > 0, "ERR_EMPTY_RHS", "RHS vector q must be non-empty")
    require_spd_q(A, "cg_solve_exact matrix")
    require_guard(len(A) == n, "ERR_DIM_MISMATCH", "Matrix and RHS dimensions must match")
    if max_steps is None:
        step_cap = n
    else:
        require_guard(is_strict_int(max_steps) and max_steps >= 0, "ERR_BAD_MAX_STEPS", "max_steps must be non-negative int")
        step_cap = max_steps
    if tol_rel_sq is not None:
        require_guard(isinstance(tol_rel_sq, Fraction) and tol_rel_sq >= ZERO, "ERR_BAD_TOL", "tol_rel_sq must be non-negative Fraction")

    x = [ZERO] * n if x0 is None else require_q_vector(x0, "cg_solve_exact initial guess")
    require_guard(len(x) == n, "ERR_DIM_MISMATCH", "Initial guess x0 dimension mismatch")

    r = vec_sub_q(q, mat_vec_q(A, x))
    p = list(r)
    r0_sq = norm_sq_q(r)
    residuals = [list(r)]
    directions: list[list[Fraction]] = []
    ap_list: list[list[Fraction]] = []
    energies = [phi2_q(A, q, x)]
    steps_taken = 0

    for _ in range(step_cap):
        rr = norm_sq_q(r)
        if rr == ZERO:
            break
        if tol_rel_sq is not None and steps_taken > 0 and rr <= tol_rel_sq * r0_sq:
            break
        Ap = mat_vec_q(A, p)
        pAp = dot_q(p, Ap)
        require_guard(pAp > ZERO, "ERR_NON_POSITIVE_ANORM", "Non-positive A-norm during exact CG")
        directions.append(list(p))
        ap_list.append(Ap)
        alpha = q_div(rr, pAp)
        x = vec_add_q(x, vec_scale_q(alpha, p))
        r_new = vec_sub_q(r, vec_scale_q(alpha, Ap))
        phi_new = phi2_q(A, q, x)
        verify_cg_energy_descent_q(phi_new, energies[-1])
        energies.append(phi_new)
        residuals.append(list(r_new))
        steps_taken = steps_taken + 1
        rr_new = norm_sq_q(r_new)
        if rr_new == ZERO:
            r = r_new
            break
        if tol_rel_sq is not None and rr_new <= tol_rel_sq * r0_sq:
            r = r_new
            break
        beta = q_div(rr_new, rr)
        p = vec_add_q(r_new, vec_scale_q(beta, p))
        r = r_new

    for i in range(len(residuals)):
        for j in range(i + 1, len(residuals)):
            verify_orthogonal_residual_pair_q(residuals[i], residuals[j])
    for i in range(len(directions)):
        for j in range(i + 1, len(directions)):
            verify_a_conjugate_ap_q(directions[i], ap_list[j])

    r_final_sq = norm_sq_q(r)
    rel_sq = ZERO if r0_sq == ZERO else q_div(r_final_sq, r0_sq)
    return {
        "x": x,
        "r": r,
        "steps": steps_taken,
        "r0_sq": r0_sq,
        "r_final_sq": r_final_sq,
        "rel_sq": rel_sq,
        "energies": energies,
    }


# ---------------------------------------------------------------------------
# Exact IEEE-754 RNE BF16 Simulation & CG Residual-Stagnation Detector
# ---------------------------------------------------------------------------

def bf16_round_q(val: Fraction) -> Fraction:
    """Exact pure-Q IEEE-754 round-to-nearest-even (RNE) BF16 conversion (7-bit significand, e >= -126).

    A magnitude at or above the overflow tie, 511 * 2^119, rounds to infinity
    in BF16. A Fraction cannot hold infinity, so that range raises
    ERR_BF16_OVERFLOW instead of returning a finite value past the format.
    """
    require_guard(isinstance(val, Fraction), "ERR_BAD_Q", "bf16_round_q expects Fraction")
    if val == ZERO:
        return ZERO
    neg = val < ZERO
    mag = -val if neg else val
    require_guard(
        mag < Fraction(511 * pow_int(2, 119), 1),
        "ERR_BF16_OVERFLOW",
        "BF16 value overflows the finite range",
    )
    e = 0
    while mag >= TWO:
        mag = mag * Fraction(1, 2)
        e = e + 1
    while mag < ONE and e > -126:
        mag = mag * TWO
        e = e - 1
    scaled = mag * 128
    q_int = scaled.numerator // scaled.denominator
    rem = scaled.numerator - q_int * scaled.denominator
    twice_rem = rem * 2
    if twice_rem > scaled.denominator or (twice_rem == scaled.denominator and (q_int % 2 == 1)):
        q_int = q_int + 1
    if q_int >= 256:
        q_int = 128
        e = e + 1
    res = Fraction(q_int, 128)
    if e >= 0:
        res = res * pow_int(2, e)
    else:
        res = Fraction(res.numerator, res.denominator * pow_int(2, -e))
    return -res if neg else res


def bf16_dot_q(u: Sequence[Fraction], v: Sequence[Fraction]) -> Fraction:
    """Sequential IEEE-754 RNE BF16 dot product over Q."""
    u = require_q_vector(u, "bf16_dot_q left vector")
    v = require_q_vector(v, "bf16_dot_q right vector")
    require_guard(len(u) == len(v), "ERR_DIM_MISMATCH", "bf16_dot_q dimension mismatch")
    acc = ZERO
    for a, b in zip(u, v):
        acc = bf16_round_q(acc + bf16_round_q(bf16_round_q(a) * bf16_round_q(b)))
    return acc


def bf16_cg_trace(A: Sequence[Sequence[Fraction]], q: Sequence[Fraction], steps: int) -> dict[str, Any]:
    """Run exact-modeled BF16 CG recurrence and compare recurred vs true recomputed residuals."""
    require_guard(is_strict_int(steps) and steps >= 1, "ERR_BAD_STEPS", "BF16 CG steps must be positive int")
    A = require_q_matrix(A, "bf16_cg_trace matrix")
    q = require_q_vector(q, "bf16_cg_trace RHS vector")
    n = len(q)
    require_guard(n > 0 and len(A) == n, "ERR_DIM_MISMATCH", "BF16 CG dimension mismatch")
    x = [ZERO] * n
    r = [bf16_round_q(v) for v in q]
    p = list(r)
    Ab = [[bf16_round_q(v) for v in row] for row in A]
    steps_run = 0
    for _ in range(steps):
        rr = bf16_dot_q(r, r)
        if rr == ZERO:
            break
        Ap = [bf16_dot_q(row, p) for row in Ab]
        pAp = bf16_dot_q(p, Ap)
        if pAp == ZERO:
            break
        alpha = bf16_round_q(q_div(rr, pAp))
        x = [bf16_round_q(xi + bf16_round_q(alpha * pi)) for xi, pi in zip(x, p)]
        r_new = [bf16_round_q(ri - bf16_round_q(alpha * api)) for ri, api in zip(r, Ap)]
        rr_new = bf16_dot_q(r_new, r_new)
        beta = bf16_round_q(q_div(rr_new, rr))
        p = [bf16_round_q(rn + bf16_round_q(beta * pi)) for rn, pi in zip(r_new, p)]
        r = r_new
        steps_run = steps_run + 1
    true_res = vec_sub_q(q, mat_vec_q(A, x))
    return {
        "x": x,
        "steps_run": steps_run,
        "reported_r_sq": norm_sq_q(r),
        "true_r_sq": norm_sq_q(true_res),
        "q_norm_sq": norm_sq_q(q),
    }


def detect_cg_stagnation_q(
    A: Sequence[Sequence[Fraction]],
    q: Sequence[Fraction],
    x: Sequence[Fraction],
    reported_r_sq: Fraction,
    *,
    divergence_ratio_limit: Fraction = Fraction(4, 1),
    stagnation_growth_limit: Fraction = Fraction(3, 1),
) -> dict[str, Any]:
    """Detect false-convergence CG residual stagnation via exact true-residual recomputation.

    Flags stagnation whenever:
      - true_r_sq > divergence_ratio_limit * reported_r_sq (recurred residual drifted away from q - Ax), OR
      - reported_r_sq == 0 and true_r_sq > 0 (exact zero claimed on non-converged iterate), OR
      - true_r_sq > stagnation_growth_limit * ||q||^2 (iterate blew up beyond initial norm ceiling).
    """
    require_guard(isinstance(reported_r_sq, Fraction) and reported_r_sq >= ZERO, "ERR_BAD_RESIDUAL", "reported_r_sq must be >= 0 Fraction")
    require_guard(isinstance(divergence_ratio_limit, Fraction) and divergence_ratio_limit >= ONE, "ERR_BAD_LIMIT", "divergence_ratio_limit must be >= 1")
    require_guard(isinstance(stagnation_growth_limit, Fraction) and stagnation_growth_limit > ZERO, "ERR_BAD_LIMIT", "stagnation_growth_limit must be > 0")
    true_res = vec_sub_q(q, mat_vec_q(A, x))
    true_r_sq = norm_sq_q(true_res)
    q_norm_sq = norm_sq_q(q)
    drift_flag = (reported_r_sq == ZERO and true_r_sq > ZERO) or (
        reported_r_sq > ZERO and true_r_sq > divergence_ratio_limit * reported_r_sq
    )
    growth_flag = q_norm_sq > ZERO and true_r_sq > stagnation_growth_limit * q_norm_sq
    stagnated = drift_flag or growth_flag
    return {
        "stagnated": stagnated,
        "drift_flag": drift_flag,
        "growth_flag": growth_flag,
        "reported_r_sq_q": q_to_str(reported_r_sq),
        "true_r_sq_q": q_to_str(true_r_sq),
        "q_norm_sq_q": q_to_str(q_norm_sq),
    }


def evaluate_adaptive_bimodal_heads_q(
    head_systems: Sequence[tuple[Sequence[Sequence[Fraction]], Sequence[Fraction]]],
    *,
    fixed_cg_steps: int,
    tol_rel_sq: Fraction,
) -> dict[str, Any]:
    """Evaluate per-head adaptive CG stopping against a fixed-step budget."""
    require_guard(
        isinstance(head_systems, (list, tuple)) and len(head_systems) > 0,
        "ERR_EMPTY_HEADS",
        "head_systems must be a non-empty list or tuple",
    )
    require_guard(is_strict_int(fixed_cg_steps) and fixed_cg_steps > 0, "ERR_BAD_FIXED_STEPS", "fixed_cg_steps must be positive int")
    steps_per_head: list[int] = []
    for head_system in head_systems:
        require_guard(
            isinstance(head_system, (list, tuple)) and len(head_system) == 2,
            "ERR_DIM_MISMATCH",
            "each head system must be a matrix and RHS pair",
        )
        A_head, q_head = head_system
        sol = cg_solve_exact(A_head, q_head, max_steps=len(q_head), tol_rel_sq=tol_rel_sq)
        steps_per_head.append(sol["steps"])
    adaptive_mean = Fraction(sum(steps_per_head), len(steps_per_head))
    require_guard(adaptive_mean > ZERO, "ERR_ZERO_STEPS", "Adaptive mean steps must be positive")
    cut_factor = q_div(Fraction(fixed_cg_steps, 1), adaptive_mean)
    return {
        "head_count": len(steps_per_head),
        "steps_per_head": steps_per_head,
        "adaptive_mean_steps_q": q_to_str(adaptive_mean),
        "fixed_steps": fixed_cg_steps,
        "step_cut_factor_q": q_to_str(cut_factor),
    }


# ---------------------------------------------------------------------------
# Guard Verification Predicates
# ---------------------------------------------------------------------------

def verify_bf16_spd_break_q(H_exact: Sequence[Sequence[Fraction]]) -> tuple[Fraction, Fraction]:
    """Verify H_exact is SPD while its BF16-rounded copy breaks LDLT SPD with negative determinant."""
    require_spd_q(H_exact, "H_exact")
    require_guard(len(H_exact) == 2 and len(H_exact[0]) == 2 and len(H_exact[1]) == 2, "ERR_DIM_MISMATCH", "Expected 2x2 witness")
    det_exact = H_exact[0][0] * H_exact[1][1] - H_exact[0][1] * H_exact[1][0]
    H_bf16 = [[bf16_round_q(x) for x in row] for row in H_exact]
    require_guard(not ldlt_spd_guard(H_bf16), "ERR_BF16_STILL_SPD", "BF16 witness must break SPD guard")
    det_bf16 = H_bf16[0][0] * H_bf16[1][1] - H_bf16[0][1] * H_bf16[1][0]
    require_guard(det_bf16 < ZERO, "ERR_BF16_NON_NEG_DET", "BF16 witness must have negative determinant")
    return det_exact, det_bf16


def verify_spd_regularization_q(H_sing: Sequence[Sequence[Fraction]], lam_min: Fraction) -> list[list[Fraction]]:
    """Verify singular Gram fails LDLT guard while H_sing + lam_min * I passes."""
    H_sing = require_q_matrix(H_sing, "H_sing")
    require_guard(isinstance(lam_min, Fraction) and lam_min > ZERO, "ERR_BAD_LAMBDA", "lambda_min must be positive Fraction")
    require_guard(not ldlt_spd_guard(H_sing), "ERR_NOT_SINGULAR", "Singular Gram must be rejected without Lambda")
    H_reg = mat_add_q(H_sing, mat_scale_q(lam_min, id_mat_q(len(H_sing))))
    require_spd_q(H_reg, "Regularized Gram")
    return H_reg


def verify_spectral_diag_floor_q(A: Sequence[Sequence[Fraction]], lam_min: Fraction) -> None:
    """Verify every diagonal entry satisfies Rayleigh floor A_ii >= lam_min."""
    A = require_q_matrix(A, "spectral floor matrix")
    lam_min = require_q_value(lam_min, "lambda_min")
    for row in A:
        require_guard(len(row) == len(A), "ERR_DIM_MISMATCH", "spectral floor matrix must be square")
    for i in range(len(A)):
        require_guard(A[i][i] >= lam_min, "ERR_SPECTRAL_FLOOR", f"Diagonal floor violation at index {i}: {A[i][i]} < {lam_min}")


def verify_kappa_cap_separation_q(kappa_capped: Fraction, kappa_uncapped: Fraction, kappa_cap: Fraction) -> None:
    """Verify decay-capped condition number stays <= cap while uncapped diverges > cap."""
    kappa_capped = require_q_value(kappa_capped, "kappa_capped")
    kappa_uncapped = require_q_value(kappa_uncapped, "kappa_uncapped")
    kappa_cap = require_q_value(kappa_cap, "kappa_cap")
    require_guard(kappa_capped <= kappa_cap, "ERR_KAPPA_CAP_EXCEEDED", "Capped condition number exceeded spectral cap")
    require_guard(kappa_uncapped > kappa_cap, "ERR_KAPPA_NO_SEPARATION", "Uncapped condition number failed cap separation")


def verify_rel_tol_exceeded_q(rel_sq: Fraction, tol_sq: Fraction, label: str) -> None:
    """Verify fixed-truncation relative residual strictly exceeds target squared tolerance."""
    rel_sq = require_q_value(rel_sq, "rel_sq")
    tol_sq = require_q_value(tol_sq, "tol_sq")
    require_guard(rel_sq > tol_sq, "ERR_FIXED_TRUNC_BELOW_TOL", f"{label} truncated CG failed to exceed tol_sq")


def verify_step_cut_factor_q(cut_factor: Fraction, min_cut: int) -> None:
    """Verify bimodal adaptive stopping achieves at least min_cut x reduction."""
    require_guard(is_strict_int(min_cut) and min_cut >= 1, "ERR_BAD_MIN_CUT", "min_cut must be positive int")
    cut_factor = require_q_value(cut_factor, "cut_factor")
    require_guard(cut_factor >= Fraction(min_cut, 1), "ERR_STEP_CUT_TOO_SMALL", f"Bimodal step cut {cut_factor} < {min_cut}x")


def verify_bf16_swamping_q(bf16_asym: Fraction) -> None:
    """Verify repeated BF16 +1/4 updates on 64 swamp completely back to 64/1."""
    bf16_asym = require_q_value(bf16_asym, "bf16_asym")
    require_guard(bf16_asym == Fraction(64, 1), "ERR_BF16_SWAMP_MISMATCH", f"BF16 swamping drift mismatch: {bf16_asym}")


def verify_precision_cliff_q(bf16_floor: Fraction, fp32_floor: Fraction) -> None:
    """Verify kappa_max * 2^-7 > 1 (BF16 collapse) while kappa_max * 2^-23 < 1/5000 (FP32 margin)."""
    bf16_floor = require_q_value(bf16_floor, "bf16_floor")
    fp32_floor = require_q_value(fp32_floor, "fp32_floor")
    require_guard(bf16_floor > ONE, "ERR_BF16_PRECISION_CLIFF", "BF16 kappa precision floor must exceed 1")
    require_guard(fp32_floor < Fraction(1, 5000), "ERR_FP32_PRECISION_FLOOR", "FP32 kappa precision floor must stay below 1/5000")


# ---------------------------------------------------------------------------
# Full Pillar-1 Witness Verification & Deep Semantic Negative Controls
# ---------------------------------------------------------------------------

def require_spec(spec: Mapping[str, Any]) -> tuple[Fraction, Fraction, Fraction]:
    """Check the witness spec shape and ranges before any witness runs.

    Returns lambda_min, b_gamma, and cg_tol_eps as exact Fractions. The key
    set must match DEFAULT_SPEC exactly, so a missing or extra key fails with
    a code instead of a bare KeyError or a silently ignored value.
    """
    require_guard(
        isinstance(spec, Mapping),
        "ERR_BAD_SPEC",
        f"spec must be a mapping, got {type(spec).__name__}",
    )
    require_guard(
        set(spec.keys()) == set(DEFAULT_SPEC.keys()),
        "ERR_BAD_SPEC",
        "spec keys must match DEFAULT_SPEC exactly",
    )
    lam_min = parse_q(spec["lambda_min_q"])
    require_guard(lam_min > ZERO, "ERR_BAD_SPEC", "lambda_min_q must be positive")
    b_gamma = parse_q(spec["b_gamma_q"])
    require_guard(ZERO < b_gamma < ONE, "ERR_BAD_SPEC", "b_gamma_q must lie between 0 and 1")
    eps = parse_q(spec["cg_tol_eps_q"])
    require_guard(eps > ZERO, "ERR_BAD_SPEC", "cg_tol_eps_q must be positive")
    kappa_cap = parse_q(spec["screaming_kappa_cap_q"])
    require_guard(kappa_cap > ZERO, "ERR_BAD_SPEC", "screaming_kappa_cap_q must be positive")

    dims = spec["cg_test_dims"]
    require_guard(
        isinstance(dims, list) and 0 < len(dims) <= 32,
        "ERR_BAD_SPEC",
        "cg_test_dims must be a non-empty list of at most 32 dimensions",
    )
    for n in dims:
        require_guard(
            is_strict_int(n) and 0 < n <= 64,
            "ERR_BAD_SPEC",
            "cg_test_dims entries must be strict ints between 1 and 64",
        )
    require_guard(len(set(dims)) == len(dims), "ERR_BAD_SPEC", "cg_test_dims entries must be unique")

    for key, cap in (
        ("fixed_cg_steps", 1000),
        ("bug1_early_dim", 64),
        ("bug1_fixed30_dim", 64),
        ("bf16_stagnation_steps", 1000),
        ("screaming_max_steps_t", 10000),
    ):
        value = spec[key]
        require_guard(
            is_strict_int(value) and 0 < value <= cap,
            "ERR_BAD_SPEC",
            f"{key} must be a strict int between 1 and {cap}",
        )
    require_guard(
        is_strict_int(spec["min_step_cut_factor"]) and spec["min_step_cut_factor"] >= 1,
        "ERR_BAD_SPEC",
        "min_step_cut_factor must be a positive strict int",
    )
    require_guard(
        spec["bf16_mantissa_bits"] == 7 and is_strict_int(spec["bf16_mantissa_bits"]),
        "ERR_BAD_SPEC",
        "bf16_mantissa_bits must equal 7",
    )
    require_guard(
        spec["fp32_mantissa_bits"] == 23 and is_strict_int(spec["fp32_mantissa_bits"]),
        "ERR_BAD_SPEC",
        "fp32_mantissa_bits must equal 23",
    )
    for key in ("bf16_witness_h_q", "bf16_stagnation_a2_q"):
        rows = spec[key]
        require_guard(
            isinstance(rows, list)
            and len(rows) == 2
            and all(isinstance(row, list) and len(row) == 2 for row in rows),
            "ERR_BAD_SPEC",
            f"{key} must be a 2 by 2 list of rational strings",
        )
    q2 = spec["bf16_stagnation_q2_q"]
    require_guard(
        isinstance(q2, list) and len(q2) == 2,
        "ERR_BAD_SPEC",
        "bf16_stagnation_q2_q must be a list of 2 rational strings",
    )
    return lam_min, b_gamma, eps


def verify_mesanet_readout_guards(spec: Mapping[str, Any] = DEFAULT_SPEC) -> dict[str, Any]:
    """Compute and verify all exact rational MesaNet SPD/CG/BF16/spectral-cap witnesses."""
    lam_min, b_gamma, eps = require_spec(spec)
    tol_sq = eps * eps

    # 1. Exact CG termination & Krylov orthogonality across n in {2, 3, 4, 6, 8, 12, 16}
    dims_summary: dict[str, dict[str, Any]] = {}
    for n in spec["cg_test_dims"]:
        require_guard(is_strict_int(n) and n > 0, "ERR_BAD_DIM", "cg_test_dims entries must be positive strict ints")
        H = [[ZERO for _ in range(n)] for _ in range(n)]
        for t in range(1, n + 1):
            k = [Fraction((i + t) % 5 + 1, 2) for i in range(n)]
            H = mat_add_q(H, outer_q(k, k))
        A = mat_add_q(H, mat_scale_q(lam_min, id_mat_q(n)))
        q = [Fraction(i + 1, 2) if i % 2 == 0 else Fraction(-(i + 1), 3) for i in range(n)]
        res = cg_solve_exact(A, q, max_steps=n)
        require_guard(res["r_final_sq"] == ZERO and res["steps"] <= n, "ERR_CG_NO_TERM", f"Exact CG failed on n={n}")
        dims_summary[str(n)] = {"steps": res["steps"], "r_final_sq_q": q_to_str(res["r_final_sq"])}

    # 2. Fixed-truncation residual floor & 16-head bimodal adaptive stopping
    early_dim = spec["bug1_early_dim"]
    dim30 = spec["bug1_fixed30_dim"]
    fixed_steps = spec["fixed_cg_steps"]
    bdim = spec["bimodal_head_dim"]
    bcount = spec["bimodal_head_count"]
    min_cut = spec["min_step_cut_factor"]
    require_guard(is_strict_int(bdim) and bdim == 32, "ERR_BAD_DIM", "bimodal_head_dim must equal 32")
    require_guard(is_strict_int(bcount) and bcount == 16, "ERR_BAD_HEADS", "bimodal_head_count must equal 16")

    A4 = diag_mat_q([ONE, Fraction(10, 1), Fraction(100, 1), Fraction(1000, 1)])
    q4 = [ONE, ONE, ONE, ONE]
    b1_n4_k2 = cg_solve_exact(A4, q4, max_steps=2)
    b1_n4_rel_sq = b1_n4_k2["rel_sq"]
    verify_rel_tol_exceeded_q(b1_n4_rel_sq, tol_sq, "n=4 k=2")
    b1_n4_exact = cg_solve_exact(A4, q4, max_steps=early_dim)
    require_guard(b1_n4_exact["r_final_sq"] == ZERO, "ERR_CG_NO_TERM", "n=4 exact must terminate")

    A32 = diag_mat_q([Fraction((i + 1) * (i + 1), 1) for i in range(dim30)])
    q32 = [ONE] * dim30
    b1_n32_k30 = cg_solve_exact(A32, q32, max_steps=fixed_steps)
    b1_n32_rel_sq = b1_n32_k30["rel_sq"]
    verify_rel_tol_exceeded_q(b1_n32_rel_sq, tol_sq, "n=32 fixed-30")
    b1_n32_exact = cg_solve_exact(A32, q32, max_steps=dim30)
    require_guard(b1_n32_exact["r_final_sq"] == ZERO, "ERR_CG_NO_TERM", "n=32 exact must terminate")

    d_fast = diag_mat_q([ONE] * (bdim - 3) + [TWO, Fraction(4, 1), Fraction(8, 1)])
    d_slow = diag_mat_q([ONE, ONE] + [Fraction(i * i, 1) for i in range(2, bdim)])
    q_bi = [ONE] * bdim
    sol_fast = cg_solve_exact(d_fast, q_bi, max_steps=bdim, tol_rel_sq=tol_sq)
    sol_slow = cg_solve_exact(d_slow, q_bi, max_steps=bdim, tol_rel_sq=tol_sq)
    head_steps = [sol_fast["steps"]] * 14 + [sol_slow["steps"]] * 2
    require_guard(len(head_steps) == bcount, "ERR_HEAD_MISMATCH", "Bimodal head count mismatch")
    adaptive_mean = Fraction(sum(head_steps), bcount)
    cut_factor = q_div(Fraction(fixed_steps, 1), adaptive_mean)
    verify_step_cut_factor_q(cut_factor, min_cut)

    # 3. BF16 SPD break, swamping, subnormal clamp, and residual stagnation detector
    H_exact = [[parse_q(x) for x in row] for row in spec["bf16_witness_h_q"]]
    det_exact, det_bf16 = verify_bf16_spd_break_q(H_exact)
    bf16_asym = bf16_round_q(bf16_round_q(Fraction(64, 1) + Fraction(1, 4)) + Fraction(1, 4))
    verify_bf16_swamping_q(bf16_asym)
    require_guard(bf16_round_q(Fraction(1, pow_int(2, 134))) == ZERO, "ERR_BF16_SUBNORMAL", "BF16 subnormal zero tie failed")
    require_guard(
        bf16_round_q(Fraction(3, pow_int(2, 134))) == Fraction(1, pow_int(2, 132)),
        "ERR_BF16_SUBNORMAL",
        "BF16 subnormal odd tie failed",
    )
    require_guard(
        bf16_round_q(Fraction(1, pow_int(2, 127)) + Fraction(1, pow_int(2, 134))) == Fraction(1, pow_int(2, 127)),
        "ERR_BF16_SUBNORMAL",
        "BF16 subnormal exponent clamp failed",
    )

    A2 = [[parse_q(x) for x in row] for row in spec["bf16_stagnation_a2_q"]]
    q2 = [parse_q(x) for x in spec["bf16_stagnation_q2_q"]]
    cg2_step1 = cg_solve_exact(A2, q2, max_steps=1)
    cg2_exact = cg_solve_exact(A2, q2, max_steps=2)
    cg2_bf16 = bf16_cg_trace(A2, q2, spec["bf16_stagnation_steps"])
    require_guard(cg2_step1["r_final_sq"] > cg2_step1["r0_sq"], "ERR_TRANSIENT_SPIKE", "A2 step-1 Euclidean residual spike missing")
    require_guard(cg2_exact["r_final_sq"] == ZERO, "ERR_CG_NO_TERM", "A2 exact CG must vanish in 2 steps")
    require_guard(cg2_bf16["reported_r_sq"] < Fraction(1, 100), "ERR_BF16_STAGNATION", "BF16 reported residual must appear tiny")
    require_guard(
        cg2_bf16["true_r_sq"] > Fraction(3, 1) * norm_sq_q(q2),
        "ERR_BF16_STAGNATION",
        "BF16 true residual must stagnate > 3 * ||q||^2",
    )
    stag_bf16 = detect_cg_stagnation_q(A2, q2, cg2_bf16["x"], cg2_bf16["reported_r_sq"])
    stag_exact = detect_cg_stagnation_q(A2, q2, cg2_exact["x"], cg2_exact["r_final_sq"])
    require_guard(stag_bf16["stagnated"] and stag_bf16["drift_flag"] and stag_bf16["growth_flag"], "ERR_STAG_DETECTOR", "Stagnation detector missed BF16 stall")
    require_guard(not stag_exact["stagnated"], "ERR_STAG_FALSE_POS", "Stagnation detector false positive on exact CG")

    # 4. Spectral condition cap (singular Lambda=0 vs lambda_min=1/4, b_gamma=399/400, BF16 vs FP32 cliff)
    H_sing = [[ONE, TWO], [TWO, Fraction(4, 1)]]
    H_reg = verify_spd_regularization_q(H_sing, lam_min)
    verify_spectral_diag_floor_q(H_reg, lam_min)

    t_max = spec["screaming_max_steps_t"]
    require_guard(is_strict_int(t_max) and t_max > 0, "ERR_BAD_STEPS", "screaming_max_steps_t must be positive int")
    h_uncapped = Fraction(t_max, 1)
    kappa_uncapped = ONE + q_div(h_uncapped, lam_min)
    b_pow_t = Fraction(pow_int(b_gamma.numerator, t_max), pow_int(b_gamma.denominator, t_max))
    one_minus_b = ONE - b_gamma
    h_capped = q_div(ONE - b_pow_t, one_minus_b)
    kappa_capped = ONE + q_div(h_capped, lam_min)
    kappa_cap = parse_q(spec["screaming_kappa_cap_q"])
    verify_kappa_cap_separation_q(kappa_capped, kappa_uncapped, kappa_cap)

    bf16_floor = kappa_cap * Fraction(1, pow_int(2, spec["bf16_mantissa_bits"]))
    fp32_floor = kappa_cap * Fraction(1, pow_int(2, spec["fp32_mantissa_bits"]))
    verify_precision_cliff_q(bf16_floor, fp32_floor)

    return {
        "cg_verified_dims": dims_summary,
        "fixed_truncation_and_bimodal": {
            "n4_k2_rel_sq_q": q_to_str(b1_n4_rel_sq),
            "n32_fixed30_rel_sq_q": q_to_str(b1_n32_rel_sq),
            "fast_head_steps": sol_fast["steps"],
            "slow_head_steps": sol_slow["steps"],
            "bimodal_adaptive_mean_steps_q": q_to_str(adaptive_mean),
            "bimodal_step_cut_factor_q": q_to_str(cut_factor),
        },
        "bf16_spd_and_stagnation": {
            "h_exact_det_q": q_to_str(det_exact),
            "h_bf16_det_q": q_to_str(det_bf16),
            "bf16_asym_64_plus_half_q": q_to_str(bf16_asym),
            "a2_exact_r0_sq_q": q_to_str(cg2_step1["r0_sq"]),
            "a2_exact_step1_spike_r_sq_q": q_to_str(cg2_step1["r_final_sq"]),
            "a2_exact_step2_r_sq_q": q_to_str(cg2_exact["r_final_sq"]),
            "a2_bf16_reported_r_sq_q": q_to_str(cg2_bf16["reported_r_sq"]),
            "a2_bf16_true_r_sq_q": q_to_str(cg2_bf16["true_r_sq"]),
            "stagnation_detected_on_bf16": stag_bf16["stagnated"],
            "stagnation_false_positive_on_exact": stag_exact["stagnated"],
        },
        "spectral_condition_cap": {
            "lambda_min_q": q_to_str(lam_min),
            "b_gamma_q": q_to_str(b_gamma),
            "t_steps": t_max,
            "uncapped_t2000_kappa_q": q_to_str(kappa_uncapped),
            "capped_t2000_kappa_floor": kappa_capped.numerator // kappa_capped.denominator,
            "capped_t2000_strict_lt_cap": kappa_capped < kappa_cap,
            "screaming_kappa_bound_q": q_to_str(kappa_cap),
            "bf16_kappa_ulp_product_q": q_to_str(bf16_floor),
            "fp32_kappa_ulp_product_q": q_to_str(fp32_floor),
        },
    }


def _expect_rejected(label: str, fn: Any) -> dict[str, Any]:
    try:
        fn()
    except GuardViolationError as exc:
        return {"control": label, "rejected": True, "error_code": exc.code}
    raise GuardViolationError("ERR_NEG_CONTROL_SURVIVED", f"Negative control failed to reject: {label}")


def run_negative_controls(spec: Mapping[str, Any] = DEFAULT_SPEC) -> dict[str, Any]:
    """Run all 14 deep semantic must-fail controls exercising every guard boundary."""
    lam_min, _b_gamma, eps = require_spec(spec)
    tol_sq = eps * eps
    kappa_cap = parse_q(spec["screaming_kappa_cap_q"])
    H_ex = [[parse_q(x) for x in r] for r in spec["bf16_witness_h_q"]]

    controls = (
        ("singular_zero_lambda_gram", lambda: require_spd_q([[ONE, TWO], [TWO, Fraction(4, 1)]], "singular_gram")),
        ("non_symmetric_matrix", lambda: require_spd_q([[TWO, ONE], [ZERO, TWO]], "non_symmetric")),
        ("indefinite_matrix_cg", lambda: cg_solve_exact([[ONE, TWO], [TWO, ONE]], [ONE, ZERO])),
        ("cg_non_orthogonal_residuals", lambda: verify_orthogonal_residual_pair_q([ONE, ONE], [ONE, ZERO])),
        ("cg_non_conjugate_directions", lambda: verify_a_conjugate_ap_q([ONE, ONE], mat_vec_q(diag_mat_q([ONE, TWO]), [ONE, ONE]))),
        ("cg_energy_increase", lambda: verify_cg_energy_descent_q(ONE, ZERO)),
        ("fixed30_false_convergence_at_tol", lambda: verify_rel_tol_exceeded_q(tol_sq, tol_sq, "fixed30_boundary")),
        ("bimodal_step_cut_below_2x", lambda: verify_step_cut_factor_q(Fraction(3, 2), spec["min_step_cut_factor"])),
        ("bf16_indefinite_admitted_as_spd", lambda: require_spd_q([[bf16_round_q(x) for x in r] for r in H_ex], "bf16_indef")),
        ("bf16_swamping_drift_missed", lambda: verify_bf16_swamping_q(Fraction(129, 2))),
        ("uncapped_gamma_exceeds_kappa_cap", lambda: verify_kappa_cap_separation_q(Fraction(8001, 1), Fraction(8001, 1), kappa_cap)),
        ("spectral_diagonal_floor_violation", lambda: verify_spectral_diag_floor_q(diag_mat_q([Fraction(1, 8), Fraction(4, 1)]), lam_min)),
        ("bf16_precision_cliff_understated", lambda: verify_precision_cliff_q(Fraction(1, 2), Fraction(1, 10000))),
        ("strict_json_float_and_dup_rejected", lambda: parse_strict_json('{"a": 1.5}')),
    )
    results = [_expect_rejected(name, fn) for name, fn in controls]
    return {
        "controls_passed": len(results),
        "all_rejected": True,
        "controls": results,
    }


def require_study_dir(study_dir: Path | None) -> Path:
    """Require a Path study directory, defaulting to this file's directory."""
    if study_dir is None:
        return Path(__file__).resolve().parent
    require_guard(
        isinstance(study_dir, Path),
        "ERR_BAD_PATH",
        f"study_dir must be pathlib.Path, got {type(study_dir).__name__}",
    )
    return study_dir


def build_certificate(study_dir: Path | None = None) -> dict[str, Any]:
    """Build deterministic canonical certificate payload with AST check and negative controls."""
    base_dir = require_study_dir(study_dir)
    self_path = Path(__file__).resolve()
    ast_info = check_pure_q_ast(read_regular_utf8_nofollow(self_path), self_path.name)
    witnesses = verify_mesanet_readout_guards(DEFAULT_SPEC)
    neg_controls = run_negative_controls(DEFAULT_SPEC)

    cert: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "execution_mode": "cpu_only_pure_q_stdlib",
        "status": "PASS",
        "ast_hygiene": ast_info,
        "witnesses": witnesses,
        "negative_controls": neg_controls,
    }
    cert["certificate_sha256"] = certificate_payload_sha256(cert)
    _ = base_dir
    return cert


def verify_committed_certificate(study_dir: Path | None = None) -> dict[str, Any]:
    """Recompute certificate and enforce strict exact parity against committed JSON file."""
    base_dir = require_study_dir(study_dir)
    cert_path = base_dir.joinpath(CERTIFICATE_FILENAME)
    committed_raw = read_regular_utf8_nofollow(cert_path)
    committed = parse_strict_json(committed_raw)
    require_guard(isinstance(committed, dict), "ERR_CERT_TYPE", "Committed certificate must be a JSON object")

    computed = build_certificate(base_dir)
    expected_sha = certificate_payload_sha256(committed)
    require_guard(
        committed.get("certificate_sha256") == expected_sha,
        "ERR_CERT_SELF_SHA",
        "Committed certificate_sha256 self-check mismatch",
    )
    require_guard(
        committed == computed,
        "ERR_CERT_DRIFT",
        "Committed certificate does not match recomputed pure-Q witnesses",
    )
    return computed


def write_committed_certificate(study_dir: Path | None = None) -> dict[str, Any]:
    """Compute and write deterministic LF-only JSON certificate.

    The write refuses a symlink at the certificate path, matching the read
    path, so a --write run cannot replace a file outside the study directory
    through a planted link.
    """
    base_dir = require_study_dir(study_dir)
    cert_path = base_dir.joinpath(CERTIFICATE_FILENAME)
    cert = build_certificate(base_dir)
    rendered = (json.dumps(cert, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    try:
        flags = flags | os.O_NOFOLLOW
    except AttributeError:
        pass
    try:
        fd = os.open(str(cert_path), flags, 0o644)
    except OSError as exc:
        raise GuardViolationError(
            "ERR_CERT_WRITE",
            f"Cannot open certificate for writing: {exc}",
        ) from exc
    try:
        fst = os.fstat(fd)
        require_guard(
            stat.S_ISREG(fst.st_mode),
            "ERR_CERT_WRITE",
            "Certificate path is not a regular file",
        )
        view = memoryview(rendered)
        while view:
            written = os.write(fd, view)
            view = view[written:]
    finally:
        os.close(fd)
    return cert


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="MesaNet LDLT SPD guard, bimodal CG stagnation detector, and spectral cap verifier."
    )
    parser.add_argument("--check", action="store_true", help="Recompute and verify committed JSON certificate parity.")
    parser.add_argument("--write", action="store_true", help="Generate/overwrite committed JSON certificate.")
    parser.add_argument("--json", action="store_true", help="Emit canonical JSON payload to stdout.")
    parser.add_argument("--study-dir", type=Path, default=None, help="Optional override study directory.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        if args.write and args.check:
            raise GuardViolationError("ERR_BAD_FLAGS", "Specify at most one of --check or --write")
        if args.write:
            payload = write_committed_certificate(args.study_dir)
        elif args.check:
            payload = verify_committed_certificate(args.study_dir)
        else:
            payload = build_certificate(args.study_dir)

        if args.json:
            sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n")
        else:
            sys.stdout.write(
                f"PASS schema={payload['schema']} controls={payload['negative_controls']['controls_passed']} "
                f"certificate_sha256={payload['certificate_sha256']}\n"
            )
        return 0
    except GuardViolationError as exc:
        sys.stderr.write(json.dumps({"status": "FAIL", "code": exc.code, "message": exc.message}, sort_keys=True) + "\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
