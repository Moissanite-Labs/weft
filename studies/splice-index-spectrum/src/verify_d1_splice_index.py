#!/usr/bin/env python3
"""Read-only exact verifier for the splice-index study.

Shares no code with the generator. Every number it reports is computed here from integers or
fractions. With no argument it prints one canonical JSON report. It writes nothing inside the
bundle. Missing or blank input ends with status 2, any failed check with status 1.
"""
from __future__ import annotations

import argparse
import ast
import copy
import hashlib
import io
import itertools
import json
import os
import re
import stat
import sys
from contextlib import redirect_stdout
from fractions import Fraction
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

README_SHA256 = "eac3b219bf4e0979a8678f53f8bb0b6b2a983b9450804dcaedd646d17aadfb08"
THEOREM_SHA256 = "e003847b4ee0ffb65d5b99b6cc849c25faf1395b30cf6a06816dd6d65643a4b5"
LEAN_RECEIPT_SHA256 = "e223f9e06ee29a723216c54aa220f5a7b32cd98f3e3a3da816e6be8f58cb1cc6"
LEAN_TREE_SHA256 = "d705cd8d54ee95e832b1b951edec10916f21707e678dfb2db950d32855248dc1"

ROOT = Path(__file__).resolve().parent.parent
NO_INPUT = "CS33_NO_INPUT"


class VerificationError(Exception):
    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(f"[{kind}] {message}")
        self.kind = kind
        self.message = message


def require(cond: bool, kind: str, message: str = "") -> None:
    if not cond:
        raise VerificationError(kind, message)


def _reject_json_float(token: str) -> None:
    raise VerificationError("FLOAT_FORBIDDEN", "binary number in JSON: " + token[:40])


def _reject_json_const(token: str) -> None:
    raise VerificationError("JSON_CONSTANT", "non-finite JSON constant: " + token[:40])


def _unique_pairs(pairs: list) -> dict:
    out: dict = {}
    for key, value in pairs:
        require(key not in out, "JSON_DUPLICATE_KEY", "duplicate key " + key[:40])
        out[key] = value
    return out


def parse_json(raw: Any) -> Any:
    require(b"\r" not in raw, "JSON_CRLF")
    require(raw.endswith(b"\n"), "JSON_NO_TRAILING_LF")
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_float=_reject_json_float,
            parse_constant=_reject_json_const,
        )
    except VerificationError:
        raise
    except ValueError:
        raise VerificationError("JSON_SYNTAX", "malformed JSON") from None


