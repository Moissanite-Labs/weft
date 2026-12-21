#!/usr/bin/env python3
"""Tests for the cross-oracle independence gate helpers.

The audit module imports `weft.runtime.ic`, which needs numpy. The helpers
under test do not, so the import is stubbed and this file runs on the
standard library alone.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import types
import unittest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def _load_audit():
    stubs = {}
    for name in ("weft", "weft.runtime", "weft.runtime.ic"):
        stub = types.ModuleType(name)
        stubs[name] = sys.modules.get(name)
        sys.modules[name] = stub
    ic = sys.modules["weft.runtime.ic"]
    for attr in (
        "FlatCombinatorVM",
        "deserialize_graph_bcp",
        "run_combinator_self_test",
        "serialize_graph_bcp",
        "verify_execution",
        "verify_execution_record",
    ):
        setattr(ic, attr, object)
    try:
        spec = importlib.util.spec_from_file_location(
            "weft_t5_cross_oracle_audit_under_test",
            HERE / "weft_t5_cross_oracle_audit.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, previous in stubs.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


audit = _load_audit()
skeleton = audit.alpha_skeleton_sha256
imports = audit.imported_top_level_modules


class SkeletonRenameTest(unittest.TestCase):
    def test_plain_variable_rename(self):
        self.assertEqual(skeleton("x = 1\nprint(x)\n"), skeleton("y = 1\nprint(y)\n"))

    def test_class_rename(self):
        self.assertEqual(
            skeleton("class Foo:\n    pass\n\nprint(Foo)\n"),
            skeleton("class Bar:\n    pass\n\nprint(Bar)\n"),
        )

    def test_async_function_rename(self):
        self.assertEqual(
            skeleton("async def fetch():\n    return 1\n"),
            skeleton("async def load():\n    return 1\n"),
        )

    def test_except_name_rename(self):
        self.assertEqual(
            skeleton("try:\n    pass\nexcept ValueError as e:\n    print(e)\n"),
            skeleton("try:\n    pass\nexcept ValueError as err:\n    print(err)\n"),
        )

    def test_global_rename(self):
        self.assertEqual(
            skeleton("x = 1\n\ndef f():\n    global x\n    x = 2\n"),
            skeleton("y = 1\n\ndef f():\n    global y\n    y = 2\n"),
        )

    def test_nonlocal_rename(self):
        self.assertEqual(
            skeleton("def outer():\n    x = 1\n    def inner():\n        nonlocal x\n        x = 2\n"),
            skeleton("def outer():\n    y = 1\n    def inner():\n        nonlocal y\n        y = 2\n"),
        )

    def test_different_binding_still_differs(self):
        self.assertNotEqual(
            skeleton("x = 1\ny = 2\nprint(x)\n"),
            skeleton("x = 1\ny = 2\nprint(y)\n"),
        )

    def test_non_string_source(self):
        for bad in (123, None, b"x = 1\n"):
            with self.assertRaises(TypeError):
                skeleton(bad)


class ImportedModulesTest(unittest.TestCase):
    def test_top_of_file_import(self):
        self.assertEqual(imports("import numpy\n\ndef f():\n    pass\n"), {"numpy"})

    def test_from_import_and_nested_import(self):
        src = "from weft.runtime.ic import FlatCombinatorVM\n\ndef f():\n    import numpy as np\n"
        self.assertEqual(imports(src), {"weft", "numpy"})

    def test_relative_import_name(self):
        self.assertEqual(imports("from . import sibling\n"), {"sibling"})
        self.assertEqual(imports("from .helpers import thing\n"), {"helpers"})

    def test_dynamic_import(self):
        self.assertEqual(imports('m = __import__("weft.runtime.ic")\n'), {"weft"})
        src = "import importlib\nm = importlib.import_module('numpy')\n"
        self.assertEqual(imports(src), {"importlib", "numpy"})

    def test_comment_and_string_do_not_count(self):
        src = '# never import weft here\nNOTE = "from weft import x"\n\ndef f():\n    pass\n'
        self.assertEqual(imports(src), set())

    def test_non_string_source(self):
        with self.assertRaises(TypeError):
            imports(123)


class RealFilesTest(unittest.TestCase):
    def test_committed_verifier_imports_neither_numpy_nor_weft(self):
        clean_src = (HERE / "weft_t5_combinator_verifier.py").read_text(encoding="utf-8")
        roots = imports(clean_src)
        self.assertNotIn("numpy", roots)
        self.assertNotIn("weft", roots)

    def test_real_skeletons_differ(self):
        clean_src = (HERE / "weft_t5_combinator_verifier.py").read_text(encoding="utf-8")
        weft_src = (REPO / "weft/runtime/ic/ic_vm.py").read_text(encoding="utf-8")
        self.assertNotEqual(skeleton(clean_src), skeleton(weft_src))


if __name__ == "__main__":
    unittest.main()
