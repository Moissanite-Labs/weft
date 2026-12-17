#!/usr/bin/env python3
"""Tests for scripts/check_test_coverage.py."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "check_test_coverage", ROOT / "scripts" / "check_test_coverage.py"
)
assert spec and spec.loader
coverage = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = coverage
spec.loader.exec_module(coverage)


class UncoveredTest(unittest.TestCase):
    def test_exact_path_covers_and_comment_does_not(self) -> None:
        paths = ["studies/x/test_a.py", "studies/y/test_b.py"]
        texts = [
            "run: python3 studies/x/test_a.py\n"
            "# run: python3 studies/y/test_b.py\n"
        ]
        self.assertEqual(coverage.uncovered(paths, texts), ["studies/y/test_b.py"])

    def test_discover_same_directory_and_pattern(self) -> None:
        paths = ["scripts/test_a.py", "scripts/test_b.py", "other/test_c.py"]
        texts = ["run: python3 -m unittest discover -s scripts -p 'test_a.py'"]
        self.assertEqual(
            coverage.uncovered(paths, texts),
            ["other/test_c.py", "scripts/test_b.py"],
        )

    def test_discover_recurses_only_into_packages(self) -> None:
        paths = [
            "tools/test_top.py",
            "tools/plain/test_sub.py",
            "pkg/__init__.py",
            "pkg/sub/__init__.py",
            "pkg/sub/test_deep.py",
            "pkg/plain/test_lost.py",
        ]
        texts = [
            "run: python3 -m unittest discover -s tools -p 'test_*.py'\n"
            "run: python3 -m unittest discover --start-directory=pkg "
            "--pattern='test_*.py'\n"
        ]
        self.assertEqual(
            coverage.uncovered(paths, texts),
            ["pkg/plain/test_lost.py", "tools/plain/test_sub.py"],
        )

    def test_discover_defaults(self) -> None:
        paths = ["test_a.py", "sub/test_b.py"]
        texts = ["run: python3 -m unittest discover"]
        self.assertEqual(coverage.uncovered(paths, texts), ["sub/test_b.py"])

    def test_node_glob_same_depth(self) -> None:
        paths = [
            "weft/runtime/aywa/test_a.mjs",
            "weft/runtime/aywa/sub/test_b.mjs",
            "workers/test_c.mjs",
        ]
        texts = [
            "run: node --test weft/runtime/aywa/test_*.mjs\n"
            "run: node --test workers/test_c.mjs\n"
        ]
        self.assertEqual(
            coverage.uncovered(paths, texts), ["weft/runtime/aywa/sub/test_b.mjs"]
        )

    def test_node_glob_double_star_any_depth(self) -> None:
        paths = ["a/b/c/widget.test.mjs"]
        texts = ["run: node --test 'a/**/*.test.mjs'"]
        self.assertEqual(coverage.uncovered(paths, texts), [])

    def test_naming_rule_scope(self) -> None:
        paths = [
            "x/test_a.sh",
            "x/widget.test.mjs",
            "x/test_invariants_c.c",
            "x/verify_thing.py",
            "x/helper.py",
        ]
        self.assertEqual(
            coverage.uncovered(paths, []),
            ["x/test_a.sh", "x/widget.test.mjs"],
        )

    def test_chained_command_tail_is_not_a_glob(self) -> None:
        paths = ["a/test_a.mjs", "b/test_b.mjs"]
        texts = ["run: node --test a/test_*.mjs && echo b/test_b.mjs"]
        # The exact path after && still counts as a mention; the glob does
        # not swallow it. Both files are covered, by different rules.
        self.assertEqual(coverage.uncovered(paths, texts), [])


if __name__ == "__main__":
    unittest.main()