def exact_typed_eq(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(exact_typed_eq(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(exact_typed_eq(x, y) for x, y in zip(a, b))
    return bool(a == b)


def need_keys(obj: Any, keys: set, kind: str) -> None:
    require(type(obj) is dict and set(obj) == keys, kind, "unexpected key set")


def is_int(value: Any) -> bool:
    return type(value) is int


def need_matrix(value: Any, rows: int, cols: int, kind: str) -> list:
    require(type(value) is list and len(value) == rows and all(
        type(row) is list and len(row) == cols and all(is_int(x) for x in row) for row in value),
        kind, f"expected an integer matrix with {rows} rows and {cols} columns")
    return value


def sha(raw: Any) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


def compact(payload: Any) -> Any:
    return (json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode("ascii")


def imod(a: int, m: int) -> int:
    require(is_int(a) and is_int(m) and m > 0, "BAD_MOD")
    return divmod(a, m)[1]


# ----------------------------------------------------------------- source guard

ALLOWED_PY_IMPORTS = frozenset(
    ("argparse", "ast", "copy", "hashlib", "io", "itertools", "json", "os", "re", "stat", "sys",
     "counterfactual_harness")
)
ALLOWED_PY_FROM_MODULES = frozenset(
    ("__future__", "contextlib", "fractions", "math", "pathlib", "typing", "counterfactual_harness",
     "counterfactual_harness.selftest")
)
ALLOWED_IMP_GEN = frozenset((("hashlib", None), ("itertools", None), ("json", None), ("sys", None)))
ALLOWED_IMP_VER = frozenset((
    ("argparse", None), ("ast", None), ("copy", None), ("counterfactual_harness", None),
    ("hashlib", None), ("io", None), ("itertools", None), ("json", None), ("os", None),
    ("re", None), ("stat", None), ("sys", None),
))
ALLOWED_FROM_GEN = {
    "__future__": frozenset(("annotations",)),
    "fractions": frozenset(("Fraction",)),
    "math": frozenset(("gcd",)),
    "pathlib": frozenset(("Path",)),
    "typing": frozenset(("Any",)),
}
ALLOWED_FROM_VER = {
    "__future__": frozenset(("annotations",)),
    "contextlib": frozenset(("redirect_stdout",)),
    "counterfactual_harness": frozenset(("cli",)),
    "counterfactual_harness.selftest": frozenset(("run_self_test",)),
    "fractions": frozenset(("Fraction",)),
    "pathlib": frozenset(("Path",)),
    "typing": frozenset(("Any",)),
}
ALLOWED_MOD_ATTRS_GEN = {
    "hashlib": frozenset(("sha256",)),
    "itertools": frozenset(("combinations", "product")),
    "json": frozenset(("dumps",)),
    "sys": frozenset(("argv", "stdout")),
}
ALLOWED_MOD_ATTRS_VER = {
    "argparse": frozenset(("ArgumentParser",)),
    "ast": frozenset((
        "Assert", "Assign", "AsyncFor", "AsyncFunctionDef", "AsyncWith", "Attribute", "AugAssign",
        "BinOp", "Call", "ClassDef", "Compare", "Constant", "Delete", "DictComp", "Div",
        "ExceptHandler", "For", "FormattedValue", "FunctionDef", "GeneratorExp", "Global", "Import",
        "ImportFrom", "In", "Is", "IsNot", "Lambda", "ListComp", "Load", "Mod", "Module", "Name",
        "NamedExpr", "Nonlocal", "Pass", "Pow", "Raise", "SetComp", "Starred", "Store", "Subscript",
        "alias", "arg", "iter_child_nodes", "keyword", "parse", "walk",
    )),
    "copy": frozenset(("deepcopy",)),
    "counterfactual_harness": frozenset(("grade_verdict", "parse_strict_json")),
    "hashlib": frozenset(("sha256",)),
    "io": frozenset(("StringIO",)),
    "itertools": frozenset(("combinations", "combinations_with_replacement", "product")),
    "json": frozenset(("dumps", "loads")),
    "os": frozenset(("lstat", "path")),
    "re": frozenset(("findall", "fullmatch")),
    "stat": frozenset(("S_ISREG",)),
    "sys": frozenset(("argv", "dont_write_bytecode", "path", "stdout")),
}
ALLOWED_ATTRS_GEN = frozenset((
    "add", "append", "argv", "combinations", "denominator", "dumps", "encode", "get", "hexdigest",
    "index", "is_dir", "items", "joinpath", "numerator", "parent", "pop", "product", "resolve",
    "sha256", "stdout", "update", "values", "write", "write_bytes",
))
ALLOWED_ATTRS_VER = frozenset((
    "ArgumentParser", "Assert", "Assign", "AsyncFor", "AsyncFunctionDef", "AsyncWith", "Attribute",
    "AugAssign", "BinOp", "Call", "ClassDef", "Compare", "Constant", "Delete", "DictComp", "Div",
    "ExceptHandler", "For", "FormattedValue", "FunctionDef", "GeneratorExp", "Global", "Import",
    "ImportFrom", "In", "Is", "IsNot", "Lambda", "ListComp", "Load", "Mod", "Module", "Name",
    "NamedExpr", "Nonlocal", "Pass", "Pow", "Raise", "S_ISREG", "SetComp", "Starred", "Store", "StringIO",
    "Subscript", "__init__", "__name__", "add", "add_argument", "alias", "append", "arg", "args",
    "argv", "as_posix", "asname", "attr", "basename", "bases", "body", "combinations",
    "combinations_with_replacement", "count", "ctx", "decode", "decorator_list", "deepcopy",
    "defaults", "denominator", "dont_write_bytecode", "dumps", "elt", "emit_verdict", "encode",
    "endswith", "exc", "exists", "expanduser", "fault_test", "find", "findall", "format_spec",
    "fullmatch", "func", "generators", "get", "getvalue", "grade_verdict", "group", "hexdigest",
    "id", "ifs", "insert", "is_dir", "is_symlink", "items", "iter", "iter_child_nodes",
    "iterdir", "join", "joinpath", "key", "keys", "keyword", "keywords", "kind", "kw_defaults",
    "kwarg", "kwonlyargs", "level", "lineno", "loads", "lower", "lstat", "main", "message", "module", "name",
    "names", "numerator", "op", "open", "ops", "out_verdict", "parent", "parents", "parse", "parse_args",
    "parse_strict_json", "path", "pop", "posonlyargs", "product", "read_bytes", "relative_to",
    "replace", "resolve", "rglob", "samefile", "sha256", "split", "st_mode", "startswith", "stdout", "strip",
    "target", "targets", "unlink", "update", "value", "values", "vararg", "walk", "write",
))
ALLOWED_UNBOUND_GEN = frozenset((
    "Exception", "SystemExit", "__file__", "__name__", "all", "any", "bool", "dict", "divmod",
    "enumerate", "int", "len", "list", "min", "next", "range", "reversed", "set", "sorted", "str",
    "sum", "tuple", "zip",
))
ALLOWED_UNBOUND_VER = frozenset((
    "Exception", "OSError", "SyntaxError", "SystemExit", "UnicodeDecodeError", "ValueError", "__file__",
    "__name__", "abs", "all", "any", "bool", "dict", "divmod", "enumerate", "frozenset", "int",
    "isinstance", "len", "list", "max", "min", "next", "range", "set", "sorted", "str", "sum",
    "super", "tuple", "type", "zip",
))
ALL_PYTHON_BUILTINS = frozenset((
    "ArithmeticError", "AssertionError", "AttributeError", "BaseException",
    "BaseExceptionGroup", "BlockingIOError", "BrokenPipeError", "BufferError",
    "BytesWarning", "ChildProcessError", "ConnectionAbortedError",
    "ConnectionError", "ConnectionRefusedError", "ConnectionResetError",
    "DeprecationWarning", "EOFError", "Ellipsis", "EncodingWarning",
    "EnvironmentError", "Exception", "ExceptionGroup", "FileExistsError",
    "FileNotFoundError", "FloatingPointError", "FutureWarning", "GeneratorExit",
    "IOError", "ImportError", "ImportWarning", "IndentationError", "IndexError",
    "InterruptedError", "IsADirectoryError", "KeyError", "KeyboardInterrupt",
    "LookupError", "MemoryError", "ModuleNotFoundError", "NameError",
    "NotADirectoryError", "NotImplemented", "NotImplementedError", "OSError",
    "OverflowError", "PendingDeprecationWarning", "PermissionError",
    "ProcessLookupError", "PythonFinalizationError", "RecursionError",
    "ReferenceError", "ResourceWarning", "RuntimeError", "RuntimeWarning",
    "StopAsyncIteration", "StopIteration", "SyntaxError", "SyntaxWarning",
    "SystemError", "SystemExit", "TabError", "TimeoutError", "TypeError",
    "UnboundLocalError", "UnicodeDecodeError", "UnicodeEncodeError",
    "UnicodeError", "UnicodeTranslateError", "UnicodeWarning", "UserWarning",
    "ValueError", "Warning", "ZeroDivisionError", "_IncompleteInputError",
    "__build_class__", "__debug__", "__doc__", "__import__", "__loader__",
    "__name__", "__package__", "__spec__", "abs", "aiter", "all", "anext",
    "any", "ascii", "bin", "bool", "breakpoint", "bytearray", "bytes",
    "callable", "chr", "classmethod", "compile", "complex", "copyright",
    "credits", "delattr", "dict", "dir", "divmod", "enumerate", "eval", "exec",
    "exit", "filter", "float", "format", "frozenset", "getattr", "globals",
    "hasattr", "hash", "help", "hex", "id", "input", "int", "isinstance",
    "issubclass", "iter", "len", "license", "list", "locals", "map", "max",
    "memoryview", "min", "next", "object", "oct", "open", "ord", "pow", "print",
    "property", "quit", "range", "repr", "reversed", "round", "set", "setattr",
    "slice", "sorted", "staticmethod", "str", "sum", "super", "tuple", "type",
    "vars", "zip",
))
ALL_TRACKED_MODS = frozenset(ALLOWED_MOD_ATTRS_VER.keys())
BANNED_WORDS = frozenset(
    (
        "pow", "__builtins__", "__import__", "getattr", "setattr", "delattr", "eval", "exec",
        "compile", "globals", "locals", "vars", "modules", "literal_eval", "stat", "lstat",
        "st_mtime", "st_atime", "st_ctime", "float_info", "QUOTE_NONNUMERIC", "from_float",
        "find_spec", "module_from_spec", "float", "complex", "truediv", "itruediv",
        "__truediv__", "__rtruediv__", "__itruediv__", "__float__", "__complex__", "__pow__",
        "__rpow__", "__ipow__", "sqrt", "fromhex", "load", "JSONDecoder", "raw_decode",
        "scanstring", "getmtime", "getatime", "getctime", "getswitchinterval", "getloadavg",
        "__getattribute__", "__class__", "__mro__", "__bases__", "__code__", "__dict__", "__globals__", "__subclasses__",
    )
)
GUARDED_NAMES = ("_reject_json_float", "_reject_json_const", "VerificationError")
FORBIDDEN_BUILTINS_GEN = ALL_PYTHON_BUILTINS - ALLOWED_UNBOUND_GEN
FORBIDDEN_BUILTINS_VER = ALL_PYTHON_BUILTINS - ALLOWED_UNBOUND_VER


def _bound_names(node: Any) -> list:
    if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
        return [node.id]
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.arg):
        return [node.arg]
    if isinstance(node, ast.alias):
        return [node.asname or node.name]
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return list(node.names)
    if isinstance(node, ast.ExceptHandler) and node.name:
        return [node.name]
    return []


def _identifiers(node: Any) -> list:
    out = list(_bound_names(node))
    if isinstance(node, ast.Name):
        out.append(node.id)
    if isinstance(node, ast.Attribute):
        out.append(node.attr)
    if isinstance(node, ast.keyword) and node.arg:
        out.append(node.arg)
    if isinstance(node, ast.alias):
        out += node.name.split(".")
    if isinstance(node, ast.ImportFrom) and node.module:
        out += node.module.split(".")
    return out


def _collect_scope_bindings(stmts: list, module_level: bool) -> set:
    out = set()

    def walk_scope(nd: Any) -> None:
        if isinstance(nd, (ast.FunctionDef, ast.ClassDef)):
            out.add(nd.name)
            return
        if isinstance(nd, (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            return
        if isinstance(nd, ast.Import):
            for al in nd.names:
                out.add(al.asname or al.name.split(".", 1)[0])
            return
        if isinstance(nd, ast.ImportFrom):
            for al in nd.names:
                out.add(al.asname or al.name)
            return
        if module_level:
            return
        if isinstance(nd, ast.ExceptHandler) and nd.name is not None:
            out.add(nd.name)
        if type(nd).__name__ == "AnnAssign":
            if nd.value is not None:
                for x in ast.walk(nd.target):
                    if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load):
                        out.add(x.id)
            return
        if isinstance(nd, ast.Name) and not isinstance(nd.ctx, ast.Load):
            out.add(nd.id)
        for ch in ast.iter_child_nodes(nd):
            walk_scope(ch)

    for st in stmts:
        walk_scope(st)
    return out


def _check_lexical_scopes(mod_tree: Any, allowed_unbound: frozenset, profile: str) -> None:
    """Sequential lexical scope checker (no file-wide or forward-ref builtin leakage)."""

    def target_names(tg: Any) -> set:
        return {x.id for x in ast.walk(tg) if isinstance(x, ast.Name) and not isinstance(x.ctx, ast.Load)}

    def check_node(nd: Any, visible: frozenset) -> None:
        if isinstance(nd, ast.Module):
            mod_vis = set(visible) | _collect_scope_bindings(nd.body, True)
            for st in nd.body:
                cur = frozenset(mod_vis)
                if isinstance(st, ast.Assign):
                    check_node(st.value, cur)
                    for tg in st.targets:
                        check_node(tg, cur)
                        mod_vis = mod_vis | target_names(tg)
                elif type(st).__name__ == "AnnAssign":
                    require(st.value is not None, "AST_CLOSED_WORLD", f"bare AnnAssign in {profile}:{st.lineno}")
                    check_node(st.value, cur)
                    check_node(st.target, cur)
                    mod_vis = mod_vis | target_names(st.target)
                else:
                    check_node(st, cur)
            return
        if isinstance(nd, ast.FunctionDef):
            for d_nd in nd.args.defaults:
                check_node(d_nd, visible)
            for d_nd in nd.args.kw_defaults:
                if d_nd is not None:
                    check_node(d_nd, visible)
            params = {a.arg for a in list(nd.args.posonlyargs) + list(nd.args.args) + list(nd.args.kwonlyargs)}
            if nd.args.vararg is not None:
                params.add(nd.args.vararg.arg)
            if nd.args.kwarg is not None:
                params.add(nd.args.kwarg.arg)
            fn_vis = visible | params | _collect_scope_bindings(nd.body, False)
            for st in nd.body:
                check_node(st, fn_vis)
            return
        if isinstance(nd, ast.ClassDef):
            for b_nd in nd.bases:
                check_node(b_nd, visible)
            for kw in nd.keywords:
                check_node(kw.value, visible)
            cls_vis = visible | _collect_scope_bindings(nd.body, False)
            for st in nd.body:
                check_node(st, visible if isinstance(st, ast.FunctionDef) else cls_vis)
            return
        if isinstance(nd, ast.Lambda):
            for d_nd in nd.args.defaults:
                check_node(d_nd, visible)
            for d_nd in nd.args.kw_defaults:
                if d_nd is not None:
                    check_node(d_nd, visible)
            params = {a.arg for a in list(nd.args.posonlyargs) + list(nd.args.args) + list(nd.args.kwonlyargs)}
            if nd.args.vararg is not None:
                params.add(nd.args.vararg.arg)
            if nd.args.kwarg is not None:
                params.add(nd.args.kwarg.arg)
            check_node(nd.body, visible | params)
            return
        if isinstance(nd, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            cur = visible
            for idx, gen in enumerate(nd.generators):
                check_node(gen.iter, visible if idx == 0 else cur)
                t_names = {x.id for x in ast.walk(gen.target) if isinstance(x, ast.Name)}
                cur = cur | t_names
                for if_e in gen.ifs:
                    check_node(if_e, cur)
            if isinstance(nd, ast.DictComp):
                check_node(nd.key, cur)
                check_node(nd.value, cur)
            else:
                check_node(nd.elt, cur)
            return
        if isinstance(nd, ast.Name) and isinstance(nd.ctx, ast.Load):
            require(nd.id in visible or nd.id in allowed_unbound, "AST_CLOSED_WORLD",
                    f"unbound name {nd.id!r} in {profile}:{nd.lineno}")
            return
        for ch in ast.iter_child_nodes(nd):
            check_node(ch, visible)

    check_node(mod_tree, frozenset())


def guard_source(text: str, profile: str = "snippet") -> dict:
    """Closed-world AST guard refusing floats, division, powers, mod-ops, dynamic access and escapes."""
    require("\r" not in text, "AST_CRLF")
    require(profile in ("snippet", "generate_d1_witnesses.py", "verify_d1_splice_index.py"), "AST_CLOSED_WORLD", profile)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        raise VerificationError("AST_SYNTAX", "source does not parse") from None

    parent_map: dict = {}
    node_count = 0
    for par in ast.walk(tree):
        node_count += 1
        for ch in ast.iter_child_nodes(par):
            parent_map[ch] = par

    is_full = profile != "snippet"
    is_ver = profile == "verify_d1_splice_index.py"
    allowed_imp = ALLOWED_IMP_VER if is_ver else ALLOWED_IMP_GEN
    allowed_from = ALLOWED_FROM_VER if is_ver else ALLOWED_FROM_GEN
    allowed_mod_attrs = ALLOWED_MOD_ATTRS_VER if is_ver else ALLOWED_MOD_ATTRS_GEN
    allowed_attrs = ALLOWED_ATTRS_VER if is_ver else ALLOWED_ATTRS_GEN
    allowed_unbound = ALLOWED_UNBOUND_VER if is_ver else ALLOWED_UNBOUND_GEN
    forbidden_builtins = FORBIDDEN_BUILTINS_VER if is_ver else FORBIDDEN_BUILTINS_GEN

    def in_func(nd: Any, fname: str) -> bool:
        cur = parent_map.get(nd)
        while cur is not None:
            if isinstance(cur, ast.FunctionDef) and cur.name == fname:
                return True
            cur = parent_map.get(cur)
        return False

    uses_loads = False
    class_defs = 0
    ast_parse_calls = 0
    run_guard_calls = 0
    live_guard_calls = 0
    lstat_calls = 0
    for node in ast.walk(tree):
        require(not isinstance(node, ast.Assert), "AST_ASSERT")
        if isinstance(node, (ast.BinOp, ast.AugAssign)):
            tag = "AST_AUG_DIV_POW" if isinstance(node, ast.AugAssign) else "AST_DIV"
            require(not isinstance(node.op, ast.Div), tag)
            tag = "AST_AUG_DIV_POW" if isinstance(node, ast.AugAssign) else "AST_POW"
            require(not isinstance(node.op, ast.Pow), tag)
            require(not isinstance(node.op, ast.Mod), "AST_MOD", "mod operator forbidden; use imod")
        if isinstance(node, ast.Constant):
            require(type(node.value).__name__ not in ("float", "complex"), "FLOAT_FORBIDDEN")
            if is_full and type(node.value).__name__ in ("str", "bytes"):
                raw_b = node.value.encode("utf-8") if isinstance(node.value, str) else node.value
                if 37 in raw_b:
                    require(is_ver and (in_func(node, "fault_table") or in_func(node, "verify_r9_ast_regressions")),
                            "AST_CLOSED_WORLD", "percent literal forbidden")
        if isinstance(node, ast.FormattedValue):
            require(node.format_spec is None, "AST_CLOSED_WORLD", "f-string format_spec forbidden")
        if isinstance(node, ast.keyword):
            require(node.arg is not None, "AST_STAR_KWARGS")
            require(node.arg != "quoting", "AST_QUOTING")
        if isinstance(node, ast.Starred):
            require(False, "AST_STAR_KWARGS", "*args unpacking forbidden")
        if isinstance(node, ast.Import):
            for alias in node.names:
                require(alias.name in ALLOWED_PY_IMPORTS, "AST_IMPORT", alias.name)
                require(alias.name != "json" or alias.asname is None, "AST_IMPORT", "aliased json")
                if is_full:
                    require((alias.name, alias.asname) in allowed_imp, "AST_IMPORT", alias.name)
                    require(alias.asname not in forbidden_builtins, "AST_BANNED_NAME", str(alias.asname))
        if isinstance(node, ast.ImportFrom):
            require(node.module in ALLOWED_PY_FROM_MODULES and node.level == 0, "AST_IMPORT", str(node.module))
            require(all(a.name != "*" for a in node.names), "AST_IMPORT", "wildcard")
            if is_full:
                require(node.module in allowed_from, "AST_IMPORT", str(node.module))
                for alias in node.names:
                    require(alias.asname is None and alias.name in allowed_from[node.module],
                            "AST_IMPORT", f"{node.module}.{alias.name}")
        for word in _identifiers(node):
            # The file type is read in one place. Times and sizes stay out of reach.
            file_type = is_ver and word in ("stat", "lstat") and (
                isinstance(node, ast.alias) or in_func(node, "is_regular_file"))
            require(file_type or word not in BANNED_WORDS, "AST_BANNED_NAME", word)
        if isinstance(node, ast.Attribute):
            direct = isinstance(node.value, ast.Name) and node.value.id == "json"
            if direct:
                require(node.attr in ("loads", "dumps"), "AST_JSON_DECODER", node.attr)
            if node.attr == "loads":
                par = parent_map.get(node)
                require(direct and isinstance(par, ast.Call) and par.func is node,
                        "AST_JSON_DECODER", "loads must be called directly")
                if is_full:
                    require(is_ver, "AST_JSON_DECODER", "json.loads forbidden in generator")
                uses_loads = True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "loads":
            kw = {k.arg: k.value for k in node.keywords}
            require(
                len(node.args) == 1 and set(kw) - {"object_pairs_hook"} == {"parse_float", "parse_constant"},
                "AST_JSON_DECODER", "keywords",
            )
            for key, wanted in (("parse_float", "_reject_json_float"), ("parse_constant", "_reject_json_const")):
                require(isinstance(kw[key], ast.Name) and kw[key].id == wanted, "AST_JSON_DECODER", key)
        if isinstance(node, ast.Name) and node.id == "json":
            par = parent_map.get(node)
            require(isinstance(par, ast.Attribute) and par.value is node,
                    "AST_JSON_DECODER", "json must not be passed around")
        require("json" not in _bound_names(node) or isinstance(node, ast.alias),
                "AST_JSON_DECODER", "json rebound")

        if is_full:
            require(
                not isinstance(node, (ast.AsyncFunctionDef, ast.AsyncFor, ast.AsyncWith,
                                      ast.Global, ast.Nonlocal, ast.NamedExpr, ast.Delete))
                and type(node).__name__ not in ("Match", "TemplateStr", "Interpolation"),
                "AST_CLOSED_WORLD", type(node).__name__,
            )
            if type(node).__name__ == "AnnAssign":
                require(node.value is not None, "AST_CLOSED_WORLD", "bare AnnAssign forbidden")
            if isinstance(node, ast.ClassDef):
                class_defs += 1
                expected_cls = "VerificationError" if is_ver else "GenerateError"
                ok_cls = (
                    node in tree.body and node.name == expected_cls
                    and len(node.bases) == 1 and isinstance(node.bases[0], ast.Name)
                    and node.bases[0].id == "Exception"
                    and len(node.keywords) == 0 and len(node.decorator_list) == 0
                )
                if not is_ver:
                    ok_cls = ok_cls and len(node.body) == 1 and isinstance(node.body[0], ast.Pass)
                else:
                    ok_cls = (ok_cls and len(node.body) == 1
                              and isinstance(node.body[0], ast.FunctionDef) and node.body[0].name == "__init__")
                require(ok_cls, "AST_CLOSED_WORLD", "disallowed class def")
            if isinstance(node, ast.FunctionDef):
                require(len(node.decorator_list) == 0, "AST_CLOSED_WORLD", "decorator forbidden")
                require(node.args.vararg is None and node.args.kwarg is None,
                        "AST_STAR_KWARGS", "vararg/kwarg forbidden")
                require(node.name not in ALL_TRACKED_MODS and node.name not in forbidden_builtins,
                        "AST_CLOSED_WORLD", node.name)
                if is_ver and node in tree.body and node.name == "guard_source":
                    tree_writes = 0
                    for sub in ast.walk(node):
                        if isinstance(sub, ast.Subscript) and not isinstance(sub.ctx, ast.Load):
                            require(isinstance(sub.value, ast.Name) and sub.value.id == "parent_map"
                                    and isinstance(sub.ctx, ast.Store),
                                    "AST_CLOSED_WORLD", "subscript write in guard_source")
                        if isinstance(sub, ast.Name) and sub.id in ("text", "profile") and not isinstance(sub.ctx, ast.Load):
                            require(False, "AST_CLOSED_WORLD", "guard_source param rebound")
                        if isinstance(sub, ast.Name) and sub.id == "tree" and not isinstance(sub.ctx, ast.Load):
                            spar = parent_map.get(sub)
                            tree_writes += 1
                            require(
                                isinstance(sub.ctx, ast.Store) and isinstance(spar, ast.Assign)
                                and len(spar.targets) == 1 and spar.targets[0] is sub
                                and isinstance(spar.value, ast.Call)
                                and isinstance(spar.value.func, ast.Attribute)
                                and isinstance(spar.value.func.value, ast.Name)
                                and spar.value.func.value.id == "ast"
                                and spar.value.func.attr == "parse",
                                "AST_CLOSED_WORLD", "tampered tree = ast.parse(text)",
                            )
                        if isinstance(sub, ast.Name) and sub.id == "tree" and isinstance(sub.ctx, ast.Load):
                            tpar = parent_map.get(sub)
                            gtpar = parent_map.get(tpar) if tpar is not None else None
                            ok_t = (
                                (isinstance(tpar, ast.Call) and isinstance(tpar.func, ast.Attribute)
                                 and isinstance(tpar.func.value, ast.Name) and tpar.func.value.id == "ast"
                                 and tpar.func.attr == "walk" and len(tpar.args) == 1 and len(tpar.keywords) == 0
                                 and tpar.args[0] is sub
                                 and isinstance(gtpar, ast.For) and gtpar.iter is tpar)
                                or (isinstance(tpar, ast.Call) and isinstance(tpar.func, ast.Name)
                                    and tpar.func.id == "_check_lexical_scopes" and tpar.args[0] is sub)
                                or (isinstance(tpar, ast.Attribute) and tpar.value is sub and tpar.attr == "body"
                                    and ((isinstance(gtpar, ast.Compare) and len(gtpar.ops) == 1
                                          and isinstance(gtpar.ops[0], ast.In))
                                         or (isinstance(gtpar, ast.For) and gtpar.iter is tpar)))
                            )
                            require(ok_t, "AST_CLOSED_WORLD", "disallowed tree access in guard_source")
                    require(tree_writes == 1, "AST_CLOSED_WORLD", "tree write count")
            if isinstance(node, ast.Subscript) and not isinstance(node.ctx, ast.Load):
                require(not (isinstance(node.value, ast.Name) and node.value.id == "_LIVE_EVAL_COUNTERS")
                        or (is_ver and in_func(node, "count_live")),
                        "AST_CLOSED_WORLD", "live counters may only grow inside count_live")
            if isinstance(node, ast.Lambda):
                require(node.args.vararg is None and node.args.kwarg is None,
                        "AST_STAR_KWARGS", "lambda vararg/kwarg forbidden")
            if isinstance(node, ast.arg):
                require(node.arg not in ALL_TRACKED_MODS and node.arg not in forbidden_builtins,
                        "AST_CLOSED_WORLD", node.arg)
            if isinstance(node, ast.ExceptHandler) and node.name is not None:
                require(node.name not in ALL_TRACKED_MODS and node.name not in forbidden_builtins
                        and node.name not in GUARDED_NAMES, "AST_CLOSED_WORLD", node.name)
            if isinstance(node, ast.Name):
                require(node.id not in forbidden_builtins, "AST_BANNED_NAME", node.id)
                if not isinstance(node.ctx, ast.Load):
                    require(node.id not in ALL_TRACKED_MODS and node.id not in GUARDED_NAMES,
                            "AST_CLOSED_WORLD", node.id)
                if node.id == "str":
                    par = parent_map.get(node)
                    if isinstance(par, ast.Call) and par.func is node:
                        require(len(par.args) == 1 and len(par.keywords) == 0,
                                "AST_CLOSED_WORLD", "only 1-arg str(x) allowed")
                if node.id == "type":
                    par = parent_map.get(node)
                    require(is_ver and isinstance(par, ast.Call) and par.func is node
                            and len(par.args) == 1 and len(par.keywords) == 0,
                            "AST_CLOSED_WORLD", "only 1-arg type(x) allowed")
                    require(all(not (isinstance(x, ast.Name) and x.id == "type") for x in ast.walk(par.args[0])),
                            "AST_CLOSED_WORLD", "nested type() forbidden")
                    gpar = parent_map.get(par)
                    ok_type = (
                        (isinstance(gpar, ast.Compare) and len(gpar.ops) == 1
                         and isinstance(gpar.ops[0], (ast.Is, ast.IsNot)))
                        or (isinstance(gpar, ast.Attribute) and gpar.value is par and gpar.attr == "__name__")
                    )
                    require(ok_type, "AST_CLOSED_WORLD", "type(x) only in is/is not or .__name__")
                if node.id in ALL_TRACKED_MODS:
                    par = parent_map.get(node)
                    if node.id == "counterfactual_harness" and in_func(node, "load_harness"):
                        pass
                    else:
                        require(isinstance(node.ctx, ast.Load) and node.id in allowed_mod_attrs
                                and isinstance(par, ast.Attribute) and par.value is node
                                and par.attr in allowed_mod_attrs[node.id],
                                "AST_CLOSED_WORLD", f"module access {node.id}")
                        if node.id == "ast" and par.attr == "parse":
                            gpar = parent_map.get(par)
                            require(is_ver and isinstance(gpar, ast.Call) and gpar.func is par
                                    and len(gpar.args) == 1 and len(gpar.keywords) == 0
                                    and isinstance(gpar.args[0], ast.Name) and gpar.args[0].id == "text"
                                    and in_func(gpar, "guard_source"),
                                    "AST_CLOSED_WORLD", "disallowed ast.parse call")
                            ast_parse_calls += 1
                        if node.id == "os" and par.attr == "lstat":
                            gpar = parent_map.get(par)
                            mode = parent_map.get(gpar)
                            outer = parent_map.get(mode)
                            require(in_func(node, "is_regular_file") and isinstance(gpar, ast.Call) and gpar.func is par
                                    and len(gpar.args) == 1 and len(gpar.keywords) == 0
                                    and isinstance(mode, ast.Attribute) and mode.attr == "st_mode"
                                    and isinstance(outer, ast.Call) and isinstance(outer.func, ast.Attribute)
                                    and outer.func.attr == "S_ISREG",
                                    "AST_CLOSED_WORLD", "disallowed os.lstat call")
                            lstat_calls += 1
                        elif node.id == "os":
                            gpar = parent_map.get(par)
                            require(isinstance(gpar, ast.Attribute) and gpar.value is par
                                    and gpar.attr in ("basename", "expanduser", "samefile"),
                                    "AST_CLOSED_WORLD", "disallowed os.path attr")
                if is_ver and node.id == "guard_source" and isinstance(node.ctx, ast.Load):
                    par = parent_map.get(node)
                    if not (in_func(node, "fault_table") or in_func(node, "verify_r9_ast_regressions")):
                        require(
                            in_func(node, "run_guard") and isinstance(par, ast.Call) and par.func is node
                            and len(par.args) == 2 and len(par.keywords) == 0
                            and isinstance(par.args[0], ast.Call)
                            and isinstance(par.args[0].func, ast.Attribute)
                            and isinstance(par.args[0].func.value, ast.Name)
                            and par.args[0].func.value.id == "source"
                            and par.args[0].func.attr == "decode"
                            and isinstance(par.args[1], ast.Name) and par.args[1].id == "name",
                            "AST_CLOSED_WORLD", "tampered live guard_source call",
                        )
                        live_guard_calls += 1
                if is_ver and node.id == "run_guard" and isinstance(node.ctx, ast.Load):
                    par = parent_map.get(node)
                    require(isinstance(par, ast.Call) and par.func is node
                            and len(par.args) == 1 and len(par.keywords) == 0
                            and isinstance(par.args[0], ast.Name) and par.args[0].id == "ctx"
                            and (in_func(node, "verify_all") or in_func(node, "run_faults")),
                            "AST_CLOSED_WORLD", "tampered run_guard call")
                    run_guard_calls += 1
            if isinstance(node, ast.Attribute):
                require(node.attr in allowed_attrs, "AST_CLOSED_WORLD", f"disallowed attr .{node.attr}")
                if not isinstance(node.ctx, ast.Load):
                    apar = parent_map.get(node)
                    ok_w = (
                        is_ver and isinstance(node.ctx, ast.Store) and isinstance(apar, ast.Assign)
                        and len(apar.targets) == 1 and apar.targets[0] is node
                        and (
                            (apar in tree.body and isinstance(node.value, ast.Name)
                             and node.value.id == "sys" and node.attr == "dont_write_bytecode"
                             and isinstance(apar.value, ast.Constant) and apar.value.value is True)
                            or (in_func(node, "__init__") and isinstance(node.value, ast.Name)
                                and node.value.id == "self" and node.attr in ("kind", "message"))
                        )
                    )
                    require(ok_w, "AST_CLOSED_WORLD", f"attribute write .{node.attr} forbidden")
                if node.attr == "decode":
                    par = parent_map.get(node)
                    require(isinstance(par, ast.Call) and par.func is node
                            and len(par.args) == 1 and len(par.keywords) == 0
                            and isinstance(par.args[0], ast.Constant) and par.args[0].value == "utf-8",
                            "AST_CLOSED_WORLD", "only .decode('utf-8') allowed")
                if node.attr in ("open", "unlink"):
                    par = parent_map.get(node)
                    require(in_func(node, "write_outside") and isinstance(par, ast.Call) and par.func is node
                            and len(par.keywords) == 0
                            and ((node.attr == "unlink" and len(par.args) == 0)
                                 or (len(par.args) == 1 and isinstance(par.args[0], ast.Constant)
                                     and par.args[0].value == "xb")),
                            "AST_CLOSED_WORLD", "only exclusive creation in write_outside allowed")
                if node.attr == "insert":
                    require(is_ver and in_func(node, "load_harness")
                            and isinstance(node.value, ast.Attribute)
                            and isinstance(node.value.value, ast.Name) and node.value.value.id == "sys"
                            and node.value.attr == "path",
                            "AST_CLOSED_WORLD", "only sys.path.insert in load_harness allowed")
                if node.attr == "parse_strict_json":
                    par = parent_map.get(node)
                    ekws = [kw for kw in par.keywords if kw.arg == "exact"] if isinstance(par, ast.Call) else []
                    require(is_ver and isinstance(par, ast.Call) and par.func is node
                            and len(ekws) == 1 and isinstance(ekws[0].value, ast.Constant)
                            and ekws[0].value.value is True,
                            "AST_CLOSED_WORLD", "parse_strict_json must pass exact=True")
                if node.attr == "body":
                    par = parent_map.get(node)
                    ok_body = (
                        (isinstance(par, ast.Compare) and len(par.ops) == 1 and isinstance(par.ops[0], ast.In))
                        or (isinstance(par, ast.For) and par.iter is node)
                        or (isinstance(par, ast.Call) and isinstance(par.func, ast.Name)
                            and par.func.id in ("len", "_collect_scope_bindings", "check_node"))
                        or (isinstance(par, ast.Subscript) and isinstance(par.ctx, ast.Load))
                    )
                    require(ok_body, "AST_CLOSED_WORLD", "disallowed .body access")

    if uses_loads:
        for name in GUARDED_NAMES:
            top = []
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name:
                    top.append(n)
            bindings = 0
            for n in ast.walk(tree):
                bindings += _bound_names(n).count(name)
            require(len(top) == 1 and bindings == 1, "AST_REJECT_REBIND", name)
            require(not top[0].decorator_list, "AST_REJECT_REBIND", name)
            if name != "VerificationError":
                require(
                    isinstance(top[0], ast.FunctionDef) and len(top[0].body) == 1
                    and isinstance(top[0].body[0], ast.Raise)
                    and isinstance(top[0].body[0].exc, ast.Call)
                    and isinstance(top[0].body[0].exc.func, ast.Name)
                    and top[0].body[0].exc.func.id == "VerificationError",
                    "AST_REJECT_REBIND", name,
                )
    if is_full:
        _check_lexical_scopes(tree, allowed_unbound, profile)
        require(class_defs == 1, "AST_CLOSED_WORLD", "class def count")
        if is_ver:
            require(ast_parse_calls == 1 and live_guard_calls == 1 and run_guard_calls == 2 and lstat_calls == 1,
                    "AST_CLOSED_WORLD", "verifier guard call counts")
        else:
            require(ast_parse_calls == 0 and not uses_loads, "AST_CLOSED_WORLD", "verifier-only call in generator")
    return {"nodes": node_count, "json_loads_used": uses_loads}


def host_needles() -> list:
    slash = "\x2f"
    needles = [slash + "Us" + "ers" + slash, slash + "ho" + "me" + slash]
    home = os.path.basename(os.path.expanduser("~"))
    if len(home) > 3 and home not in ("root", "runner"):
        needles.append(home)
    return needles


def label_needles() -> list:
    """Names of tools, models and planning files that have no place in a public bundle."""
    return ["tand" + "em", "cod" + "ex", "op" + "us-", "clau" + "de-", "gp" + "t-", "route" + "_green",
            "route" + "_amber", "route" + "_red", "task" + "_spec", "10_break" + "throughs", "09_front" + "ier"]


def check_text_hygiene(raw: Any, prose: bool) -> None:
    require(b"\r" not in raw, "HYGIENE_CRLF")
    require(raw == b"" or raw.endswith(b"\n"), "HYGIENE_NO_LF")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise VerificationError("HYGIENE_UTF8", "not UTF-8") from None
    require(all(n not in text for n in host_needles()), "HYGIENE_HOST_PATH")
    lowered = text.lower()
    require(all(n not in lowered for n in label_needles()), "HYGIENE_INTERNAL_LABEL")
    require(not prose or "\u2014" not in text, "HYGIENE_EM_DASH")


# -------------------------------------------------------------------- inventory

GENERATED = (
    "d1_antipodal_hosts.json", "d1_certified_hosts.json", "d1_corridor_routing.json",
    "d1_negative_controls.json", "d1_rank_two_velocities.json", "d1_single_anchor_hosts.json",
    "d1_two_anchor_hosts.json",
)
DATA_JSON = GENERATED + ("d1_ant_router_log.json", "d1_verdict.json")
RECEIPT_NAME = "d1_lean_axioms_receipt.txt"
SRC_FILES = ("generate_d1_witnesses.py", "verify_d1_splice_index.py")
PINNED_VENDOR_SHA256 = {
    "LICENSE": "08170992e0525ef66b8f9135cc81427ca0b667ef0ebb0f5ed34f40c31a36baf8",
    "__init__.py": "2595cdbd941fa1d191ee408e3d1a85e3c1916f6dc08dd6f894b22b9a0621dbb1",
    "__main__.py": "02b98e10eb345412a62def3e9b692e7f9a5f7079005effec5a3db986ec359e80",
    "atif.py": "1ed7386066b97f5e9137e5a5c0bb073a75501dd6a8e3e35ef787303735bf64b0",
    "cli.py": "7facbedfaaf050adfc26129c6268b046e8e275eca8d79ec8a1de047b70eaed5d",
    "core.py": "4180e2d0267758d22a83051a373b785301ee77bf2fc3257d3facc8a05e45cb8a",
    "gates.py": "d80f751180467fa43bb89ee1080bf32c1f3198518365894905f0d67e28bf011d",
    "perturb.py": "ea345c7cc5b16719ea3a7470338837628a5e7f47f495127bb8523c63ec1d3604",
    "prereq_dag.py": "af7e21443e2cc61d67271412d86a58e415d3f4695e84e37a929a6b27444b5bcd",
    "py.typed": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    "sandbox.py": "20872ac1261791eaa412466b9e80b46da4608bf46b1d1c4f946d568a43f1fbfb",
    "selftest.py": "b8ed24f13f413e733971c776adba28dffe84902250488cf65973af8bf7f5b18a",
}
TOP_FILES = ("README.md", "THEOREM_AND_PROOFS.md", "r4.sh")
LEAN_MODULES = (
    "AntipodalSpectrum", "Basic", "BiasedWitness", "Certificate", "CertificateSound", "CorridorLaw", "Defs",
    "EdgeLemmas", "IndependentAnchors", "NegativeControls", "PlanarTrees", "PlanarWitnesses", "SingleAnchor",
    "Trichotomy", "TripleTree",
)
LEAN_FILES = tuple(
    ["CheckSignatures.lean", "SpliceIndexSpectrum.lean"]
    + ["SpliceIndexSpectrum/" + n + ".lean" for n in LEAN_MODULES]
    + ["VerifyAxioms.lean", "lake-manifest.json", "lakefile.toml", "lean-toolchain"]
)
VERDICT_NAME = "data/d1_verdict.json"


def expected_inventory() -> list:
    """Every file of the bundle except SHA256SUMS itself."""
    out = list(TOP_FILES)
    out += ["data/" + n for n in DATA_JSON + (RECEIPT_NAME,)]
    out += ["lean/" + n for n in LEAN_FILES]
    out += ["src/" + n for n in SRC_FILES]
    out += ["vendor/counterfactual_harness/" + n for n in PINNED_VENDOR_SHA256]
    return sorted(out)


def is_regular_file(path: Path) -> bool:
    """One lstat call. It follows no link and opens nothing, so a pipe cannot block it."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def need_regular(path: Path) -> Path:
    require(not path.is_symlink(), "INVENTORY_SYMLINK", path.name)
    require(is_regular_file(path), "INVENTORY_NOT_REGULAR", path.name + " is not a regular file")
    return path


def read_regular(path: Path) -> Any:
    """Every read of a bundle file goes through here."""
    return need_regular(path).read_bytes()


def walk_bundle(root: Path) -> tuple:
    """Names of all files and folders. Links, pipes, sockets and devices are refused before any read."""
    lake = root.joinpath("lean", ".lake")
    require(not lake.exists() and not lake.is_symlink(), "INVENTORY_BUILD_DIR", "remove lean/.lake first")
    files = []
    folders = []
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_dir() and not path.is_symlink():
            folders.append(name)
        else:
            need_regular(path)
            files.append(name)
    return sorted(files), sorted(folders)


def check_inputs(root: Path, names: list) -> None:
    """A missing or blank input is reported before anything is parsed."""
    for name in names:
        path = root.joinpath(name)
        require(is_regular_file(path), NO_INPUT, name + " is missing")
        require(read_regular(path).strip() != b"", NO_INPUT, name + " is empty")


def validate_folders(folders: list) -> dict:
    implied = {p.as_posix() for name in expected_inventory() for p in Path(name).parents} - {"."}
    require(folders == sorted(implied), "INVENTORY_DIR", "directory set differs")
    return {"folders": len(folders)}


def validate_inventory(found: list) -> dict:
    for name in found:
        base = name.split("/")[-1]
        require(re.fullmatch(r"test_.*\.(py|sh)", base) is None, "INVENTORY_TEST_NAME", name)
    require(found == expected_inventory(), "INVENTORY_MISMATCH", "file set differs")
    return {"files": len(found)}


def validate_manifest(raw: Any, blobs: dict) -> dict:
    """SHA256SUMS lists every other file once, in byte order, with its true digest."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise VerificationError("MANIFEST_UTF8", "SHA256SUMS is not UTF-8") from None
    require("\r" not in text and text.endswith("\n"), "MANIFEST_LINE_END")
    listed = []
    for line in text[:-1].split("\n"):
        require(re.fullmatch("[0-9a-f]{64}  [A-Za-z0-9_][A-Za-z0-9_./-]*", line) is not None, "MANIFEST_LINE")
        listed.append((line[66:], line[:64]))
    require([name for name, _ in listed] == sorted(blobs), "MANIFEST_FILE_SET", "listed files differ")
    for name, digest in listed:
        require(sha(blobs[name]) == digest, "MANIFEST_DIGEST", name)
    return {"files": len(listed)}


def validate_vendor(blobs: dict) -> dict:
    require(sorted(blobs) == sorted(PINNED_VENDOR_SHA256), "VENDOR_FILE_SET")
    for name in sorted(blobs):
        require(sha(blobs[name]) == PINNED_VENDOR_SHA256[name], "VENDOR_DIGEST", name)
    return {"files": len(blobs), "all_digests_match": True}


ROUTER_SCOPE = "Splice-index spectrum of exact zero-drift ReLU edits"


def validate_router(obj: Any) -> dict:
    """Four public provenance fields and nothing else."""
    need_keys(obj, {"clean_room", "schema", "scope", "task_sha256"}, "ROUTER_SCHEMA")
    require(exact_typed_eq(obj["schema"], "d1.provenance.v1"), "ROUTER_SCHEMA")
    require(obj["clean_room"] is True, "ROUTER_CLEAN_ROOM")
    require(exact_typed_eq(obj["scope"], ROUTER_SCOPE), "ROUTER_SCOPE")
    require(obj["task_sha256"] == "90ff4124ed004d7f6a55df62ee7188aa4cb3c933ae920a5a56f511a6dae947ab",
            "ROUTER_TASK_DIGEST")
    return dict(obj)


# ------------------------------------------------------------- documents and Lean

DOCUMENT_PINS = {"README.md": README_SHA256, "THEOREM_AND_PROOFS.md": THEOREM_SHA256}
# Wrong titles that have circulated for arXiv 2201.02763. The right one must be present.
CITED_TITLE = "Functional Degrees And Arithmetic Applications, I: The Set Of Functional Degrees"
WRONG_TITLE = "functional degrees of relu"


def validate_citation(text: str) -> dict:
    require(WRONG_TITLE not in text.lower(), "DOC_WRONG_TITLE")
    require("2201.02763" in text and CITED_TITLE in text, "DOC_CITATION")
    return {"cited": "2201.02763"}


def validate_document(name: str, raw: Any) -> dict:
    require(sha(raw) == DOCUMENT_PINS[name], "DOC_PIN", name + " differs from the pinned bytes")
    return {"sha256": sha(raw)}


ALLOWED_AXIOMS = frozenset(("propext", "Quot.sound"))
FORBIDDEN_AXIOM_WORDS = ("Classical.choice", "sorryAx", "ofReduceBool", "trustCompiler")
RECEIPT_LINES = 444


def validate_receipt_text(text: str) -> dict:
    require("\r" not in text and text.endswith("\n"), "RECEIPT_LINE_END")
    for word in FORBIDDEN_AXIOM_WORDS:
        require(word not in text, "RECEIPT_FORBIDDEN_AXIOM", word)
    names = []
    used = set()
    free = 0
    for line in text[:-1].split("\n"):
        found = re.fullmatch(r"'([^' ]+'?)' (depends on axioms: \[([^\[\]]+)\]|does not depend on any axioms)", line)
        require(found is not None, "RECEIPT_LINE_FORMAT", line[:60])
        names.append(found.group(1))
        if found.group(3) is None:
            free += 1
            continue
        axioms = found.group(3).split(", ")
        require(all(a in ALLOWED_AXIOMS for a in axioms), "RECEIPT_AXIOM_SET", line[:60])
        used.update(axioms)
    require(len(set(names)) == len(names), "RECEIPT_DUPLICATE_NAME")
    require(len(names) == RECEIPT_LINES, "RECEIPT_COUNT")
    return {"declarations": len(names), "axiom_free": free, "axioms_used": sorted(used)}


def validate_receipt_pin(raw: Any) -> dict:
    require(sha(raw) == LEAN_RECEIPT_SHA256, "RECEIPT_PIN", "receipt differs from the pinned bytes")
    return {"sha256": sha(raw)}


def receipt_names(text: str) -> list:
    """Declaration names in the order in which the receipt lists them."""
    return re.findall(r"(?m)^'([^ ]+)' (?:depends|does)", text)


LEAN_BANNED = frozenset((
    "sorry", "sorryAx", "admit", "axiom", "Classical", "choice", "native_decide", "ofReduceBool", "unsafe",
    "partial", "opaque", "implemented_by", "implementedBy", "extern", "Float", "set_option", "macro",
    "macro_rules", "elab", "elab_rules", "syntax", "notation", "run_cmd", "initialize", "csimp", "simproc",
    "include_str", "Lean", "Mathlib", "Std", "Batteries",
))
LAKE_CONFIG = (
    'name = "splice_index_spectrum"', 'version = "0.1.0"', 'defaultTargets = ["SpliceIndexSpectrum"]',
    "[leanOptions]", "autoImplicit = false", "warningAsError = true",
    "[[lean_lib]]", 'name = "SpliceIndexSpectrum"',
    "[[lean_lib]]", 'name = "Audit"', 'roots = ["CheckSignatures", "VerifyAxioms"]',
)


def strip_lean_comments(text: str) -> str:
    """Remove line comments and nested block comments."""
    out = []
    i = depth = 0
    while i < len(text):
        two = text[i:i + 2]
        if two == "/-":
            depth += 1
            i += 2
        elif depth and two == "-/":
            depth -= 1
            i += 2
        elif depth:
            i += 1
        elif two == "--":
            while i < len(text) and text[i] != "\n":
                i += 1
        else:
            out.append(text[i])
            i += 1
    require(depth == 0, "LEAN_COMMENT", "unterminated comment")
    return "".join(out)


def strip_toml_comment(line: str) -> str:
    """Drop a comment, which starts at a hash outside double quotes."""
    quoted = False
    for i, c in enumerate(line):
        if c == '"':
            quoted = not quoted
        elif c == "#" and not quoted:
            return line[:i].strip()
    return line.strip()


def validate_lake_config(raw: Any) -> dict:
    lines = [strip_toml_comment(line) for line in raw.decode("utf-8").split("\n")]
    lines = [line for line in lines if line]
    require(lines.count("autoImplicit = false") == 1, "LEAN_AUTO_IMPLICIT", "autoImplicit must be false")
    require(lines.count("warningAsError = true") == 1, "LEAN_WARNINGS", "warnings must be errors")
    require(lines == list(LAKE_CONFIG), "LEAN_CONFIG", "lakefile.toml differs")
    return {"auto_implicit": False, "warnings_are_errors": True}


def validate_lean_source(name: str, raw: Any, order: list) -> dict:
    """One library file, the umbrella file or VerifyAxioms.lean."""
    require(b"\r" not in raw, "LEAN_CRLF", name)
    code = strip_lean_comments(raw.decode("utf-8"))
    require("\u00ab" not in code and "\u00bb" not in code, "LEAN_QUOTED_NAME", name)
    for word in re.findall(r"[\w.]+", code):
        require(word.split(".")[0] not in LEAN_BANNED, "LEAN_BANNED_TOKEN", name + ": " + word)
    require('"' not in code and "#eval" not in code and "#exit" not in code, "LEAN_BANNED_TOKEN", name)
    lines = [line.strip() for line in code.split("\n") if line.strip()]
    imports = [line for line in lines if line.startswith("import")]
    rest = [line for line in lines if not line.startswith("import")]
    library = ["import SpliceIndexSpectrum." + n for n in LEAN_MODULES]
    if name == "VerifyAxioms.lean":
        require(imports == ["import SpliceIndexSpectrum"], "LEAN_IMPORT", name)
        require(rest == ["#print axioms " + n for n in order], "LEAN_AXIOM_ORDER",
                "VerifyAxioms.lean and the receipt list different names or another order")
    elif name == "SpliceIndexSpectrum.lean":
        require(sorted(imports) == library and not rest, "LEAN_IMPORT", name)
    else:
        require(all(line in library + ["import Init"] for line in imports), "LEAN_IMPORT", name)
    return {"imports": len(imports)}


def validate_audit_imports(raw: Any) -> dict:
    code = strip_lean_comments(raw.decode("utf-8"))
    require("\u00ab" not in code and "\u00bb" not in code, "LEAN_QUOTED_NAME", "CheckSignatures.lean")
    imports = [line.strip() for line in code.split("\n") if line.strip().startswith("import")]
    require(imports == ["import Lean", "import SpliceIndexSpectrum"], "LEAN_IMPORT", "CheckSignatures.lean")
    require('IO.FS.readFile "VerifyAxioms.lean"' in code, "LEAN_AUDIT_TARGETS")
    return {"imports": 2}


def lean_tree_digest(blobs: dict) -> str:
    return sha("".join(sha(blobs[n]) + "  " + n + "\n" for n in sorted(blobs)).encode("ascii"))


def validate_lean_tree(blobs: dict) -> dict:
    """Pinned digest of all Lean files, so a new SHA256SUMS cannot hide an edit."""
    require(lean_tree_digest(blobs) == LEAN_TREE_SHA256, "LEAN_TREE_PIN", "a Lean file differs from the pinned bytes")
    return {"sha256": LEAN_TREE_SHA256}


def validate_lean_files(names: list) -> dict:
    require(sorted(names) == sorted(LEAN_FILES), "LEAN_FILE_SET", "Lean files differ")
    return {"files": len(names)}


def validate_lean(blobs: dict, order: list) -> dict:
    """The Lean side of the bundle, read as text. The proofs themselves are checked by Lean."""
    validate_lean_files(list(blobs))
    for name in LEAN_FILES:
        if name.endswith(".lean") and name != "CheckSignatures.lean":
            validate_lean_source(name, blobs[name], order)
    validate_audit_imports(blobs["CheckSignatures.lean"])
    out: dict = {"modules": len(LEAN_MODULES), "public_declarations": len(order)}
    out.update(validate_lake_config(blobs["lakefile.toml"]))
    require(blobs["lean-toolchain"] == b"leanprover/lean4:v4.36.0\n", "LEAN_TOOLCHAIN")
    require(exact_typed_eq(parse_json(blobs["lake-manifest.json"])["packages"], []), "LEAN_PACKAGES")
    out["tree"] = validate_lean_tree(blobs)
    return out


def lean_matrix(code: str, owner: str, field: str) -> list:
    """The integer matrix written in a Lean definition, or in one field of a structure literal."""
    start = code.find("def " + owner + " ")
    require(start >= 0, "LEAN_MATRIX", owner)
    body = code[start:]
    body = body[body.find(field + " := [" if field else ":= ["):]
    body = body[body.find("["):body.find("]]") + 2]
    require(re.fullmatch(r"\[(\s*\[[-0-9, ]+\],?)+\]", body) is not None, "LEAN_MATRIX", owner)
    return [[int(x) for x in re.findall(r"-?[0-9]+", row)] for row in re.findall(r"\[([-0-9, ]+)\]", body)]


# --------------------------------------------------------------- one hidden layer
#
# A host is a dictionary with anchors, W and C. An edit is a matrix of the shape of W.

_LIVE_EVAL_COUNTERS: dict = {"layer": 0, "decoy": 0, "arm": 0}


def count_live(name: str) -> None:
    _LIVE_EVAL_COUNTERS[name] = _LIVE_EVAL_COUNTERS[name] + 1


def live_count(name: str) -> int:
    return _LIVE_EVAL_COUNTERS[name]


def relu(x: Any) -> Any:
    return x if x > 0 else 0


def dot(u: Any, v: Any) -> Any:
    return sum(a * b for a, b in zip(u, v) if a and b)


def plus(edits: list, like: list) -> list:
    """Sum of a list of edits. The empty sum is the zero matrix of the given shape."""
    out = [[0 for _ in row] for row in like]
    for e in edits:
        out = [[a + b for a, b in zip(p, q)] for p, q in zip(out, e)]
    return out


def times(k: Any, m: list) -> list:
    return [[k * x for x in row] for row in m]


def layer(host: dict, edit: list) -> list:
    """Activation of every hidden row at every anchor."""
    count_live("layer")
    return [[relu(dot(w, a) + dot(e, a)) for a in host["anchors"]] for w, e in zip(host["W"], edit)]


def drift(host: dict, edit: list) -> list:
    """Output change, one row per output and one column per anchor."""
    now, before = layer(host, edit), layer(host, plus([], host["W"]))
    change = [[x - y for x, y in zip(p, q)] for p, q in zip(now, before)]
    size = len(host["anchors"])
    return [[sum(c * change[r][a] for r, c in enumerate(row) if c) for a in range(size)] for row in host["C"]]


def is_safe(host: dict, edit: list) -> bool:
    return not any(any(row) for row in drift(host, edit))


def rank(rows: list) -> int:
    """Exact rank by fraction-free elimination."""
    rows = [list(r) for r in rows if any(r)]
    out = 0
    while rows:
        pivot = rows.pop()
        j = next(i for i, x in enumerate(pivot) if x)
        out += 1
        rows = [[pivot[j] * x - r[j] * y for x, y in zip(r, pivot)] for r in rows]
        rows = [r for r in rows if any(r)]
    return out


def is_minimal_failure(host: dict, edits: list) -> bool:
    """The whole family changes an output and no proper subfamily does."""
    n = len(edits)
    for size in range(n):
        for chosen in itertools.combinations(edits, size):
            if not is_safe(host, plus(list(chosen), host["W"])):
                return False
    return not is_safe(host, plus(edits, host["W"]))


def path_facts(host: dict) -> dict:
    """Facts about 0, 1, 2, ... copies of the listed edit. `first_unsafe` is searched, not assumed."""
    top = host["N"] + 3
    first = next((t for t in range(top) if not is_safe(host, times(t, host["D"]))), None)
    columns = all(any(row[r] for row in host["C"]) for r in range(len(host["W"])))
    return {"first_unsafe": first, "edit_rank": rank(host["D"]), "no_zero_column": columns,
            "no_zero_row": all(any(row) for row in host["C"])}


# ------------------------------------------------------------ certificate checker


def is_relation(anchors: list, w: list) -> bool:
    return all(sum(c * a[i] for c, a in zip(w, anchors)) == 0 for i in range(len(anchors[0])))


def fact_is_valid(host: dict, w: list, zero: frozenset, positive: frozenset, r: int) -> bool:
    """Either every negative weight sits on a zero activation, or w is a linear relation between the
    anchors with one negative weight, or with all negative weights on positive activations."""
    negative = [a for a, c in enumerate(w) if c < 0]
    if all((r, a) in zero for a in negative):
        return True
    return is_relation(host["anchors"], w) and (
        len(negative) == 1 or all((r, a) in positive for a in negative))


def activation_forms(host: dict) -> list:
    """Each activation, times the pivot of its readout row, as a form in the free activations."""
    k, size = host["free_rows"], len(host["anchors"])
    base = layer(host, plus([], host["W"]))
    out = []
    for r in range(len(host["W"])):
        forms = []
        for a in range(size):
            form = [0] * (k * size + 1)
            if r < k:
                form[r * size + a] = 1
            else:
                row = host["C"][r - k]
                for s in range(k):
                    form[s * size + a] = -row[s]
                form[k * size] = sum(c * base[s][a] for s, c in enumerate(row) if c)
            forms.append(form)
        out.append(forms)
    return out


def add_facts(ctx: dict, facts: Any, zero: frozenset, positive: frozenset) -> list:
    host, forms = ctx["host"], ctx["forms"]
    total = [0] * ctx["width"]
    require(type(facts) is list, "CERT_SCHEMA")
    for fact in facts:
        require(type(fact) is list and len(fact) == 3 and all(is_int(x) for x in fact), "CERT_SCHEMA")
        m, r, wi = fact
        require(m > 0, "CERT_MULTIPLIER", "multipliers must be positive")
        require(0 <= r < len(forms) and 0 <= wi < len(host["weights"]), "CERT_SCHEMA")
        w = host["weights"][wi]
        require(fact_is_valid(host, w, zero, positive, r), "CERT_FACT", f"row {r} weight {wi}")
        for a, c in enumerate(w):
            if c:
                total = [x + m * c * y for x, y in zip(total, forms[r][a])]
    return total


def check_bound(ctx: dict, proof: Any, unknown: int, sign: int, value: int,
                zero: frozenset, positive: frozenset) -> None:
    """The facts prove sign * (unknown - value) >= 0."""
    require(type(proof) is list and len(proof) == 2 and is_int(proof[0]) and proof[0] > 0, "CERT_SCHEMA")
    total = add_facts(ctx, proof[1], zero, positive)
    total[unknown] -= proof[0] * sign
    total[-1] += proof[0] * sign * value
    require(all(x <= 0 for x in total), "CERT_BOUND", f"unknown {unknown}")


def check_tree(ctx: dict, node: Any, zero: frozenset, positive: frozenset) -> dict:
    """Walk one node of the exclusion tree. Returns the number of leaves of each kind."""
    host = ctx["host"]
    size, k, levels = len(host["anchors"]), host["free_rows"], ctx["levels"]
    require(type(node) is list and len(node) >= 2, "CERT_SCHEMA")
    kind = node[0]
    if kind == "split":
        require(len(node) == 5 and is_int(node[1]) and is_int(node[2]), "CERT_SCHEMA")
        r, a = node[1], node[2]
        require(0 <= r < len(host["W"]) and 0 <= a < size, "CERT_SCHEMA")
        left = check_tree(ctx, node[3], zero | {(r, a)}, positive)
        right = check_tree(ctx, node[4], zero, positive | {(r, a)})
        return {"dead": left["dead"] + right["dead"], "clash": left["clash"] + right["clash"],
                "safe_paths": left["safe_paths"] + right["safe_paths"]}
    if kind == "dead":
        require(len(node) == 2, "CERT_SCHEMA")
        total = add_facts(ctx, node[1], zero, positive)
        require(all(x <= 0 for x in total) and total[-1] < 0, "CERT_DEAD", "no contradiction")
        return {"dead": 1, "clash": 0, "safe_paths": []}
    if kind == "clash":
        # A relation with no positive weight whose negative weights all sit on positive activations.
        require(len(node) == 3 and is_int(node[1]) and is_int(node[2]), "CERT_SCHEMA")
        require(0 <= node[2] < len(host["weights"]), "CERT_SCHEMA")
        w = host["weights"][node[2]]
        negative = [a for a, c in enumerate(w) if c < 0]
        require(bool(negative) and all(c <= 0 for c in w) and is_relation(host["anchors"], w)
                and all((node[1], a) in positive for a in negative), "CERT_CLASH")
        return {"dead": 0, "clash": 1, "safe_paths": []}
    require(kind == "solved" and len(node) == 3 and is_int(node[1]) and type(node[2]) is list, "CERT_SCHEMA")
    t, proofs = node[1], node[2]
    require(0 <= t <= host["N"], "CERT_TAG")
    if t > 0:
        require(len(proofs) == 2, "CERT_SCHEMA")
        r, a = host["tag"]
        check_bound(ctx, proofs[0], r * size + a, 1, levels[t][r][a], zero, positive)
        check_bound(ctx, proofs[1], r * size + a, -1, levels[t][r][a], zero, positive)
    else:
        require(len(proofs) == 2 * k * size, "CERT_SCHEMA")
        for u in range(k * size):
            r, a = divmod(u, size)
            check_bound(ctx, proofs[2 * u], u, 1, levels[0][r][a], zero, positive)
            check_bound(ctx, proofs[2 * u + 1], u, -1, levels[0][r][a], zero, positive)
    return {"dead": 0, "clash": 0, "safe_paths": [t]}


def check_certificate(host: dict) -> dict:
    """Exact upper bound on the index against all real edits.

    The tag is a fixed positive preactivation. The tree shows that a safe edit has tag 0, 1, ..., N
    and that tag 0 leaves every activation alone. The positive anchors of each row span, so tag 0
    also leaves every preactivation alone. Tags add, so N + 1 checks are enough."""
    n, m, k, size = len(host["W"]), len(host["C"]), host["free_rows"], len(host["anchors"])
    require(is_int(k) and 0 < k < n and n == k + m, "CERT_SHAPE")
    for j, row in enumerate(host["C"]):
        require(row[k + j] > 0 and all(x == 0 for i, x in enumerate(row[k:]) if i != j), "CERT_PIVOT")
    levels = [layer(host, times(t, host["D"])) for t in range(host["N"] + 2)]
    r, a = host["tag"]
    require(is_int(r) and is_int(a) and 0 <= r < k and 0 <= a < size, "CERT_SCHEMA")
    step = dot(host["D"][r], host["anchors"][a])
    require(step > 0 and all(levels[t][r][a] == levels[0][r][a] + t * step and levels[t][r][a] > 0
                             for t in range(host["N"] + 1)), "CERT_TAG")
    full = rank(host["anchors"])
    for row in levels[0]:
        require(rank([p for p, x in zip(host["anchors"], row) if x > 0]) == full, "CERT_SPAN")
    ctx = {"host": host, "levels": levels, "forms": activation_forms(host), "width": k * size + 1}
    leaves = check_tree(ctx, host["tree"], frozenset(), frozenset())
    paths = leaves["safe_paths"]
    require(set(paths) == set(range(host["N"] + 1)), "CERT_TAG", "some tag is never reached")
    return {"dead_leaves": leaves["dead"], "clash_leaves": leaves["clash"], "safe_leaves": len(paths)}


# ------------------------------------------------- one anchor: the cone conditions


def satisfiable(system: list, count: int) -> bool:
    """Is there a rational y with dot(row[:-1], y) + row[-1] >= 0 for all rows? Fourier-Motzkin."""
    rows = [list(r) for r in system]
    for j in range(count):
        up = [r for r in rows if r[j] > 0]
        down = [r for r in rows if r[j] < 0]
        rows = [r for r in rows if r[j] == 0]
        for p in up:
            for q in down:
                mixed = [-q[j] * x + p[j] * y for x, y in zip(p, q)]
                if mixed not in rows:
                    rows.append(mixed)
    return all(r[-1] >= 0 for r in rows)


def cone_system(readout: tuple, zero: tuple, n: int) -> list:
    """y in the kernel of the readout and y >= 0 on the zero set."""
    rows = []
    for c in readout:
        rows.append(list(c) + [0])
        rows.append([-x for x in c] + [0])
    return rows + [[1 if i == j else 0 for i in range(n)] + [0] for j in zero]


def ray(n: int, j: int, sign: int) -> list:
    """The condition sign * y_j >= 1."""
    return [sign if i == j else 0 for i in range(n)] + [-1]


def classify(z: tuple, readout: tuple, cache: dict) -> Any:
    """Index of a single-anchor host from its preactivations, by the trichotomy."""
    if any(x < 0 for x in z):
        return "inf"
    n = len(z)
    zero = tuple(i for i in range(n) if z[i] == 0)
    key = (readout, zero)
    if key not in cache:
        cone = cone_system(readout, zero, n)
        rest = [i for i in range(n) if i not in zero]
        falling = any(satisfiable(cone + [ray(n, j, -1)], n) for j in rest)
        flat = cone + [[s if i == j else 0 for i in range(n)] + [0] for j in rest for s in (1, -1)]
        silent = any(satisfiable(flat + [ray(n, j, 1)], n) for j in zero)
        moving = any(satisfiable(cone + [ray(n, j, s)], n) for j in range(n) for s in (1, -1))
        cache[key] = "inf" if falling or silent else 2 if moving else 1
    return cache[key]


def column(values: Any) -> list:
    return [[x] for x in values]


def scalar_host(z: Any, readout: Any) -> dict:
    """One anchor. Only the preactivations matter, so the input is the number 1."""
    return {"anchors": [[1]], "W": column(z), "C": [list(r) for r in readout]}


def vector_safe(z: tuple, readout: tuple, e: tuple) -> bool:
    count_live("layer")
    change = [relu(x + y) - relu(x) for x, y in zip(z, e)]
    return all(dot(row, change) == 0 for row in readout)


def box_check(z: tuple, readout: tuple, index: Any, box: tuple) -> dict:
    """All edits in a box. For a finite index, families that pass the checks up to the index stay safe.
    On every host, safe edits on disjoint rows add up to a safe edit."""
    n = len(z)
    safe = [e for e in itertools.product(box, repeat=n) if any(e) and vector_safe(z, readout, e)]
    supports = [frozenset(i for i in range(n) if e[i]) for e in safe]
    pair_safe = set()
    families = disjoint = 0
    for i, j in itertools.combinations_with_replacement(range(len(safe)), 2):
        apart = not supports[i] & supports[j]
        if index == "inf" and not apart:
            continue
        good = vector_safe(z, readout, tuple(x + y for x, y in zip(safe[i], safe[j])))
        if apart:
            require(good, "BOX_DISJOINT", "safe edits on disjoint rows must add up")
            disjoint += 1
        if index == 1:
            require(good, "BOX_INDEX_ONE")
        if good:
            pair_safe.add((i, j))
        families += 1
    if index == 2:
        for i, j in sorted(pair_safe):
            for k in range(j, len(safe)):
                if (j, k) in pair_safe and (i, k) in pair_safe:
                    whole = tuple(x + y + w for x, y, w in zip(safe[i], safe[j], safe[k]))
                    require(vector_safe(z, readout, whole), "BOX_INDEX_TWO")
                    families += 1
    return {"families": families, "disjoint_pairs": disjoint}


# ----------------------------------------------------------------- unit capacities


def max_flow(demands: list, corridors: list) -> int:
    """Largest number of channels that can be handed out, one plasmid per channel."""
    owner: dict = {}

    def place(k: int, seen: set) -> bool:
        for j in corridors[k]:
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or place(owner[j], seen):
                owner[j] = k
                return True
        return False

    routed = 0
    for k, demand in enumerate(demands):
        for _ in range(demand):
            routed += 1 if place(k, set()) else 0
    return routed


# -------------------------------------------------------------- study sections

HOST_KEYS = {"name", "anchors", "N", "W", "D", "C", "free_rows", "weights", "tag", "tree"}
# name: (index, hidden rows, outputs, rank of the edit, Lean definition)
CERTIFIED = {
    "biased_line_0_1_2_h3": (3, 19, 13, 2, "triple"),
    "half_plane_h2": (2, 6, 3, 1, "halfPlaneTwoCert"),
    "half_plane_h3": (3, 22, 17, 1, "halfPlaneThreeCert"),
    "positive_triangle_h2": (2, 11, 8, 1, "triangleCert"),
    "biased_square_h2": (2, 16, 12, 1, "squareCert"),
    "biased_interior_point_h2": (2, 17, 13, 1, "interiorCert"),
}
ANCHOR_SETS = {
    "biased_line_0_1_2_h3": [[0, 1], [1, 1], [2, 1]],
    "half_plane_h2": [[1, 0], [-1, 0], [0, 1], [1, 1]],
    "half_plane_h3": [[1, 0], [-1, 0], [0, 1], [1, 1]],
    "positive_triangle_h2": [[1, 0], [0, 1], [-1, -1]],
    "biased_square_h2": [[0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]],
    "biased_interior_point_h2": [[0, 0, 1], [3, 0, 1], [0, 3, 1], [1, 1, 1]],
}


def check_host_shape(host: Any) -> None:
    need_keys(host, HOST_KEYS, "HOST_SCHEMA")
    require(type(host["name"]) is str and host["name"] in CERTIFIED, "HOST_NAME")
    _, n, m, _, _ = CERTIFIED[host["name"]]
    require(exact_typed_eq(host["anchors"], ANCHOR_SETS[host["name"]]), "HOST_ANCHORS")
    d, size = len(host["anchors"][0]), len(host["anchors"])
    need_matrix(host["W"], n, d, "HOST_SCHEMA")
    need_matrix(host["D"], n, d, "HOST_SCHEMA")
    need_matrix(host["C"], m, n, "HOST_SCHEMA")
    require(is_int(host["N"]) and type(host["weights"]) is list, "HOST_SCHEMA")
    need_matrix(host["weights"], len(host["weights"]), size, "HOST_SCHEMA")
    need_matrix([host["tag"]], 1, 2, "HOST_SCHEMA")


def validate_certified_host(host: Any) -> dict:
    check_host_shape(host)
    index, n, m, edit_rank, _ = CERTIFIED[host["name"]]
    require(host["N"] == index - 1, "HOST_INDEX")
    require(rank(host["anchors"]) < len(host["anchors"]), "HOST_INDEPENDENT")
    facts = path_facts(host)
    require(facts["no_zero_row"], "HOST_ZERO_ROW")
    require(facts["no_zero_column"], "HOST_ZERO_COLUMN")
    require(facts["first_unsafe"] == index, "HOST_PATH", f"{index} copies must be the first unsafe number")
    require(facts["edit_rank"] == edit_rank, "HOST_RANK")
    leaves = check_certificate(host)
    require(is_minimal_failure(host, [host["D"]] * index), "HOST_NOT_MINIMAL")
    return {"name": host["name"], "index": index, "hidden_rows": n, "outputs": m, "edit_rank": edit_rank,
            "certificate": leaves}


def certified_host_list(obj: Any) -> list:
    """The host list of the document, after its outer shape is checked."""
    need_keys(obj, {"schema", "hosts"}, "HOST_SCHEMA")
    require(obj["schema"] == "d1.certified_hosts.v1" and type(obj["hosts"]) is list, "HOST_SCHEMA")
    return obj["hosts"]


def validate_certified(obj: Any) -> dict:
    rows = [validate_certified_host(h) for h in certified_host_list(obj)]
    require([r["name"] for r in rows] == list(CERTIFIED), "HOST_LIST")
    return {"hosts": rows}


def validate_line_witness(host: Any) -> dict:
    """The biased anchors 0, 1, 2: exact drift of 0, 1, 2 and 3 copies."""
    tables = [drift(host, times(t, host["D"])) for t in range(4)]
    require(not any(x for table in tables[:3] for row in table for x in row), "LINE_DRIFT")
    require(tables[3][0][0] == 600, "LINE_FIRST_DRIFT")
    require(max(abs(x) for row in tables[3] for x in row) == 888, "LINE_MAX_DRIFT")
    return {"drift_at_3_copies": tables[3], "first_entry": 600, "largest_absolute_entry": 888}


def validate_lean_hosts(hosts: Any, blobs: dict) -> dict:
    """The JSON hosts are the hosts written in the Lean library."""
    line = strip_lean_comments(blobs["SpliceIndexSpectrum/BiasedWitness.lean"].decode("utf-8"))
    plane = strip_lean_comments(blobs["SpliceIndexSpectrum/PlanarTrees.lean"].decode("utf-8"))
    count = 0
    for host in hosts:
        check_host_shape(host)
        owner = CERTIFIED[host["name"]][4]
        for field in ("W", "D", "C"):
            found = lean_matrix(line, "triple" + field, "") if owner == "triple" else lean_matrix(plane, owner, field)
            require(exact_typed_eq(found, host[field]), "LEAN_HOST_MISMATCH", host["name"] + " " + field)
            count += 1
    return {"matrices": count}


def dense_antipodal(record: Any) -> dict:
    need_keys(record, {"N", "W", "D", "C"}, "ANTIPODAL_SCHEMA")
    last = record["N"]
    require(is_int(last) and last >= 0, "ANTIPODAL_SCHEMA")
    n = 4 * last + 10
    need_matrix([record["W"], record["D"]], 2, n, "ANTIPODAL_SCHEMA")
    require(type(record["C"]) is list and len(record["C"]) == 3 * last + 7, "ANTIPODAL_OUTPUTS")
    readout = []
    for sparse in record["C"]:
        require(type(sparse) is list, "ANTIPODAL_SCHEMA", "a readout row must be a list")
        need_matrix(sparse, len(sparse), 2, "ANTIPODAL_SCHEMA")
        row = [0] * n
        for r, c in sparse:
            require(0 <= r < n and row[r] == 0 and c != 0, "ANTIPODAL_SCHEMA")
            row[r] = c
        readout.append(row)
    return {"name": f"antipodal_h{last + 1}", "anchors": [[1], [-1]], "N": last, "W": column(record["W"]),
            "D": column(record["D"]), "C": readout}


def lean_readout(last: int) -> list:
    """The readout for which Lean proves the upper bound: `rel N j` in AntipodalSpectrum.lean, for each j."""
    half = 2 * last + 5
    rows = []
    for j in range(3 * last + 7):
        s = j - (2 * last + 4)
        if j < 2:
            rows.append([[j, 1], [half + j, -1], [2, -1], [half + 2, 1]])
        elif s < 0:
            rows.append([[j + 1, 1], [half + j + 1, -1], [2, -1], [half + 2, 1]])
        elif s < last + 2:
            rows.append([[2 * s, 1], [2 * s + 1, -2], [2 * s + 2, 1]])
        else:
            rows.append([[1, 1], [half + 2 * last + 3, 1]])
    return rows


# The definitions that `lean_readout` and the two weight checks below restate.
LEAN_ANTIPODAL_TEXT = (
    "def rel (N j : Nat) : List (Nat \u00d7 Int) := if j < 2 then [(j,1),(2*N+5+j,-1),(2,-1),(2*N+5+2,1)]"
    " else if j < 2*N+4 then [(j+1,1),(2*N+5+(j+1),-1),(2,-1),(2*N+5+2,1)] else if j < 2*N+4+(N+2) then"
    " [(2*(j-(2*N+4)),1),(2*(j-(2*N+4))+1,-2),(2*(j-(2*N+4))+2,1)] else [(1,1),(2*N+5+(2*N+3),1)]"
    " def wt (N r : Nat) : Int := if r < 2*N+5 then 2 - (r:Int) else (r:Int) - (2*N+5) - 2"
    " def dir (N r : Nat) : Int := if r < 2*N+5 then 2 else -2"
    " def host (N : Nat) (q : Int) : Host where d := 1 n := 2*(2*N+5) m := 2*N+4+(N+2)+1"
    " W := fun r _ => q * wt N r C := fun j r => coef (rel N j) r"
    " def plasmid (N : Nat) (q : Int) : Edit := fun r _ => q * dir N r"
)


def validate_lean_antipodal(raw: Any) -> dict:
    code = " ".join(strip_lean_comments(raw.decode("utf-8")).split())
    require(LEAN_ANTIPODAL_TEXT in code, "LEAN_ANTIPODAL_FORMULA", "the Lean host has another formula")
    return {"formula": "rel N j"}


def validate_antipodal_host(record: Any) -> dict:
    host = dense_antipodal(record)
    last = host["N"]
    half = 2 * last + 5
    require(all(record["W"][j] == 2 - j and record["W"][half + j] == j - 2 for j in range(half)), "ANTIPODAL_WEIGHTS")
    require(all(record["D"][j] == 2 and record["D"][half + j] == -2 for j in range(half)), "ANTIPODAL_EDIT")
    facts = path_facts(host)
    require(facts["no_zero_row"], "ANTIPODAL_ZERO_ROW")
    require(facts["no_zero_column"], "ANTIPODAL_ZERO_COLUMN")
    require(facts["first_unsafe"] == last + 1, "ANTIPODAL_PATH")
    require(facts["edit_rank"] == 1, "ANTIPODAL_RANK")
    # The path only gives a lower bound. The upper bound is a Lean theorem about this one readout.
    require(exact_typed_eq(record["C"], lean_readout(last)), "ANTIPODAL_READOUT", "not the readout of the Lean host")
    return {"index": last + 1, "hidden_rows": len(host["W"]), "outputs": len(host["C"])}


def validate_antipodal(obj: Any) -> dict:
    need_keys(obj, {"schema", "hosts"}, "ANTIPODAL_SCHEMA")
    require(obj["schema"] == "d1.antipodal_hosts.v1" and type(obj["hosts"]) is list, "ANTIPODAL_SCHEMA")
    rows = [validate_antipodal_host(h) for h in obj["hosts"]]
    require([r["index"] for r in rows] == list(range(1, 13)), "ANTIPODAL_LIST")
    return {"hosts": rows, "upper_bound": "Lean theorem spectrum, for every N"}


BOX = (-2, -1, 0, 1, 2)
INDEX_FAMILIES = {"1": [], "2": [2], "inf": [2, 3, 4]}


def check_family_keys(families: Any, kind: str) -> None:
    """Every family has the keys q and edits and no other key. This runs on the raw witness."""
    require(type(families) is list, kind + "_SCHEMA", "families must be a list")
    for family in families:
        need_keys(family, {"q", "edits"}, kind + "_SCHEMA")
        require(type(family["edits"]) is list and all(type(e) is list for e in family["edits"]), kind + "_SCHEMA",
                "edits must be a list of lists")


def check_families(host: dict, families: Any, index: Any, kind: str) -> int:
    """Minimal failures of the sizes that the index calls for."""
    check_family_keys(families, kind)
    require([len(f["edits"]) for f in families] == INDEX_FAMILIES[str(index)], kind + "_FAMILY_SIZES")
    for family in families:
        q = family["q"]
        require(is_int(q) and q > 0, kind + "_SCHEMA")
        for e in family["edits"]:
            need_matrix(e, len(host["W"]), len(host["W"][0]), kind + "_SCHEMA")
        scaled = {"anchors": host["anchors"], "W": times(q, host["W"]), "C": host["C"]}
        require(is_minimal_failure(scaled, family["edits"]), kind + "_NOT_MINIMAL")
    return len(families)


def validate_single_anchor_host(record: Any, cache: dict) -> dict:
    need_keys(record, {"z", "C", "index", "families"}, "SINGLE_SCHEMA")
    check_family_keys(record["families"], "SINGLE")
    require(type(record["z"]) is list and type(record["C"]) is list and bool(record["C"]), "SINGLE_SCHEMA")
    n = len(record["z"])
    need_matrix([record["z"]] + record["C"], 1 + len(record["C"]), n, "SINGLE_SCHEMA")
    z = tuple(record["z"])
    readout = tuple(tuple(row) for row in record["C"])
    require(all(any(row[r] for row in readout) for r in range(n)), "SINGLE_ZERO_COLUMN")
    index = classify(z, readout, cache)
    require(exact_typed_eq(record["index"], index), "SINGLE_INDEX", f"expected {index}")
    families = [{"q": f["q"], "edits": [column(e) for e in f["edits"]]} for f in record["families"]]
    checked = check_families(scalar_host(z, readout), families, index, "SINGLE")
    box = box_check(z, readout, index, BOX)
    return {"index": index, "minimal_failures": checked, "box_families": box["families"],
            "disjoint_pairs": box["disjoint_pairs"]}


def validate_single_anchor(obj: Any) -> dict:
    need_keys(obj, {"schema", "hosts"}, "SINGLE_SCHEMA")
    require(obj["schema"] == "d1.single_anchor_hosts.v1" and type(obj["hosts"]) is list, "SINGLE_SCHEMA")
    cache: dict = {}
    rows = [validate_single_anchor_host(h, cache) for h in obj["hosts"]]
    require(len(rows) == 1212, "SINGLE_COUNT")
    return {
        "hosts": len(rows),
        "index_1": sum(1 for r in rows if r["index"] == 1), "index_2": sum(1 for r in rows if r["index"] == 2),
        "index_inf": sum(1 for r in rows if r["index"] == "inf"),
        "minimal_failures_checked": sum(r["minimal_failures"] for r in rows),
        "box_families_checked": sum(r["box_families"] for r in rows),
        "disjoint_row_pairs_checked": sum(r["disjoint_pairs"] for r in rows),
    }


def validate_two_anchor_host(record: Any, anchors: list, cache: dict) -> dict:
    need_keys(record, {"W", "C", "single_indices", "index", "families"}, "PAIR_SCHEMA")
    need_matrix(record["W"], 2, 2, "PAIR_SCHEMA")
    require(type(record["C"]) is list and bool(record["C"]), "PAIR_SCHEMA")
    need_matrix(record["C"], len(record["C"]), 2, "PAIR_SCHEMA")
    host = {"anchors": anchors, "W": record["W"], "C": record["C"]}
    readout = tuple(tuple(row) for row in record["C"])
    single = [classify(tuple(dot(w, a) for w in record["W"]), readout, cache) for a in anchors]
    require(exact_typed_eq(record["single_indices"], single), "PAIR_SINGLE")
    order = {1: 1, 2: 2, "inf": 3}
    top = max(single, key=lambda v: order[v])
    require(exact_typed_eq(record["index"], top), "PAIR_MAXIMUM")
    return {"index": top, "minimal_failures": check_families(host, record["families"], top, "PAIR")}


def validate_two_anchor(obj: Any) -> dict:
    need_keys(obj, {"schema", "anchors", "hosts"}, "PAIR_SCHEMA")
    require(obj["schema"] == "d1.two_anchor_hosts.v1" and type(obj["hosts"]) is list, "PAIR_SCHEMA")
    require(exact_typed_eq(obj["anchors"], [[0, 1], [1, 1]]) and rank(obj["anchors"]) == 2, "PAIR_ANCHORS")
    cache: dict = {}
    rows = [validate_two_anchor_host(h, obj["anchors"], cache) for h in obj["hosts"]]
    require(len(rows) == 324, "PAIR_COUNT")
    return {"hosts": len(rows), "index_1": sum(1 for r in rows if r["index"] == 1),
            "index_2": sum(1 for r in rows if r["index"] == 2),
            "index_inf": sum(1 for r in rows if r["index"] == "inf"),
            "minimal_failures_checked": sum(r["minimal_failures"] for r in rows)}


def validate_velocity_case(case: Any) -> dict:
    """Edits built from two input directions u and v. Copy counts k that satisfy the scaled vertex
    relation must be constant, which is the finite condition behind the rank bound."""
    need_keys(case, {"name", "N", "vertices", "relation", "u", "v"}, "RANK_SCHEMA")
    vertices, last = case["vertices"], case["N"]
    need_matrix(vertices, 4, 3, "RANK_SCHEMA")
    need_matrix([case["relation"]], 1, 4, "RANK_SCHEMA")
    need_matrix([case["u"], case["v"]], 2, 3, "RANK_SCHEMA")
    require(is_int(last) and last >= 1, "RANK_SCHEMA")
    require(all(case["relation"]) and is_relation(vertices, case["relation"]), "RANK_RELATION")
    ones = [dot(case["u"], a) for a in vertices]
    speeds = [dot(case["v"], a) for a in vertices]
    require(ones == [1, 1, 1, 1], "RANK_FIRST_DIRECTION")
    require(min(speeds) > 0 and len(set(speeds)) == 4, "RANK_SECOND_DIRECTION")
    require(rank([case["u"], case["v"]]) == 2, "RANK_OF_EDITS")
    terms = [c * s for c, s in zip(case["relation"], speeds)]
    tested = 0
    for k in itertools.product(range(last + 1), repeat=4):
        if len(set(k)) > 1:
            require(dot(terms, k) != 0, "RANK_DIGITS", f"copy counts {list(k)}")
            tested += 1
    return {"name": case["name"], "N": last, "nonconstant_counts_excluded": tested}


def validate_velocities(obj: Any) -> dict:
    need_keys(obj, {"schema", "cases"}, "RANK_SCHEMA")
    require(obj["schema"] == "d1.rank_two_velocities.v1" and type(obj["cases"]) is list, "RANK_SCHEMA")
    rows = [validate_velocity_case(c) for c in obj["cases"]]
    require([(r["name"], r["N"]) for r in rows] == [(f"square_N{n}", n) for n in range(1, 7)]
            + [(f"trapezoid_N{n}", n) for n in range(1, 5)], "RANK_LIST")
    return {"cases": rows}


# ------------------------------------------------------------------ corridor law


def row_overlap(edits: list) -> int:
    return max(sum(1 for e in edits if any(e[r])) for r in range(len(edits[0])))


def bundled_family(host: dict, copies: int, k: int) -> list:
    """k single copies and one bundle, `copies` in total."""
    return [times(copies - k, host["D"])] + [host["D"]] * k


def measured_order(host: dict, index: int, b: int) -> int:
    """One more than the largest check size that a family with row overlap at most b can fool."""
    best = 1
    for k in range(1, index):
        family = bundled_family(host, index, k)
        if row_overlap(family) > b:
            continue
        small = all(is_safe(host, plus(list(c), host["W"])) for size in range(k + 1)
                    for c in itertools.combinations(family, size))
        if small and not is_safe(host, plus(family, host["W"])):
            best = k + 1
    return best


def difference_vanishes(host: dict, b: int) -> bool:
    """Split the edit over even and odd rows. For b + 1 members the alternating sum of the activations
    over all subfamilies is zero, so an output is fixed by its values on at most b members."""
    halves = [[row if imod(r, 2) == part else [0] * len(row) for r, row in enumerate(host["D"])] for part in (0, 1)]
    for i in range(1, b + 1):
        family = [halves[0]] * i + [halves[1]] * (b + 1 - i)
        if row_overlap(family) > b:
            return False
        total = [[0] * len(host["anchors"]) for _ in host["W"]]
        for size in range(b + 2):
            sign = -1 if imod(b + 1 - size, 2) else 1
            for chosen in itertools.combinations(family, size):
                now = layer(host, plus(list(chosen), host["W"]))
                total = [[x + sign * y for x, y in zip(p, q)] for p, q in zip(total, now)]
        if any(any(row) for row in total):
            return False
    return True


def corridor_cell(host: dict, index: int, b: int) -> dict:
    require(b >= 1, "CORRIDOR_CAPACITY")
    order = measured_order(host, index, b)
    require(order == min(b, index), "CORRIDOR_ORDER", f"measured {order}")
    if b <= 4:
        require(difference_vanishes(host, b), "CORRIDOR_DIFFERENCE")
    return {"host": host["name"], "index": index, "overlap": b, "order": order}


def corridor_hosts(js: dict) -> list:
    hosts = [dense_antipodal(h) for h in js["d1_antipodal_hosts.json"]["hosts"][:6]]
    hosts += [h for h in js["d1_certified_hosts.json"]["hosts"] if h["N"] == 2]
    return [(h, h["N"] + 1) for h in hosts]


def corridor_table(js: dict) -> dict:
    cells = [corridor_cell(h, index, b) for h, index in corridor_hosts(js) for b in range(1, index + 3)]
    require(len(cells) == 43, "CORRIDOR_COUNT")
    return {"cells": cells, "law": "order = min(overlap, index)"}


def validate_routing_case(case: Any) -> dict:
    need_keys(case, {"name", "channels", "core_rows", "demands", "corridors", "assignment", "cut_plasmids",
                     "cut_channels", "deficit"}, "ROUTING_SCHEMA")
    require(exact_typed_eq([case["channels"], case["core_rows"], case["demands"]], [8, 2, [2, 2, 2]]),
            "ROUTING_SCHEMA")
    require(type(case["corridors"]) is list and type(case["assignment"]) is list, "ROUTING_SCHEMA")
    lists = case["corridors"] + case["assignment"] + [case["cut_plasmids"], case["cut_channels"]]
    require(len(case["corridors"]) == 3 and len(case["assignment"]) == 3 and all(
        type(row) is list and all(is_int(x) for x in row) for row in lists), "ROUTING_SCHEMA")
    used = [j for row in case["assignment"] for j in row]
    require(len(set(used)) == len(used), "ROUTING_SHARED_CHANNEL")
    require(all(case["core_rows"] <= j < case["channels"] for row in case["corridors"] for j in row), "ROUTING_CORE")
    for row, corridor, demand in zip(case["assignment"], case["corridors"], case["demands"]):
        require(set(row) <= set(corridor) and len(row) <= demand, "ROUTING_OUTSIDE")
    require(all(0 <= k < len(case["demands"]) for k in case["cut_plasmids"]), "ROUTING_CUT")
    # A cut: every open route starts at a listed plasmid or ends at a listed channel.
    for k, corridor in enumerate(case["corridors"]):
        require(k in case["cut_plasmids"] or set(corridor) <= set(case["cut_channels"]), "ROUTING_CUT")
    capacity = sum(case["demands"][k] for k in set(case["cut_plasmids"])) + len(set(case["cut_channels"]))
    flow = max_flow(case["demands"], case["corridors"])
    require(len(used) == flow == capacity, "ROUTING_NOT_MAXIMAL")
    require(is_int(case["deficit"]) and case["deficit"] == sum(case["demands"]) - flow, "ROUTING_DEFICIT")
    return {"name": case["name"], "routed": flow, "deficit": case["deficit"], "largest_row_overlap": 1}


UPSTREAM = {"repository": "Moissanite-Labs/weft", "commit": "df4f9fa45640d7ee840f4529025a9a556d98684c",
            "file": "weft/runtime/plasm/synaptic_flow.py", "function": "allocate_disjoint_synaptic_corridors"}


def validate_routing(obj: Any) -> dict:
    need_keys(obj, {"schema", "cases", "upstream"}, "ROUTING_SCHEMA")
    require(exact_typed_eq(obj["schema"], "d1.corridor_routing.v1") and type(obj["cases"]) is list, "ROUTING_SCHEMA")
    require(exact_typed_eq(obj["upstream"], UPSTREAM), "ROUTING_UPSTREAM")
    rows = [validate_routing_case(c) for c in obj["cases"]]
    require([(r["name"], r["deficit"]) for r in rows] == [("disjoint", 0), ("saturated", 4), ("partial", 2)],
            "ROUTING_LIST")
    return {"cases": rows}


# --------------------------------------------------------------- scope boundaries


def fraction_of(text: Any) -> Fraction:
    require(type(text) is str and re.fullmatch(r"-?[0-9]+(/[1-9][0-9]*)?", text) is not None, "CONTROL_NUMBER")
    parts = text.split("/")
    return Fraction(int(parts[0]), int(parts[1]) if len(parts) > 1 else 1)


def validate_tolerance_case(case: Any) -> dict:
    """p equal steps on one active unit. Only all p of them leave the tolerance."""
    need_keys(case, {"p", "base", "step", "tolerance"}, "CONTROL_SCHEMA")
    require(all(is_int(v) for v in case.values()) and case["p"] >= 2 and case["base"] > 0, "CONTROL_SCHEMA")
    host = {"anchors": [[1]], "W": [[case["base"]]], "C": [[1]]}
    moved = [abs(drift(host, [[k * case["step"]]])[0][0]) for k in range(case["p"] + 1)]
    require(max(moved[:-1]) <= case["tolerance"], "TOLERANCE_EARLY")
    require(moved[-1] > case["tolerance"], "TOLERANCE_NO_FAILURE")
    return {"p": case["p"]}


def validate_joint_case(case: Any) -> dict:
    """Edits of readout and hidden weights together: only the whole family moves the output."""
    need_keys(case, {"z", "C", "p", "edits"}, "CONTROL_SCHEMA")
    need_matrix([case["z"], case["C"]], 2, 2, "CONTROL_SCHEMA")
    require(is_int(case["p"]) and case["p"] >= 2 and type(case["edits"]) is list, "CONTROL_SCHEMA")
    require(len(case["edits"]) == case["p"] and all(case["C"]), "CONTROL_SCHEMA")
    edits = []
    for e in case["edits"]:
        need_keys(e, {"weights", "readout"}, "CONTROL_SCHEMA")
        require(all(type(e[k]) is list and len(e[k]) == 2 for k in ("weights", "readout")), "CONTROL_SCHEMA")
        edits.append([fraction_of(x) for x in e["weights"]] + [fraction_of(x) for x in e["readout"]])
    start = sum(c * relu(z) for z, c in zip(case["z"], case["C"]))
    for size in range(case["p"] + 1):
        for chosen in itertools.combinations(edits, size):
            count_live("layer")
            total = [sum(e[i] for e in chosen) for i in range(4)]
            now = sum((case["C"][i] + total[2 + i]) * relu(case["z"][i] + total[i]) for i in range(2))
            require((now == start) == (size < case["p"]), "JOINT_NOT_MINIMAL", f"{size} members")
    return {"z": case["z"], "p": case["p"]}


def null_direction(rows: list) -> list:
    """The direction orthogonal to two independent rows in three dimensions."""
    a, b = rows
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def validate_non_spanning(case: Any) -> dict:
    """Five biased points and one row. The positive points span a plane only, and the index is still 1."""
    need_keys(case, {"anchors", "weight", "readout", "positive_rank", "ambient_rank", "index"}, "CONTROL_SCHEMA")
    need_matrix(case["anchors"], 5, 3, "CONTROL_SCHEMA")
    need_matrix([case["weight"]], 1, 3, "CONTROL_SCHEMA")
    require(exact_typed_eq([case["readout"], case["index"]], [1, 1]), "CONTROL_SCHEMA")
    base = [dot(case["weight"], a) for a in case["anchors"]]
    positive = [a for a, z in zip(case["anchors"], base) if z > 0]
    zero = [a for a, z in zip(case["anchors"], base) if z == 0]
    require(rank(positive) == 2 == case["positive_rank"] and rank(case["anchors"]) == 3 == case["ambient_rank"],
            "SPAN_RANK")
    # A safe edit vanishes on the positive points, so it is a multiple of this direction. The two zero
    # points forbid both signs, so the only safe edit is zero and single checks are enough.
    free = null_direction(positive)
    values = [dot(free, a) for a in zero]
    require(min(values) < 0 < max(values), "SPAN_NOT_PINNED")
    return {"positive_rank": 2, "ambient_rank": 3, "index": 1}


def validate_non_unique(case: Any) -> dict:
    """Two weight vectors with the same activations. The numbers are preactivations times 4."""
    need_keys(case, {"anchors", "scale", "base", "other", "activations"}, "CONTROL_SCHEMA")
    need_matrix([case["base"], case["other"], case["activations"]], 3, 3, "CONTROL_SCHEMA")
    require(exact_typed_eq([case["anchors"], case["scale"]], [[[1, 0], [0, 1], [-1, -1]], 4]), "CONTROL_SCHEMA")
    for u in (case["base"], case["other"]):
        require(sum(u) == 0, "UNIQUE_NOT_REALIZED", "preactivations must come from one weight vector")
        require([relu(x) for x in u] == case["activations"], "UNIQUE_ACTIVATIONS")
    require(case["base"] != case["other"], "UNIQUE_SAME")
    return {"distinct_safe_weights": 2}


def validate_controls(obj: Any) -> dict:
    need_keys(obj, {"schema", "tolerance", "joint_edits", "non_spanning_positives", "non_unique_weights"},
              "CONTROL_SCHEMA")
    require(obj["schema"] == "d1.negative_controls.v1" and type(obj["tolerance"]) is list
            and type(obj["joint_edits"]) is list, "CONTROL_SCHEMA")
    tolerance = [validate_tolerance_case(c) for c in obj["tolerance"]]
    joint = [validate_joint_case(c) for c in obj["joint_edits"]]
    require([r["p"] for r in tolerance] == list(range(2, 13)), "CONTROL_LIST")
    require([r["p"] for r in joint] == list(range(2, 7)) * 4, "CONTROL_LIST")
    return {"tolerance_sizes": [r["p"] for r in tolerance], "joint_edit_families": len(joint),
            "non_spanning_positives": validate_non_spanning(obj["non_spanning_positives"]),
            "non_unique_weights": validate_non_unique(obj["non_unique_weights"])}


# ------------------------------------------------- decoys, equivariance, frames


def dependent_hosts(js: dict) -> list:
    hosts = [dense_antipodal(h) for h in js["d1_antipodal_hosts.json"]["hosts"]]
    return hosts + list(js["d1_certified_hosts.json"]["hosts"])


def decoy_single_checks(host: dict, copies: int) -> bool:
    """Shortcut: accept a family of copies when one copy is safe."""
    return copies == 0 or is_safe(host, host["D"])


def decoy_pair_checks(host: dict, copies: int) -> bool:
    """Shortcut: accept a family of copies when its members and pairs are safe."""
    return decoy_single_checks(host, copies) and (copies < 2 or is_safe(host, times(2, host["D"])))


def decoy_anchor_by_anchor(host: dict, claim: Any) -> bool:
    """Shortcut: treat the anchors as independent and take the largest index at a single anchor. A dead
    row at any anchor makes that infinite. True means that the shortcut agrees with the claimed index."""
    levels = [tuple(dot(w, a) for w in host["W"]) for a in host["anchors"]]
    if any(z < 0 for level in levels for z in level):
        return exact_typed_eq(claim, "inf")
    readout = tuple(tuple(row) for row in host["C"])
    single = [classify(level, readout, {}) for level in levels]
    return exact_typed_eq(claim, "inf" if "inf" in single else max(single))


DECOYS = {"single_checks": decoy_single_checks, "pair_checks": decoy_pair_checks,
          "anchor_by_anchor": decoy_anchor_by_anchor}
DECOY_FRAMES = 12
# For each shortcut: cases that it must get right, and how many of those have the answer True.
DECOY_CONTROLS = {"single_checks": (18, 17), "pair_checks": (23, 17), "anchor_by_anchor": (648, 324)}


def decoy_cases(js: dict, name: str) -> tuple:
    """Rows of (host, argument of the shortcut, truth). First the hosts of index three or more, where the
    shortcut must fail. Then controls with both answers, where it must be right."""
    hosts = dependent_hosts(js)
    hard = [h for h in hosts if h["N"] >= 2]
    if name == "anchor_by_anchor":
        other = {1: 2, 2: "inf", "inf": 1}
        pair = js["d1_two_anchor_hosts.json"]
        controls = [({"anchors": pair["anchors"], "W": h["W"], "C": h["C"]}, claim, claim == h["index"])
                    for h in pair["hosts"] for claim in (h["index"], other[h["index"]])]
        return [(h, h["N"] + 1, True) for h in hard], controls
    size = 1 if name == "single_checks" else 2
    sizes = [(h, h["N"]) for h in hosts if h["N"] >= 1] + [(h, h["N"] + 1) for h in hosts if h["N"] < size]
    return tuple([(h, k, is_safe(h, times(k, h["D"]))) for h, k in rows]
                 for rows in ([(h, h["N"] + 1) for h in hard], sizes))


def run_decoys(js: dict, shortcuts: dict) -> dict:
    out = {}
    for name, shortcut in shortcuts.items():
        before = live_count("decoy")
        hard, controls = decoy_cases(js, name)
        hits = []
        for rows in (hard, controls):
            hits.append(0)
            for host, argument, truth in rows:
                count_live("decoy")
                hits[-1] += 1 if shortcut(host, argument) is truth else 0
        out[name] = {"frames": len(hard), "correct": hits[0], "controls": len(controls), "controls_correct": hits[1],
                     "controls_true": sum(1 for _, _, truth in controls if truth),
                     "live": live_count("decoy") - before}
    return out


def validate_decoys(report: dict) -> dict:
    require(sorted(report) == sorted(DECOYS), "DECOY_SET")
    for name, row in report.items():
        require(row["frames"] == DECOY_FRAMES and row["live"] == row["frames"] + row["controls"],
                "DECOY_NOT_LIVE", name)
        require((row["controls"], row["controls_true"]) == DECOY_CONTROLS[name], "DECOY_CONTROLS", name)
        require(row["correct"] == 0, "DECOY_NOT_DEFEATED", name)
        require(row["controls_correct"] == row["controls"], "DECOY_BLIND", name + " fails where it should work")
    return report


def with_parts(host: dict, anchors: list, weights: list, edit: list, readout: list) -> dict:
    return {"name": host["name"], "anchors": anchors, "N": host["N"], "W": weights, "D": edit, "C": readout}


def move_rows(host: dict, on: bool, whole: bool) -> dict:
    """Move the first hidden row to the end. The half move forgets the readout."""
    if not on:
        return host
    readout = [row[1:] + row[:1] for row in host["C"]] if whole else host["C"]
    return with_parts(host, host["anchors"], host["W"][1:] + host["W"][:1], host["D"][1:] + host["D"][:1], readout)


def move_scale(host: dict, on: bool, whole: bool) -> dict:
    """Scale each hidden row by 1, 2 or 3 and undo it in the readout, up to the common factor 6."""
    if not on:
        return host
    factor = [1 + imod(r, 3) for r in range(len(host["W"]))]
    weights = [[k * x for x in row] for k, row in zip(factor, host["W"])]
    edit = [[k * x for x in row] for k, row in zip(factor, host["D"])]
    readout = [[x * (6 // k) for k, x in zip(factor, row)] for row in host["C"]] if whole else host["C"]
    return with_parts(host, host["anchors"], weights, edit, readout)


def move_input(host: dict, on: bool, whole: bool) -> dict:
    """Change the input basis: subtract each coordinate from the one before it, or flip a single
    coordinate. The half move forgets the edit."""
    if not on:
        return host
    d = len(host["anchors"][0])
    if d == 1:
        anchors = [[-a[0]] for a in host["anchors"]]
        weights, edit = times(-1, host["W"]), times(-1, host["D"])
    else:
        anchors = [[a[i] - (a[i + 1] if i + 1 < d else 0) for i in range(d)] for a in host["anchors"]]
        weights = [[sum(row[:i + 1]) for i in range(d)] for row in host["W"]]
        edit = [[sum(row[:i + 1]) for i in range(d)] for row in host["D"]]
    return with_parts(host, anchors, weights, edit if whole else host["D"], host["C"])


def move_output(host: dict, on: bool, whole: bool) -> dict:
    """Add each output to the next one. The half move changes one column only."""
    if not on:
        return host
    if whole:
        readout = [host["C"][0]] + [[x + y for x, y in zip(p, q)] for p, q in zip(host["C"][1:], host["C"])]
    else:
        spot = next(r for r, row in enumerate(layer(host, host["D"])) if row != layer(host, times(0, host["D"]))[r])
        readout = [[x + 1 if r == spot else x for r, x in enumerate(host["C"][0])]] + host["C"][1:]
    return with_parts(host, host["anchors"], host["W"], host["D"], readout)


ARMS = {"hidden_row_order": move_rows, "positive_row_scale": move_scale, "input_basis": move_input,
        "output_basis": move_output}
ARM_FRAMES = 17


def host_digest(host: dict) -> str:
    return sha(json.dumps([host[k] for k in ("anchors", "W", "D", "C")], separators=(",", ":")).encode("ascii"))


def evaluate_arm(move: Any, js: dict) -> dict:
    """A moved host counts only if it is a different host with the same facts."""
    hosts = [h for h in dependent_hosts(js) if h["N"] >= 1]
    before = live_count("arm")
    out = {"frames": len(hosts), "base": 0, "moved": 0, "unmoved": 0, "half_moved": 0}
    for host in hosts:
        count_live("arm")
        facts = path_facts(host)
        out["base"] += 1 if facts["first_unsafe"] == host["N"] + 1 else 0
        for name, on, whole in (("moved", True, True), ("unmoved", False, True), ("half_moved", True, False)):
            other = move(host, on, whole)
            fresh = host_digest(other) != host_digest(host)
            out[name] += 1 if fresh and path_facts(other) == facts else 0
    out["live"] = live_count("arm") - before
    return out


def validate_arm(row: dict) -> dict:
    require(row["frames"] == ARM_FRAMES and row["live"] == row["frames"], "EQUIV_NOT_LIVE")
    require(row["base"] == row["frames"], "EQUIV_BASE_FAILS")
    require(row["moved"] == row["frames"], "EQUIV_MOVE_FAILS")
    require(row["unmoved"] == 0, "EQUIV_VACUOUS", "the identity must not count")
    require(row["half_moved"] == 0, "EQUIV_HALF_MOVE", "an incomplete move must break the host")
    return row


def positive_controls() -> list:
    """Known answers the same functions must get right."""
    unit = ((1,),)
    twin = ((1, -1),)
    steps = {p: [column([-1, -1])] * p for p in (2, 3, 5)}
    return [
        ["unit_row_has_index_one", classify((3,), unit, {}) == 1],
        ["twin_with_zero_row_has_index_two", classify((3, 0), twin, {}) == 2],
        ["twin_with_double_row_has_infinite_index", classify((1, 2), twin, {}) == "inf"],
        ["opposite_steps_fail_as_a_pair",
         is_minimal_failure(scalar_host((3, 0), twin), [column([1, 1]), column([0, -1])])],
        ["double_row_fails_at_two_three_and_five",
         all(is_minimal_failure(scalar_host((p - 1, 2 * (p - 1)), twin), steps[p]) for p in steps)],
        ["zero_edits_never_fail", is_safe(scalar_host((3, 0), twin), column([0, 0]))],
        ["one_channel_serves_one_plasmid", max_flow([1, 1], [[0], [0]]) == 1],
    ]


def ratio_text(value: Fraction) -> str:
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


FRAME_EXPECTED = 1643


def frame_list(js: dict, sections: dict) -> list:
    """Every evaluated frame as (slice, digest of its content, correct)."""
    def key(payload: Any) -> str:
        return sha(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("ascii"))

    out = []
    one, two = js["d1_single_anchor_hosts.json"]["hosts"], js["d1_two_anchor_hosts.json"]
    cache: dict = {}
    for h in one:
        good = classify(tuple(h["z"]), tuple(tuple(r) for r in h["C"]), cache) == h["index"]
        out.append(("single_anchor", key(["single", h["z"], h["C"]]), good))
    for h in two["hosts"]:
        out.append(("two_independent_anchors", key(["pair", h["W"], h["C"]]),
                    h["index"] == max(h["single_indices"], key=lambda v: {1: 1, 2: 2, "inf": 3}[v])))
    for h in dependent_hosts(js):
        label = "antipodal" if h["name"].startswith("antipodal") else "certified_dependent"
        out.append((label, host_digest(h), path_facts(h)["first_unsafe"] == h["N"] + 1))
    for c in sections["corridor_law"]["cells"]:
        out.append(("corridor_law", key(["cell", c["host"], c["overlap"]]), c["order"] == min(c["overlap"], c["index"])))
    for c in js["d1_rank_two_velocities.json"]["cases"]:
        out.append(("rank_two", key(["rank", c]), validate_velocity_case(c)["N"] == c["N"]))
    controls = js["d1_negative_controls.json"]
    for c in controls["tolerance"]:
        out.append(("scope_controls", key(["tolerance", c]), validate_tolerance_case(c)["p"] == c["p"]))
    for c in controls["joint_edits"]:
        out.append(("scope_controls", key(["joint", c]), validate_joint_case(c)["p"] == c["p"]))
    out.append(("scope_controls", key(["span", controls["non_spanning_positives"]]),
                validate_non_spanning(controls["non_spanning_positives"])["index"] == 1))
    out.append(("scope_controls", key(["unique", controls["non_unique_weights"]]),
                validate_non_unique(controls["non_unique_weights"])["distinct_safe_weights"] == 2))
    for c in js["d1_corridor_routing.json"]["cases"]:
        out.append(("corridor_routing", key(["routing", c]), validate_routing_case(c)["deficit"] == c["deficit"]))
    return out


def validate_frames(frames: list) -> dict:
    """No frame may be counted twice."""
    require(len({digest for _, digest, _ in frames}) == len(frames), "FRAME_DUPLICATE")
    require(len(frames) == FRAME_EXPECTED, "FRAME_COUNT", str(len(frames)))
    out: dict = {}
    for name, _, good in frames:
        hits, total = out.get(name, (0, 0))
        out[name] = (hits + (1 if good else 0), total + 1)
    return out


def build_verdict(js: dict, sections: dict) -> tuple:
    """Every score in the verdict is counted here from checks that just ran."""
    slices = validate_frames(frame_list(js, sections))
    decoys = validate_decoys(run_decoys(js, DECOYS))
    arms = {name: validate_arm(evaluate_arm(move, js)) for name, move in ARMS.items()}
    controls = positive_controls()
    hits = sum(h for h, _ in slices.values())
    total = sum(n for _, n in slices.values())
    decoy_hits = sum(r["correct"] for r in decoys.values())
    decoy_total = sum(r["frames"] for r in decoys.values())
    names = list(ARMS)
    base = Fraction(sum(a["base"] for a in arms.values()), sum(a["frames"] for a in arms.values()))
    verdict = {
        "schema": "counterfactual_harness.verdict.v1",
        "slices": [
            {"id": name, "raw": ratio_text(Fraction(h, n)), "nop_floor": "0", "physical_ceiling": "1"}
            for name, (h, n) in slices.items()
        ],
        "gates": {
            "decoy_collapse": {
                "real_score": ratio_text(Fraction(hits, total)),
                "decoy_score": ratio_text(Fraction(decoy_hits, decoy_total)),
                "max_decoy_ratio": "1/10",
                "chance": "0",
            },
            "equivariance": {
                "base_score": ratio_text(base),
                "perturbed_scores": {
                    name: ratio_text(Fraction(arms[name]["moved"], arms[name]["frames"])) for name in names
                },
                "max_drop": "0",
                "required": names,
            },
            "positive_control": {
                "control_score": ratio_text(Fraction(sum(1 for _, ok in controls if ok), len(controls))),
                "min_control": "1",
            },
            "frame_parity": {"expected_count": FRAME_EXPECTED, "actual_count": total},
        },
    }
    extra = {
        "decoys": decoys,
        "equivariance": arms,
        "positive_controls": {name: ok for name, ok in controls},
        "frames": {"expected": FRAME_EXPECTED, "distinct": total,
                   "slices": {name: n for name, (_, n) in slices.items()}},
    }
    return verdict, extra


# ---------------------------------------------------------------------- harness

GATE_KINDS = {
    "decoy_collapse": "GATE_DECOY",
    "equivariance": "GATE_EQUIVARIANCE",
    "positive_control": "GATE_POSITIVE_CONTROL",
    "frame_parity": "GATE_FRAME_PARITY",
}


def load_harness(root: Path) -> tuple:
    pkg = root.joinpath("vendor", "counterfactual_harness")
    validate_vendor({p.name: read_regular(p) for p in pkg.iterdir()})
    vendor = str(root.joinpath("vendor"))
    if vendor not in sys.path:
        sys.path.insert(0, vendor)
    import counterfactual_harness
    from counterfactual_harness import cli
    from counterfactual_harness.selftest import run_self_test

    return counterfactual_harness, cli, run_self_test


def require_grade(report: dict) -> dict:
    gates = report["gates"]
    require(sorted(gates) == sorted(GATE_KINDS), "GATE_SET")
    failed = [name for name in sorted(gates) if gates[name]["passed"] is not True]
    if failed:
        require(report["final_score"] == "0.000000000000" and report["all_gates_passed"] is False,
                "GATE_NOT_ZEROED")
        require(len(failed) == 1, "GATE_MANY")
        raise VerificationError(GATE_KINDS[failed[0]], "gate failed and the score is zero")
    require(report["all_gates_passed"] is True, "GATE_FLAG")
    require(report["final_score"] == "1.000000000000", "GATE_SCORE")
    require(report["score_is_exact"] is True, "GATE_SCORE_INEXACT")
    return {"final_score": report["final_score"], "all_gates_passed": True, "score_is_exact": True,
            "gates_passed": len(gates)}


def grade_verdict_object(verdict: Any, ch: Any) -> dict:
    return require_grade(ch.grade_verdict(ch.parse_strict_json(compact(verdict), exact=True)))


def validate_verdict_bytes(raw: Any, rebuilt: dict) -> dict:
    """The shipped file must be the recomputed verdict byte for byte."""
    require(exact_typed_eq(parse_json(raw), rebuilt), "VERDICT_MISMATCH",
            "shipped verdict differs from the recomputed one")
    require(raw == compact(rebuilt), "VERDICT_BYTES", "same content but different bytes")
    return {"shipped_equals_recomputed": True}


def cli_grade(cli: Any, path: Path) -> tuple:
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = cli.main(["grade", str(path)])
    return code, buffer.getvalue().encode("utf-8")


def validate_parity(api: dict, cli_code: int, cli_report: Any, raw: Any) -> dict:
    require(cli_code == 0, "PARITY_EXIT")
    expected = dict(api)
    expected["verdict_sha256"] = sha(raw)
    require(exact_typed_eq(cli_report, expected), "PARITY_MISMATCH")
    return {"cli_matches_api": True}


def validate_selftest(report: dict) -> dict:
    require(report.get("faults_planted") == 13 and report.get("faults_rejected") == 13
            and report.get("all_passed") is True, "HARNESS_SELFTEST")
    return {"planted": 13, "rejected": 13}


def run_harness(ctx: dict) -> dict:
    ch, cli, run_self_test = load_harness(ctx["root"])
    path = ctx["root"].joinpath("data", "d1_verdict.json")
    raw = read_regular(path)
    api = ch.grade_verdict(ch.parse_strict_json(raw, exact=True))
    graded = require_grade(api)
    code, out = cli_grade(cli, path)
    parity = validate_parity(api, code, parse_json(out), raw)
    return {"grade": graded, "cli_parity": parity, "selftest": validate_selftest(run_self_test()),
            "vendor": validate_vendor(ctx["raw"]["vendor"]), "verdict_sha256": sha(raw)}


# ---------------------------------------------------------------------- context


def load_context(root: Path, emit: bool) -> dict:
    """Read the bundle once. With emit set, the old verdict and SHA256SUMS are not used."""
    wanted = expected_inventory() + ["SHA256SUMS"]
    blank = ("vendor/counterfactual_harness/py.typed",)
    files, folders = walk_bundle(root)
    check_inputs(root, [n for n in wanted if n not in blank and not (emit and n in (VERDICT_NAME, "SHA256SUMS"))])
    validate_folders(folders)
    inventory = [n for n in files if n != "SHA256SUMS"]
    if emit:
        inventory = sorted(set(inventory) | {VERDICT_NAME})
    validate_inventory(inventory)
    blobs = {name: read_regular(root.joinpath(name)) for name in inventory if not (emit and name == VERDICT_NAME)}

    def part(prefix: str) -> dict:
        return {n[len(prefix):]: blobs[n] for n in blobs if n.startswith(prefix)}

    raw: dict = {"data": part("data/"), "src": part("src/"), "lean": part("lean/"),
                 "vendor": part("vendor/counterfactual_harness/"), "bundle": blobs}
    validate_vendor(raw["vendor"])
    parsed = {name: parse_json(raw["data"][name]) for name in DATA_JSON if name in raw["data"]}
    return {"root": root, "inventory": inventory, "raw": raw, "json": parsed}


def check_bundle(ctx: dict) -> dict:
    """Manifest, documents, Lean text and receipt, all without help from r4.sh."""
    raw = ctx["raw"]
    receipt = raw["data"][RECEIPT_NAME]
    text = receipt.decode("utf-8")
    documents = {}
    for name in DOCUMENT_PINS:
        documents[name] = validate_document(name, raw["bundle"][name])
        documents[name].update(validate_citation(raw["bundle"][name].decode("utf-8")))
    receipt_report = validate_receipt_text(text)
    receipt_report.update(validate_receipt_pin(receipt))
    return {
        "manifest": validate_manifest(read_regular(ctx["root"].joinpath("SHA256SUMS")), raw["bundle"]),
        "documents": documents,
        "lean_receipt": receipt_report,
        "lean_sources": validate_lean(raw["lean"], receipt_names(text)),
        "lean_hosts": validate_lean_hosts(certified_host_list(ctx["json"]["d1_certified_hosts.json"]), raw["lean"]),
        "lean_antipodal": validate_lean_antipodal(raw["lean"]["SpliceIndexSpectrum/AntipodalSpectrum.lean"]),
    }


GATE_WORDS = ("d1_verdict", "real_score", "decoy_score", "base_score", "perturbed_scores", "control_score",
              "frame_parity")


def check_generator_scope(text: str) -> dict:
    """The generator writes raw witnesses. It may not name the verdict file or any gate field."""
    for word in GATE_WORDS:
        require(word not in text, "GENERATOR_WRITES_SCORES", word)
    return {"gate_fields_written": 0}


def run_guard(ctx: dict) -> dict:
    out = {}
    for name in SRC_FILES:
        source = ctx["raw"]["src"][name]
        check_text_hygiene(source, True)
        guard_source(source.decode("utf-8"), name)
        out[name] = "clean"
    for name in sorted(ctx["raw"]["bundle"]):
        prose = not name.startswith(("vendor/", "lean/"))
        check_text_hygiene(ctx["raw"]["bundle"][name], prose)
    scope = check_generator_scope(ctx["raw"]["src"]["generate_d1_witnesses.py"].decode("utf-8"))
    return {"sources": out, "generator": scope, "files_scanned": len(ctx["raw"]["bundle"])}


def compute_sections(js: dict) -> dict:
    return {
        "single_anchor": validate_single_anchor(js["d1_single_anchor_hosts.json"]),
        "two_independent_anchors": validate_two_anchor(js["d1_two_anchor_hosts.json"]),
        "certified_dependent": validate_certified(js["d1_certified_hosts.json"]),
        "biased_line_witness": validate_line_witness(js["d1_certified_hosts.json"]["hosts"][0]),
        "antipodal": validate_antipodal(js["d1_antipodal_hosts.json"]),
        "rank_two": validate_velocities(js["d1_rank_two_velocities.json"]),
        "corridor_law": corridor_table(js),
        "corridor_routing": validate_routing(js["d1_corridor_routing.json"]),
        "scope_controls": validate_controls(js["d1_negative_controls.json"]),
    }


def verify_all(root: Path, emit: bool) -> tuple:
    ctx = load_context(root, emit)
    guard = run_guard(ctx)
    bundle = {} if emit else check_bundle(ctx)
    js = ctx["json"]
    sections = compute_sections(js)
    verdict, extra = build_verdict(js, sections)
    if emit:
        ch, _, _ = load_harness(root)
        return grade_verdict_object(verdict, ch), verdict
    shipped = validate_verdict_bytes(ctx["raw"]["data"]["d1_verdict.json"], verdict)
    harness = run_harness(ctx)
    harness.update(shipped)
    report: dict = {
        "schema": "d1.verifier_report.v1",
        "status": "PASS",
        "inventory": {"files": len(ctx["inventory"])},
        "ast_guard": guard,
        "router_log": validate_router(js["d1_ant_router_log.json"]),
        "data_sha256": {name: sha(ctx["raw"]["data"][name]) for name in sorted(ctx["raw"]["data"])},
    }
    report.update(bundle)
    report.update(sections)
    report.update(extra)
    report["harness"] = harness
    return report, verdict


# ----------------------------------------------------------------- fault suite

CLEAN_DECODER = (
    "import json\n"
    "class VerificationError(Exception):\n    pass\n"
    "def _reject_json_float(token):\n    raise VerificationError(token)\n"
    "def _reject_json_const(token):\n    raise VerificationError(token)\n"
    "value = json.loads('1', parse_float=_reject_json_float, parse_constant=_reject_json_const)\n"
)


def put(path: tuple, value: Any) -> Any:
    return change(path, lambda _: value)


def change(path: tuple, edit: Any) -> Any:
    def mutate(obj: Any) -> Any:
        node = obj
        for step in path[:-1]:
            node = node[step]
        node[path[-1]] = edit(node[path[-1]])
        return obj

    return mutate


def bump(path: tuple) -> Any:
    return change(path, lambda v: v + 1)


def first_node(tree: Any, kind: str, path: tuple) -> Any:
    """Path to the first node of a kind in an exclusion tree."""
    if tree[0] == kind:
        return path
    if tree[0] != "split":
        return None
    left = first_node(tree[3], kind, path + (3,))
    return left if left is not None else first_node(tree[4], kind, path + (4,))


def study_faults(js: dict) -> list:
    """Rows of (name, kind, clean input, production validator, mutation)."""
    rows: list = []

    def add(name: str, kind: str, base: Any, validator: Any, mutate: Any) -> None:
        rows.append((name, kind, base, validator, mutate))

    hosts = js["d1_certified_hosts.json"]["hosts"]
    line, square, half = hosts[0], hosts[4], hosts[1]
    vc = validate_certified_host

    def without_tree(host: dict, node: tuple) -> tuple:
        return ("tree",) + node

    dead = without_tree(line, first_node(line["tree"], "dead", ()))
    clash = without_tree(half, first_node(half["tree"], "clash", ()))
    solved = without_tree(line, first_node(line["tree"], "solved", ()))
    add("line_weight", "HOST_PATH", line, vc, bump(("W", 0, 0)))
    add("line_edit", "HOST_PATH", line, vc, bump(("D", 3, 1)))
    add("line_readout", "HOST_PATH", line, vc, bump(("C", 0, 0)))
    add("line_index_two", "HOST_INDEX", line, vc, put(("N",), 1))
    add("line_anchor", "HOST_ANCHORS", line, vc, put(("anchors", 2, 0), 3))
    add("line_zero_column", "HOST_ZERO_COLUMN", line, vc, put(("C", 0, 6), 0))
    add("line_zero_row", "HOST_ZERO_ROW", line, vc, change(("C", 4), lambda v: [0] * len(v)))
    add("line_float_like_text", "HOST_SCHEMA", line, vc, put(("W", 0, 0), "-7"))
    add("line_boolean_entry", "HOST_SCHEMA", line, vc, put(("C", 0, 7), False))
    add("line_row_dropped", "HOST_SCHEMA", line, vc, change(("W",), lambda v: v[:-1]))
    add("line_unknown_name", "HOST_NAME", line, vc, put(("name",), "biased_line"))
    add("line_first_drift", "LINE_FIRST_DRIFT", line, validate_line_witness, change(("C",), lambda v: v[1:] + v[:1]))
    add("line_drift_scaled", "LINE_FIRST_DRIFT", line, validate_line_witness,
        change(("C",), lambda v: times(2, v)))
    add("line_max_drift", "LINE_MAX_DRIFT", line, validate_line_witness, change(("C", 12), lambda v: [2 * x for x in v]))
    add("line_early_drift", "LINE_DRIFT", line, validate_line_witness, bump(("W", 0, 1)))
    add("square_edit_rank_two", "HOST_RANK", square, lambda h: edit_rank_is(h, 1), bump(("D", 0, 2)))
    add("line_edit_rank_one", "HOST_RANK", line, lambda h: edit_rank_is(h, 2),
        change(("D",), lambda v: [[x, 0] for x, _ in v]))
    add("cert_multiplier_zero", "CERT_MULTIPLIER", line, vc, put(dead + (1, 0, 0), 0))
    add("cert_multiplier_negative", "CERT_MULTIPLIER", line, vc, put(dead + (1, 0, 0), -5))
    add("cert_fact_removed", "CERT_DEAD", line, vc, change(dead + (1,), lambda v: v[:-1]))
    add("cert_facts_empty", "CERT_DEAD", line, vc, put(dead + (1,), []))
    add("cert_fact_not_valid", "CERT_FACT", line, vc, put(("tree", 3, 3, 1, 0, 2), 1))
    add("cert_weight_changed", "CERT_FACT", line, vc, put(("weights", 0), [1, -3, 1]))
    add("cert_weight_index", "CERT_SCHEMA", line, vc, put(dead + (1, 0, 2), 99))
    add("cert_branch_cut", "CERT_DEAD", line, vc, put(("tree", 4), ["dead", []]))
    add("cert_unknown_node", "CERT_SCHEMA", line, vc, put(("tree", 4), ["assumed", 1, 1]))
    add("cert_wrong_tag", "CERT_BOUND", line, vc, put(solved + (1,), 1))
    add("cert_tag_too_large", "CERT_TAG", line, vc, put(solved + (1,), 3))
    add("cert_tag_row", "CERT_TAG", line, vc, put(("tag",), [0, 0]))
    add("cert_bound_scale", "CERT_BOUND", line, vc, bump(solved + (2, 0, 0)))
    add("cert_clash_row", "CERT_CLASH", half, vc, change(clash + (1,), lambda v: imod(v + 1, 6)))
    add("cert_free_rows", "CERT_SHAPE", line, vc, put(("free_rows",), 5))
    add("cert_pivot_sign", "CERT_PIVOT", line, lambda h: check_certificate(h),
        change(("C", 0), lambda v: [-x for x in v]))
    add("cert_dead_row_span", "CERT_SPAN", half, lambda h: check_certificate(h), put(("W", 0), [-9, 0]))
    whole = js["d1_certified_hosts.json"]
    add("certified_host_missing", "HOST_LIST", whole, validate_certified, change(("hosts",), lambda v: v[1:]))
    add("certified_host_twice", "HOST_LIST", whole, validate_certified, change(("hosts",), lambda v: v + v[:1]))

    anti = js["d1_antipodal_hosts.json"]["hosts"][3]
    va = validate_antipodal_host
    add("antipodal_weight", "ANTIPODAL_WEIGHTS", anti, va, bump(("W", 5)))
    add("antipodal_edit", "ANTIPODAL_EDIT", anti, va, put(("D", 0), 3))
    add("antipodal_readout", "ANTIPODAL_PATH", anti, va, put(("C", 0, 0, 1), 2))
    add("antipodal_end_row", "ANTIPODAL_PATH", anti, va, change(("C", 15), lambda v: [[1, 1], [2, 1]]))
    add("antipodal_output_count", "ANTIPODAL_OUTPUTS", anti, va, change(("C",), lambda v: v[:-1]))
    add("antipodal_zero_row", "ANTIPODAL_ZERO_ROW", anti, va, put(("C", 4), []))
    add("antipodal_zero_coefficient", "ANTIPODAL_SCHEMA", anti, va, put(("C", 4, 0, 1), 0))
    ones = lambda rows: [[[r, 1] for r in range(10)] for _ in rows]
    add("antipodal_all_ones", "ANTIPODAL_READOUT", js["d1_antipodal_hosts.json"], validate_antipodal,
        change(("hosts", 0, "C"), ones))
    add("antipodal_row_doubled", "ANTIPODAL_READOUT", anti, va, change(("C", 6), lambda v: [[r, 2 * c] for r, c in v]))
    add("antipodal_list", "ANTIPODAL_LIST", js["d1_antipodal_hosts.json"], validate_antipodal,
        change(("hosts",), lambda v: v[:-1]))

    one = js["d1_single_anchor_hosts.json"]["hosts"]
    vs = lambda h: validate_single_anchor_host(h, {})
    infinite = next(h for h in one if h["index"] == "inf" and len(h["z"]) == 2)
    two = next(h for h in one if h["index"] == 2)
    single = next(h for h in one if h["index"] == 1 and len(h["z"]) == 2)
    add("single_inf_as_two", "SINGLE_INDEX", infinite, vs, put(("index",), 2))
    add("single_two_as_one", "SINGLE_INDEX", two, vs, put(("index",), 1))
    add("single_one_as_two", "SINGLE_INDEX", single, vs, put(("index",), 2))
    add("single_one_as_true", "SINGLE_INDEX", single, vs, put(("index",), True))
    add("single_family_edit", "SINGLE_NOT_MINIMAL", two, vs, change(("families", 0, "edits", 1), lambda v: [0] * len(v)))
    add("single_family_scale", "SINGLE_NOT_MINIMAL", infinite, vs, change(("families", 2, "q"), lambda v: 5 * v))
    add("single_family_missing", "SINGLE_FAMILY_SIZES", infinite, vs, change(("families",), lambda v: v[:-1]))
    add("single_zero_column", "SINGLE_ZERO_COLUMN", single, vs, put(("C", 0, 0), 0))
    add("single_count", "SINGLE_COUNT", js["d1_single_anchor_hosts.json"], validate_single_anchor,
        change(("hosts",), lambda v: v[:-1]))
    sure = (tuple(two["z"]), tuple(tuple(r) for r in two["C"]))
    add("box_index_one_claim", "BOX_INDEX_ONE", {"index": 2}, lambda o: box_check(sure[0], sure[1], o["index"], BOX),
        put(("index",), 1))
    add("box_index_two_claim", "BOX_INDEX_TWO", {"index": "inf"},
        lambda o: box_check((2, 4), ((1, -1),), o["index"], (-1, 0, 1)), put(("index",), 2))
    tight = tuple(tuple(r) for r in single["C"])
    add("classify_dead_row", "SINGLE_INDEX", {"z": single["z"]},
        lambda o: known_index(tuple(o["z"]), tight, 1), put(("z", 0), -1))

    pair = js["d1_two_anchor_hosts.json"]
    vp = lambda h: validate_two_anchor_host(h, pair["anchors"], {})
    mixed = next(h for h in pair["hosts"] if h["single_indices"] == [1, "inf"])
    add("pair_minimum_for_maximum", "PAIR_MAXIMUM", mixed, vp, put(("index",), 1))
    add("pair_single_index", "PAIR_SINGLE", mixed, vp, put(("single_indices", 0), 2))
    add("pair_family", "PAIR_NOT_MINIMAL", mixed, vp, change(("families", 0, "edits", 0), lambda v: times(0, v)))
    add("pair_dependent_anchors", "PAIR_ANCHORS", pair, validate_two_anchor, put(("anchors",), [[0, 1], [0, 2]]))
    add("pair_count", "PAIR_COUNT", pair, validate_two_anchor, change(("hosts",), lambda v: v[1:]))

    speed = js["d1_rank_two_velocities.json"]["cases"]
    vr = validate_velocity_case
    add("rank_colliding_digits", "RANK_DIGITS", speed[2], vr, put(("v",), [1, 2, 1]))
    add("rank_equal_speeds", "RANK_SECOND_DIRECTION", speed[2], vr, put(("v",), [1, 1, 1]))
    add("rank_first_direction", "RANK_FIRST_DIRECTION", speed[0], vr, put(("u",), [1, 0, 1]))
    add("rank_relation", "RANK_RELATION", speed[0], vr, put(("relation",), [1, -1, -1, 2]))
    add("rank_larger_n", "RANK_DIGITS", speed[0], vr, put(("N",), 5))
    add("rank_list", "RANK_LIST", js["d1_rank_two_velocities.json"], validate_velocities,
        change(("cases",), lambda v: v[::-1]))

    cell = {"host": corridor_hosts(js)[3][0], "index": 4, "b": 2}
    vk = lambda o: corridor_cell(o["host"], o["index"], o["b"])
    add("corridor_capacity_zero", "CORRIDOR_CAPACITY", cell, vk, put(("b",), 0))
    add("corridor_path_broken", "CORRIDOR_ORDER", cell, vk, change(("host", "C"), lambda v: times(0, v)))
    add("corridor_order_equals_index", "CORRIDOR_ORDER", cell, lambda o: claimed_order(o, 2), put(("b",), 3))
    add("corridor_order_equals_overlap", "CORRIDOR_ORDER", dict(cell, b=6), lambda o: claimed_order(o, 4),
        put(("b",), 3))
    add("corridor_overlap_ignored", "CORRIDOR_DIFFERENCE", {"b": 2, "copies": 1},
        lambda o: overlap_guard(cell["host"], o), put(("copies",), 2))

    route = js["d1_corridor_routing.json"]["cases"]
    vq = validate_routing_case
    add("routing_deficit_zero", "ROUTING_DEFICIT", route[1], vq, put(("deficit",), 0))
    add("routing_deficit_partial", "ROUTING_DEFICIT", route[2], vq, put(("deficit",), 3))
    add("routing_shared_channel", "ROUTING_SHARED_CHANNEL", route[1], vq, put(("assignment", 1), [2]))
    add("routing_outside_corridor", "ROUTING_OUTSIDE", route[0], vq,
        change(("assignment",), lambda v: [v[1], v[0], v[2]]))
    add("routing_core_channel", "ROUTING_CORE", route[0], vq, put(("corridors", 0), [1, 3]))
    add("routing_cut", "ROUTING_CUT", route[2], vq, change(("cut_channels",), lambda v: v[1:]))
    add("routing_not_maximal", "ROUTING_NOT_MAXIMAL", route[2], vq, put(("assignment", 1), []))
    add("routing_upstream", "ROUTING_UPSTREAM", js["d1_corridor_routing.json"], validate_routing,
        put(("upstream", "commit"), "0" * 40))
    add("routing_list", "ROUTING_LIST", js["d1_corridor_routing.json"], validate_routing,
        change(("cases",), lambda v: v[:2]))

    ctl = js["d1_negative_controls.json"]
    add("tolerance_zero", "TOLERANCE_EARLY", ctl["tolerance"][3], validate_tolerance_case, put(("tolerance",), 0))
    add("tolerance_wide", "TOLERANCE_NO_FAILURE", ctl["tolerance"][3], validate_tolerance_case,
        put(("tolerance",), 100))
    add("joint_weight", "JOINT_NOT_MINIMAL", ctl["joint_edits"][1], validate_joint_case,
        put(("edits", 0, "weights", 0), "0"))
    add("joint_frozen_readout", "JOINT_NOT_MINIMAL", ctl["joint_edits"][1], validate_joint_case,
        put(("edits", 0, "readout"), ["0", "0"]))
    add("joint_decimal_text", "CONTROL_NUMBER", ctl["joint_edits"][1], validate_joint_case,
        put(("edits", 0, "weights", 0), "0.5"))
    add("span_full_rank", "SPAN_RANK", ctl["non_spanning_positives"], validate_non_spanning,
        put(("anchors", 4), [1, 1, 1]))
    add("span_zero_on_one_side", "SPAN_NOT_PINNED", ctl["non_spanning_positives"], validate_non_spanning,
        put(("anchors", 3), [0, 2, 1]))
    add("unique_same_vector", "UNIQUE_SAME", ctl["non_unique_weights"], validate_non_unique,
        put(("other",), [-3, -3, 6]))
    add("unique_not_realized", "UNIQUE_NOT_REALIZED", ctl["non_unique_weights"], validate_non_unique,
        put(("other",), [-4, -3, 6]))
    add("unique_activation", "UNIQUE_ACTIVATIONS", ctl["non_unique_weights"], validate_non_unique,
        put(("other",), [-5, -2, 7]))
    add("control_list", "CONTROL_LIST", ctl, validate_controls, change(("tolerance",), lambda v: v[1:]))
    return rows


def edit_rank_is(host: dict, wanted: int) -> dict:
    require(rank(host["D"]) == wanted, "HOST_RANK")
    return {"rank": wanted}


def known_index(z: tuple, readout: tuple, wanted: Any) -> dict:
    require(classify(z, readout, {}) == wanted, "SINGLE_INDEX")
    return {"index": wanted}


def claimed_order(cell: dict, claim: int) -> dict:
    require(measured_order(cell["host"], cell["index"], cell["b"]) == claim, "CORRIDOR_ORDER")
    return {"order": claim}


def overlap_guard(host: dict, setting: dict) -> dict:
    """Copies of the whole edit overlap on every row. More than b of them break the difference rule."""
    b = setting["b"]
    family = [host["D"]] * (b * setting["copies"])
    require(row_overlap(family) <= b, "CORRIDOR_DIFFERENCE")
    return {"overlap": row_overlap(family)}


def bundle_faults(ctx: dict, ch: Any, verdict: dict) -> list:
    js, raw = ctx["json"], ctx["raw"]
    rows: list = []

    def add(name: str, kind: str, base: Any, validator: Any, mutate: Any) -> None:
        rows.append((name, kind, base, validator, mutate))

    grade = lambda v: grade_verdict_object(v, ch)
    add("verdict_decoy_wins", "GATE_DECOY", verdict, grade, put(("gates", "decoy_collapse", "decoy_score"), "1/2"))
    add("verdict_equivariance", "GATE_EQUIVARIANCE", verdict, grade,
        put(("gates", "equivariance", "perturbed_scores", "input_basis"), "1/2"))
    add("verdict_control", "GATE_POSITIVE_CONTROL", verdict, grade,
        put(("gates", "positive_control", "control_score"), "0"))
    add("verdict_frames", "GATE_FRAME_PARITY", verdict, grade, bump(("gates", "frame_parity", "actual_count")))
    shipped = raw["data"]["d1_verdict.json"]
    vv = lambda b: validate_verdict_bytes(b, verdict)
    add("verdict_spacing", "VERDICT_BYTES", shipped, vv, lambda b: b.replace(b'":', b'": '))
    add("verdict_value", "VERDICT_MISMATCH", shipped, vv, lambda b: b.replace(b'"chance":"0"', b'"chance":"1"'))
    decoys = run_decoys(js, DECOYS)
    add("decoy_survives", "DECOY_NOT_DEFEATED", decoys, validate_decoys, put(("pair_checks", "correct"), 3))
    add("decoy_not_evaluated", "DECOY_NOT_LIVE", decoys, validate_decoys, put(("pair_checks", "live"), 0))
    add("decoy_missing", "DECOY_SET", decoys, validate_decoys,
        lambda d: {k: v for k, v in d.items() if k != "single_checks"})
    add("decoy_one_sided_controls", "DECOY_CONTROLS", decoys, validate_decoys,
        put(("anchor_by_anchor", "controls_true"), 648))
    # Each shortcut is replaced by a constant answer and the whole decoy run is repeated.
    vd = lambda table: validate_decoys(run_decoys(js, table))
    for name, kind, constant in (
        ("anchor_by_anchor", "DECOY_BLIND", False), ("anchor_by_anchor", "DECOY_NOT_DEFEATED", True),
        ("single_checks", "DECOY_NOT_DEFEATED", False), ("single_checks", "DECOY_BLIND", True),
        ("pair_checks", "DECOY_NOT_DEFEATED", False), ("pair_checks", "DECOY_BLIND", True),
    ):
        add("decoy_" + name + ("_always_true" if constant else "_always_false"), kind, DECOYS, vd,
            put((name,), lambda host, argument, answer=constant: answer))
    add("decoy_anchor_dead_rows_ignored", "DECOY_BLIND", DECOYS, vd, put(("anchor_by_anchor",), without_dead_rows))
    arm = evaluate_arm(move_input, js)
    add("arm_identity_counted", "EQUIV_VACUOUS", arm, validate_arm, put(("unmoved",), 17))
    add("arm_half_move_counted", "EQUIV_HALF_MOVE", arm, validate_arm, put(("half_moved",), 1))
    add("arm_move_fails", "EQUIV_MOVE_FAILS", arm, validate_arm, put(("moved",), 16))
    add("arm_base_fails", "EQUIV_BASE_FAILS", arm, validate_arm, put(("base",), 16))
    add("arm_not_live", "EQUIV_NOT_LIVE", arm, validate_arm, put(("live",), 0))
    frames = [("a", str(i), True) for i in range(FRAME_EXPECTED)]
    add("frame_twice", "FRAME_DUPLICATE", frames, validate_frames, lambda f: f[:-1] + f[:1])
    add("frame_missing", "FRAME_COUNT", frames, validate_frames, lambda f: f[:-1])

    log = js["d1_ant_router_log.json"]
    add("router_extra_field", "ROUTER_SCHEMA", log, validate_router, lambda o: dict(o, prompt="text"))
    add("router_schema", "ROUTER_SCHEMA", log, validate_router, put(("schema",), "other"))
    add("router_clean_room", "ROUTER_CLEAN_ROOM", log, validate_router, put(("clean_room",), 1))
    add("router_scope", "ROUTER_SCOPE", log, validate_router, put(("scope",), "other"))
    add("router_digest", "ROUTER_TASK_DIGEST", log, validate_router, put(("task_sha256",), "0" * 64))
    names = ctx["inventory"]
    add("inventory_extra", "INVENTORY_MISMATCH", names, validate_inventory, lambda v: sorted(v + ["src/extra.py"]))
    add("inventory_missing", "INVENTORY_MISMATCH", names, validate_inventory, lambda v: v[1:])
    add("inventory_test_python", "INVENTORY_TEST_NAME", names, validate_inventory,
        lambda v: v + ["vendor/counterfactual_harness/test_core.py"])
    add("inventory_test_shell", "INVENTORY_TEST_NAME", names, validate_inventory, lambda v: v + ["test_all.sh"])
    file_at = lambda p: {"name": need_regular(p).name}
    add("inventory_device", "INVENTORY_NOT_REGULAR", ctx["root"].joinpath("README.md"), file_at,
        lambda _: Path("/dev/null"))
    add("inventory_folder_for_file", "INVENTORY_NOT_REGULAR", ctx["root"].joinpath("SHA256SUMS"), file_at,
        lambda _: ctx["root"].joinpath("data"))
    vendor = raw["vendor"]
    add("vendor_byte", "VENDOR_DIGEST", vendor, validate_vendor, change(("core.py",), lambda b: b + b"\n"))
    add("vendor_file", "VENDOR_FILE_SET", vendor, validate_vendor,
        lambda d: {k: v for k, v in d.items() if k != "LICENSE"})
    sums = read_regular(ctx["root"].joinpath("SHA256SUMS"))
    vm = lambda b: validate_manifest(b, raw["bundle"])
    add("manifest_digest", "MANIFEST_DIGEST", sums, vm,
        lambda b: (b"1" if b[:1] == b"0" else b"0") + b[1:])
    add("manifest_line_dropped", "MANIFEST_FILE_SET", sums, vm, lambda b: b[b.find(b"\n") + 1:])
    add("manifest_no_newline", "MANIFEST_LINE_END", sums, vm, lambda b: b[:-1])
    add("manifest_traversal", "MANIFEST_LINE", sums, vm, lambda b: b"0" * 64 + b"  ../x\n" + b)

    readme = raw["bundle"]["README.md"]
    add("readme_pin", "DOC_PIN", readme, lambda b: validate_document("README.md", b), lambda b: b + b"\n")
    add("theorem_pin", "DOC_PIN", raw["bundle"]["THEOREM_AND_PROOFS.md"],
        lambda b: validate_document("THEOREM_AND_PROOFS.md", b), lambda b: b[1:])
    prose = readme.decode("utf-8")
    add("readme_wrong_title", "DOC_WRONG_TITLE", prose, validate_citation,
        lambda t: t + "Functional degrees of " + "ReLU networks\n")
    add("readme_title_missing", "DOC_CITATION", prose, validate_citation, lambda t: t.replace(CITED_TITLE, "A paper"))
    add("hygiene_crlf", "HYGIENE_CRLF", readme, hygiene, lambda b: b.replace(b"\n", b"\r\n"))
    add("hygiene_final_newline", "HYGIENE_NO_LF", readme, hygiene, lambda b: b[:-1])
    add("hygiene_dash", "HYGIENE_EM_DASH", readme, hygiene, lambda b: b + "a \u2014 b\n".encode("utf-8"))
    add("hygiene_host_path", "HYGIENE_HOST_PATH", readme, hygiene,
        lambda b: b + ("\x2fUs" + "ers\x2fname\n").encode("ascii"))
    add("hygiene_internal_label", "HYGIENE_INTERNAL_LABEL", readme, hygiene, lambda b: b + b"Tand" + b"em log\n")
    add("hygiene_utf8", "HYGIENE_UTF8", readme, hygiene, lambda b: b"\xff" + b)
    scope = raw["src"]["generate_d1_witnesses.py"].decode("utf-8")
    add("generator_writes_score", "GENERATOR_WRITES_SCORES", scope, check_generator_scope,
        lambda t: t + 'X = "real_score"\n')
    vj = lambda b: {"value": parse_json(b)}
    add("json_float", "FLOAT_FORBIDDEN", b'{"a":1}\n', vj, lambda b: b'{"a":1.0}\n')
    add("json_exponent", "FLOAT_FORBIDDEN", b'{"a":1}\n', vj, lambda b: b'{"a":1e3}\n')
    add("json_nan", "JSON_CONSTANT", b'{"a":1}\n', vj, lambda b: b'{"a":NaN}\n')
    add("json_infinity", "JSON_CONSTANT", b'{"a":1}\n', vj, lambda b: b'{"a":-Infinity}\n')
    add("json_duplicate_key", "JSON_DUPLICATE_KEY", b'{"a":1}\n', vj, lambda b: b'{"a":1,"a":1}\n')
    add("json_syntax", "JSON_SYNTAX", b'{"a":1}\n', vj, lambda b: b'{"a":1\n')
    add("json_crlf", "JSON_CRLF", b'{"a":1}\n', vj, lambda b: b'{"a":1}\r\n')
    add("json_final_newline", "JSON_NO_TRAILING_LF", b'{"a":1}\n', vj, lambda b: b'{"a":1}')
    api = {"final_score": "1.000000000000", "verdict_sha256": sha(shipped)}
    vy = lambda o: validate_parity({"final_score": "1.000000000000"}, o["code"], o["report"], shipped)
    add("parity_exit", "PARITY_EXIT", {"code": 0, "report": api}, vy, put(("code",), 1))
    add("parity_score", "PARITY_MISMATCH", {"code": 0, "report": api}, vy,
        put(("report", "final_score"), "0.500000000000"))
    selftest = {"faults_planted": 13, "faults_rejected": 13, "all_passed": True}
    add("harness_selftest", "HARNESS_SELFTEST", selftest, validate_selftest, put(("faults_rejected",), 12))
    return rows


def without_dead_rows(host: dict, claim: Any) -> bool:
    """The anchor-by-anchor shortcut with negative preactivations read as zero, on hosts with two rows."""
    if len(host["W"]) != 2:
        return decoy_anchor_by_anchor(host, claim)
    flat = [[relu(dot(w, a)) for a in host["anchors"]] for w in host["W"]]
    return decoy_anchor_by_anchor({"anchors": [[1, 0], [0, 1]], "W": flat, "C": host["C"]}, claim)


def hygiene(raw: Any) -> dict:
    check_text_hygiene(raw, True)
    return {"clean": True}


def lean_faults(ctx: dict) -> list:
    raw = ctx["raw"]
    lean = raw["lean"]
    rows: list = []

    def add(name: str, kind: str, base: Any, validator: Any, mutate: Any) -> None:
        rows.append((name, kind, base, validator, mutate))

    receipt = raw["data"][RECEIPT_NAME]
    text = receipt.decode("utf-8")
    order = receipt_names(text)
    add("receipt_choice", "RECEIPT_FORBIDDEN_AXIOM", text, validate_receipt_text,
        lambda t: t.replace("[propext, Quot.sound]", "[propext, Classical.choice, Quot.sound]", 1))
    add("receipt_other_axiom", "RECEIPT_AXIOM_SET", text, validate_receipt_text,
        lambda t: t.replace("[propext, Quot.sound]", "[propext, extra, Quot.sound]", 1))
    add("receipt_short", "RECEIPT_COUNT", text, validate_receipt_text, lambda t: t[t.find("\n") + 1:])
    add("receipt_repeat", "RECEIPT_DUPLICATE_NAME", text, validate_receipt_text,
        lambda t: t[:t.find("\n") + 1] + t)
    add("receipt_free_text", "RECEIPT_LINE_FORMAT", text, validate_receipt_text, lambda t: "all good\n" + t)
    add("receipt_line_end", "RECEIPT_LINE_END", text, validate_receipt_text, lambda t: t[:-1])
    add("receipt_pin", "RECEIPT_PIN", receipt, validate_receipt_pin, lambda b: b[1:])

    defs = lean["SpliceIndexSpectrum/Defs.lean"]
    vl = lambda b: validate_lean_source("SpliceIndexSpectrum/Defs.lean", b, order)
    for name, line in (
        ("sorry", "theorem x : 1 = 2 := sorry\n"), ("axiom", "axiom x : 1 = 2\n"),
        ("choice", "example := @Classical.choice\n"), ("native", "example : 1 = 1 := by native_decide\n"),
        ("option", "set_option maxHeartbeats 0\n"), ("macro", "macro x : term => `(1)\n"),
        ("float", "def x : Float := 1\n"), ("eval", "#eval 1\n"), ("string", 'def x := "a"\n'),
        ("partial", "partial def x : Nat := x\n"), ("implemented", "@[implemented_by x] def y := 1\n"),
    ):
        add("lean_" + name, "LEAN_BANNED_TOKEN", defs, vl, lambda b, extra=line: b + extra.encode("utf-8"))
    add("lean_quoted_name", "LEAN_QUOTED_NAME", defs, vl, lambda b: b + "def \u00aba b\u00bb := 1\n".encode("utf-8"))
    add("lean_comment", "LEAN_COMMENT", defs, vl, lambda b: b + b"/- open\n")
    add("lean_import", "LEAN_IMPORT", defs, vl, lambda b: b"import Foo\n" + b)
    add("lean_crlf", "LEAN_CRLF", defs, vl, lambda b: b.replace(b"\n", b"\r\n"))
    umbrella = lean["SpliceIndexSpectrum.lean"]
    add("lean_umbrella", "LEAN_IMPORT", umbrella, lambda b: validate_lean_source("SpliceIndexSpectrum.lean", b, order),
        lambda b: b.replace(b"import SpliceIndexSpectrum.Trichotomy\n", b""))
    axioms = lean["VerifyAxioms.lean"]
    vx = lambda b: validate_lean_source("VerifyAxioms.lean", b, order)
    add("lean_axiom_line_dropped", "LEAN_AXIOM_ORDER", axioms, vx,
        lambda b: b.replace(b"#print axioms SpliceIndex.spectrum\n", b""))
    add("lean_axiom_line_commented", "LEAN_AXIOM_ORDER", axioms, vx,
        lambda b: b.replace(b"#print axioms SpliceIndex.spectrum\n", b"-- #print axioms SpliceIndex.spectrum\n"))
    add("lean_audit_import", "LEAN_IMPORT", lean["CheckSignatures.lean"], validate_audit_imports,
        lambda b: b"import Foo\n" + b)
    add("lean_audit_targets", "LEAN_AUDIT_TARGETS", lean["CheckSignatures.lean"], validate_audit_imports,
        lambda b: b.replace(b'IO.FS.readFile "VerifyAxioms.lean"', b'IO.FS.readFile "Other.lean"'))
    lake = lean["lakefile.toml"]
    add("lake_warning_commented", "LEAN_WARNINGS", lake, validate_lake_config,
        lambda b: b.replace(b"warningAsError = true", b"# warningAsError = true"))
    add("lake_implicit", "LEAN_AUTO_IMPLICIT", lake, validate_lake_config,
        lambda b: b.replace(b"autoImplicit = false", b"autoImplicit = true"))
    add("lake_extra_option", "LEAN_CONFIG", lake, validate_lake_config,
        lambda b: b.replace(b"warningAsError = true\n", b"warningAsError = true\nweak.x = true\n"))
    add("lean_extra_file", "LEAN_FILE_SET", list(lean), validate_lean_files,
        lambda v: v + ["SpliceIndexSpectrum/Extra.lean"])
    add("lean_tree_pin", "LEAN_TREE_PIN", lean, validate_lean_tree, change(("VerifyAxioms.lean",), lambda b: b + b"\n"))
    hosts = ctx["json"]["d1_certified_hosts.json"]["hosts"]
    add("lean_antipodal_formula", "LEAN_ANTIPODAL_FORMULA", lean["SpliceIndexSpectrum/AntipodalSpectrum.lean"],
        validate_lean_antipodal, lambda b: b.replace(b"+1,-2)", b"+1,-1)"))
    add("lean_host_weight", "LEAN_HOST_MISMATCH", hosts, lambda h: validate_lean_hosts(h, lean), bump((0, "W", 2, 1)))
    add("lean_host_readout", "LEAN_HOST_MISMATCH", hosts, lambda h: validate_lean_hosts(h, lean), bump((4, "C", 1, 0)))
    return rows


def fault_table() -> list:
    """Each row pairs a clean snippet with a banned one. Both go through the production guard."""
    rows: list = []

    def probe(name: str, kind: str, clean: str, planted: str) -> None:
        rows.append(("ast_" + name, kind, clean, guard_source, lambda _: planted))

    head = "import json\n"
    probe("loads_parse_float_none", "AST_JSON_DECODER", CLEAN_DECODER, head + 'json.loads("0.5", parse_float=None)\n')
    probe("loads_alias", "AST_JSON_DECODER", CLEAN_DECODER, CLEAN_DECODER + "decode = json.loads\n")
    probe("json_alias_object", "AST_JSON_DECODER", CLEAN_DECODER, CLEAN_DECODER + "j = json\n")
    probe("star_kwargs", "AST_STAR_KWARGS", "reader(handle)\n", "reader(handle, **options)\n")
    probe("reject_rebound", "AST_REJECT_REBIND", CLEAN_DECODER, CLEAN_DECODER + "_reject_json_float = str\n")
    probe("reject_shadowed", "AST_REJECT_REBIND", CLEAN_DECODER,
          CLEAN_DECODER + "def f(_reject_json_const):\n    return 1\n")
    probe("reject_returns", "AST_REJECT_REBIND", CLEAN_DECODER,
          CLEAN_DECODER.replace("    raise VerificationError(token)\ndef _reject_json_const",
                                "    return 0\ndef _reject_json_const"))
    probe("builtins_pow", "AST_BANNED_NAME", "p = f\n", "p = __builtins__.pow\n")
    probe("literal_eval", "AST_BANNED_NAME", "import ast\nast.parse('1')\n", 'import ast\nast.literal_eval("0.5")\n')
    probe("path_stat", "AST_BANNED_NAME", 'Path(".").resolve()\n', 'Path(".").stat()\n')
    probe("path_getmtime", "AST_BANNED_NAME", "import os\nx = os.path.basename('a')\n",
          "import os\nx = os.path.getmtime('a')\n")
    probe("getattr", "AST_BANNED_NAME", "x = a.b\n", "x = getattr(a, 'b')\n")
    probe("eval", "AST_BANNED_NAME", "x = int('1')\n", "x = eval('1')\n")
    probe("sys_modules", "AST_BANNED_NAME", "import sys\nsys.path\n", "import sys\nsys.modules['json']\n")
    probe("float_call", "AST_BANNED_NAME", "x = int('1')\n", "x = float('1')\n")
    probe("dunder_truediv", "AST_BANNED_NAME", "x = a.b(c)\n", "x = a.__truediv__(c)\n")
    probe("division", "AST_DIV", "x = a // b\n", "x = a / b\n")
    probe("power", "AST_POW", "x = a * a\n", "x = a ** 2\n")
    probe("modulo", "AST_MOD", "x = divmod(a, 2)[1]\n", "x = a.b % 2\n")
    probe("aug_modulo", "AST_MOD", "x -= 2\n", "x %= 2\n")
    probe("aug_division", "AST_AUG_DIV_POW", "x //= 2\n", "x /= 2\n")
    probe("aug_power", "AST_AUG_DIV_POW", "x *= 2\n", "x **= 2\n")
    probe("float_literal", "FLOAT_FORBIDDEN", "x = 1\n", "x = 0.5\n")
    probe("complex_literal", "FLOAT_FORBIDDEN", "x = 1\n", "x = 1j\n")
    probe("bare_assert", "AST_ASSERT", "require(x)\n", "assert x\n")
    probe("aliased_json", "AST_IMPORT", "import json\n", "import json as j\n")
    probe("wildcard", "AST_IMPORT", "from pathlib import Path\n", "from pathlib import *\n")
    probe("import_time", "AST_IMPORT", "import io\n", "import time\n")
    probe("import_random", "AST_IMPORT", "import io\n", "import random\n")
    probe("from_json", "AST_IMPORT", "import json\n", "from json import dumps\n")
    probe("format_spec", "AST_CLOSED_WORLD", 'x = f"{a}"\n', 'x = f"{a:.0f}"\n')
    probe("syntax", "AST_SYNTAX", "x = 1\n", "x = (\n")
    probe("crlf", "AST_CRLF", "x = 1\n", "x = 1\r\n")
    return rows


def verify_r9_ast_regressions(ctx: dict) -> int:
    """Edits of the two real source files that the guard must refuse. The clean files pass in run_guard."""
    gen = "generate_d1_witnesses.py"
    ver = "verify_d1_splice_index.py"
    text = {name: ctx["raw"]["src"][name].decode("utf-8") for name in SRC_FILES}
    both = (
        ("fstring_float", '\n_s = f"{9007199254740993:.0f}"\n'),
        ("utf7_mod", "\ndef _f(a: int, p):\n    return a % p\n_s = _f(str(b'+ACU-.0f', 'utf-7'), 9007199254740993)\n"),
        ("percent_text", '\n_s = "%.17g"\n'),
        ("forward_ascii", "\n_v = ascii(1)\nascii = 1\n"),
        ("path_flavour", '\n_x = Path(".")._flavour.pathmod.getmtime("README.md")\n'),
        ("attribute_store", "\ndef _s(c):\n    c.value = 0\n"),
        ("attribute_delete", "\ndef _s(c):\n    del c.value\n"),
        ("chr_call", "\n_c = chr(37)\n"),
        ("import_time", "\nimport time\n"),
        ("import_random", "\nimport random\n"),
        ("math_sqrt", "\nfrom math import sqrt\n"),
        ("math_module", "\nimport math\n"),
        ("fractions_math", "\nfrom fractions import math\n"),
        ("open_call", "\n_h = open('README.md')\n"),
        ("print_call", "\nprint(1)\n"),
        ("hash_call", "\n_h = hash('a')\n"),
        ("id_call", "\n_h = id(1)\n"),
        ("walrus", "\n_x = (y := 1)\n"),
        ("global_statement", "\ndef _g():\n    global ROOT\n    ROOT = 1\n"),
        ("second_class", "\nclass _C(Exception):\n    pass\n"),
        ("class_meta", "\nclass _C(metaclass=dict):\n    pass\n"),
        ("decorator", "\n@list\ndef _d():\n    return 1\n"),
        ("bare_annotation", "\nbytes: int\n_v = bytes([37])\n"),
        ("star_argument", "\ndef _a(*v):\n    return v\n"),
        ("nested_scope", "\ndef _o():\n    def _i(ascii):\n        return ascii\n    return ascii(1)\n"),
        ("lstat_elsewhere", "\n_m = os.lstat('README.md').st_mode\n"),
        ("import_stat", "\nfrom stat import S_ISREG\n"),
        ("str_encoding", "\n_s = str(b'a', 'utf-7')\n"),
        ("decode_utf7", "\n_s = b'+ACU-.0f'.decode('utf-7')\n"),
        ("sys_path_insert", "\nsys.path.insert(0, 'x')\n"),
        ("stdout_store", "\nsys.stdout = 1\n"),
    )
    probes = [(label, name, text[name] + extra) for label, extra in both for name in SRC_FILES]

    def swap(label: str, name: str, old: str, new: str) -> None:
        require(old in text[name], "FAULT_NOT_PLANTED", label)
        probes.append((label, name, text[name].replace(old, new, 1)))

    swap("exact_false", ver, "ch.parse_strict_json(raw, exact=True)", "ch.parse_strict_json(raw, exact=False)")
    swap("exact_missing", ver, "ch.parse_strict_json(raw, exact=True)", "ch.parse_strict_json(raw)")
    swap("live_guard_snippet", ver, 'guard_source(source.decode("utf-8"), name)', 'guard_source("x = 1\\n", "snippet")')
    swap("tree_rebound", ver, "    parent_map: dict = {}\n", '    tree = ast.parse(text)\n    parent_map: dict = {}\n')
    swap("tree_body_edit", ver, "    parent_map: dict = {}\n", "    tree.body.pop()\n    parent_map: dict = {}\n")
    swap("counter_reset", ver, "    before = live_count(\"arm\")\n",
         "    before = live_count(\"arm\")\n    _LIVE_EVAL_COUNTERS[\"arm\"] = 0\n")
    swap("lstat_time", ver, "os.lstat(path).st_mode", "os.lstat(path).st_mtime")
    swap("lstat_removed", ver, "return stat.S_ISREG(os.lstat(path).st_mode)", "return True")
    swap("loads_without_float_hook", ver, "            parse_float=_reject_json_float,\n", "")
    swap("float_hook_returns", ver, 'raise VerificationError("FLOAT_FORBIDDEN", "binary number in JSON: " + token[:40])',
         "return 0")
    probes.append(("type_three_arguments", ver, text[ver] + '\n_C = type(type(1))("C", (), {})\n'))
    probes.append(("parse_eval_mode", ver, text[ver] + '\n_x = ast.parse("0.5", mode="eval")\n'))
    probes.append(("body_pop", ver, text[ver] + "\ndef _s(n):\n    return n.body.pop()\n"))
    probes.append(("generator_loads", gen, text[gen] + "\n_x = json.loads('1')\n"))
    for label, name, planted in probes:
        try:
            guard_source(planted, name)
        except VerificationError as exc:
            require(exc.kind.startswith("AST_") or exc.kind == "FLOAT_FORBIDDEN", "WRONG_FAULT_KIND", label)
            continue
        raise VerificationError("FAULT_NOT_CAUGHT", name + " " + label)
    return len(probes)


def leaf_paths(node: Any, prefix: tuple) -> list:
    if isinstance(node, dict):
        return [p for key in sorted(node) for p in leaf_paths(node[key], prefix + (key,))]
    if isinstance(node, list):
        return [p for i, item in enumerate(node) for p in leaf_paths(item, prefix + (i,))]
    return [prefix]


def tamper_every_leaf(verdict: dict) -> int:
    """Change each value of the verdict in turn. The shipped-file check must reject every one."""
    paths = leaf_paths(verdict, ())
    for path in paths:
        bad = change(path, lambda v: v + 1 if is_int(v) else v + "0")(copy.deepcopy(verdict))
        try:
            validate_verdict_bytes(compact(bad), verdict)
        except VerificationError as exc:
            require(exc.kind == "VERDICT_MISMATCH", "WRONG_FAULT_KIND", exc.kind)
            continue
        raise VerificationError("FAULT_NOT_CAUGHT", "verdict leaf")
    return len(paths)


def run_faults(root: Path) -> dict:
    ctx = load_context(root, False)
    run_guard(ctx)
    probes = verify_r9_ast_regressions(ctx)
    check_bundle(ctx)
    js = ctx["json"]
    verdict, _ = build_verdict(js, compute_sections(js))
    validate_verdict_bytes(ctx["raw"]["data"]["d1_verdict.json"], verdict)
    leaves = tamper_every_leaf(verdict)
    ch, _, _ = load_harness(root)
    rows = study_faults(js) + bundle_faults(ctx, ch, verdict) + lean_faults(ctx) + fault_table()
    require(len({r[0] for r in rows}) == len(rows), "FAULT_NAMES")
    results = []
    for name, kind, base, validator, mutate in rows:
        # Paired twins: the same validator accepts the clean input and rejects the planted one.
        try:
            out = validator(copy.deepcopy(base))
        except VerificationError as exc:
            raise VerificationError("CLEAN_TWIN_FAILED", f"{name}: {exc.kind} {exc.message}") from None
        require(out is not None, "CLEAN_TWIN_FAILED", name)
        planted = mutate(copy.deepcopy(base))
        try:
            validator(planted)
        except VerificationError as exc:
            require(exc.kind == kind, "WRONG_FAULT_KIND", f"{name}: expected {kind}, got {exc.kind} {exc.message}")
        else:
            raise VerificationError("FAULT_NOT_CAUGHT", name)
        results.append({"name": name, "kind": kind})
    return {
        "schema": "d1.fault_report.v1",
        "status": "PASS",
        "faults_total": len(rows),
        "faults_passed": len(results),
        "clean_twins_passed": len(results),
        "distinct_kinds": len({r["kind"] for r in results}),
        "source_edits_refused": probes,
        "verdict_leaves_tampered": leaves,
        "results": results,
    }


# ------------------------------------------------------------------------- main


def inside_bundle(target: Path, root: Path) -> bool:
    resolved = target.resolve()
    for node in [resolved] + list(resolved.parents):
        if node == root or (node.exists() and os.path.samefile(node, root)):
            return True
    return False


def check_output(target: Path, root: Path) -> None:
    """The output must be a new name or a plain file that shares no inode with the bundle. Nothing is opened."""
    try:
        require(target.parent.is_dir(), "OUTPUT_PARENT", "the output folder does not exist")
        require(not inside_bundle(target.parent, root), "OUTPUT_INSIDE_BUNDLE", "the bundle is read-only")
        require(not target.is_symlink(), "OUTPUT_SYMLINK", "the output is a symlink")
        if target.exists():
            require(is_regular_file(target), "OUTPUT_NOT_REGULAR", "the output exists and is not a regular file")
            # samefile compares device and inode, so a hard link from outside is found.
            require(not any(is_regular_file(p) and os.path.samefile(p, target) for p in root.rglob("*")),
                    "OUTPUT_INSIDE_BUNDLE", "the output is a hard link to a bundle file")
    except OSError:
        raise VerificationError("OUTPUT_PARENT", "the output path cannot be examined") from None


def write_outside(target: Path, root: Path, payload: Any) -> None:
    """Write a new file next to the target, then rename it over the target. No existing file is opened."""
    check_output(target, root)
    folder = target.parent.resolve()
    for n in range(100):
        fresh = folder.joinpath(f".d1_verdict.{n}.tmp")
        if fresh.name == target.name:
            continue
        try:
            handle = fresh.open("xb")
        except OSError:
            continue
        try:
            with handle:
                handle.write(payload)
            check_output(target, root)
            fresh.replace(folder.joinpath(target.name))
        except OSError:
            fresh.unlink()
            raise VerificationError("OUTPUT_WRITE", "the output could not be written") from None
        except VerificationError:
            fresh.unlink()
            raise
        return
    raise VerificationError("OUTPUT_WRITE", "no new file can be created in the output folder")


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description="Exact read-only verifier for the splice-index study.")
    parser.add_argument("--fault-test", action="store_true", help="run the planted fault suite")
    parser.add_argument("--out-verdict", help="also write the recomputed verdict outside the bundle")
    parser.add_argument("--emit-verdict", action="store_true",
                        help="recompute and grade the verdict from the raw witnesses and print only that")
    args = parser.parse_args(argv)
    try:
        require(sum(1 for on in (args.fault_test, args.emit_verdict, args.out_verdict is not None) if on) <= 1,
                "ARGUMENTS", "use at most one option")
        if args.out_verdict is not None:
            check_output(Path(args.out_verdict), ROOT)
        if args.fault_test:
            report = run_faults(ROOT)
        else:
            report, verdict = verify_all(ROOT, args.emit_verdict)
            if args.emit_verdict:
                sys.stdout.write(compact(verdict).decode("utf-8"))
                return 0
            if args.out_verdict is not None:
                write_outside(Path(args.out_verdict), ROOT, compact(verdict))
    except VerificationError as exc:
        sys.stdout.write(canonical({"status": "FAIL", "kind": exc.kind, "message": exc.message}))
        return 2 if exc.kind == NO_INPUT else 1
    except Exception as exc:
        sys.stdout.write(canonical({"status": "FAIL", "kind": "UNEXPECTED", "message": type(exc).__name__}))
        return 1
    sys.stdout.write(canonical(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
