#!/usr/bin/env python3
"""Tests for scripts/check_lanes.py."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_lanes", ROOT / "scripts" / "check_lanes.py")
assert spec and spec.loader
lanes = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lanes
spec.loader.exec_module(lanes)


class MisplacedTest(unittest.TestCase):
    def test_build_paths_pass(self) -> None:
        paths = [
            "weft/runtime/plasm/plasm.py",
            "site/index.html",
            "papers/01-models-as-cells/paper.md",
            "docs/program/build-program.md",
            "docs/interfaces/I4-shared-memory.md",
            "scripts/check_lanes.py",
        ]
        self.assertEqual(lanes.misplaced(paths), [])

    def test_research_dirs_fail(self) -> None:
        paths = [
            "docs/program/experiments/E07/README.md",
            "docs/program/audit/README.md",
            "experiments/e14_suite/protocol.json",
            "audit/ledger.json",
            "incidents/2026-11-13/README.md",
            "notes/idea.md",
        ]
        self.assertEqual(lanes.misplaced(paths), sorted(paths))

    def test_kept_design_notes_pass_and_new_ones_fail(self) -> None:
        kept = sorted(lanes.KEPT_DESIGN_NOTES)
        new = "docs/design-notes/horizon-ii-ideas-backlog.md"
        self.assertEqual(lanes.misplaced(kept + [new]), [new])

    def test_prefix_is_a_directory_not_a_word(self) -> None:
        # "experiments.py" at the root or a paper's experiments.py is code, not a record.
        paths = ["experiments.py", "papers/02-checkable-computation/experiments.py", "auditor.py"]
        self.assertEqual(lanes.misplaced(paths), [])

    def test_case_variants_fail(self) -> None:
        paths = [
            "Experiments/e1/README.md",
            "AUDIT/ledger.json",
            "Notes/idea.md",
            "Incidents/x.md",
            "docs/program/Experiments/e.md",
            "docs/program/Audit/x.md",
            "DOCS/design-notes/new.md",
            "docs/Design-Notes/new.md",
        ]
        self.assertEqual(lanes.misplaced(paths), sorted(paths))

    def test_bare_research_name_fails(self) -> None:
        # git ls-files lists a symlink or submodule under a research name
        # as one entry with no trailing slash.
        paths = [
            "experiments",
            "audit",
            "notes",
            "incidents",
            "docs/program/experiments",
            "docs/design-notes",
        ]
        self.assertEqual(lanes.misplaced(paths), sorted(paths))

    def test_disguised_research_names_fail(self) -> None:
        paths = [
            "experiments /e.md",
            "experiments./e.md",
            " notes/n.md",
            "audit\u200b/a.md",
            "exper\u200biments/e.md",
            "\ufeffnotes/n.md",
            "experiments\u00a0/e.md",
            "\uff45xperiments/e.md",
            "\uff21UDIT/a.md",
            "experiments\\e.md",
            "docs/program/experiments /e.md",
            "docs\\design-notes\\new.md",
            "docs/design-notes /new.md",
            "audit\u200b",
            "notes ",
            "./experiments/e.md",
        ]
        self.assertEqual(lanes.misplaced(paths), sorted(paths))

    def test_lookalike_names_pass(self) -> None:
        # A longer name is a different directory, not a research directory
        # in disguise.
        paths = [
            "notes-app/main.py",
            "audit-tool/main.py",
            "docs/design-notes2/n.md",
        ]
        self.assertEqual(lanes.misplaced(paths), [])

    def test_non_utf8_filename_does_not_crash_the_check(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            try:
                os.symlink("/tmp", root / "experiments")
            except OSError:
                self.skipTest("cannot create a symlink here")
            fd = os.open(
                os.path.join(os.fsencode(td), b"bad-\xff.txt"),
                os.O_CREAT | os.O_WRONLY,
            )
            os.write(fd, b"x")
            os.close(fd)
            subprocess.run(["git", "add", "-A"], cwd=root, check=True)
            tracked = lanes.tracked_files(root)
            self.assertEqual(len(tracked), 2)
            self.assertEqual(lanes.misplaced(tracked), ["experiments"])

    def test_current_tree_is_clean(self) -> None:
        self.assertEqual(lanes.misplaced(lanes.tracked_files()), [])


if __name__ == "__main__":
    unittest.main()
