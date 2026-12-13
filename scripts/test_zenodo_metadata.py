#!/usr/bin/env python3
"""Tests for scripts/zenodo_metadata.py check()."""

from __future__ import annotations

import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("zenodo_metadata", ROOT / "scripts" / "zenodo_metadata.py")
assert spec and spec.loader
zenodo = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = zenodo
spec.loader.exec_module(zenodo)

GOOD_META = {
    "title": "ML Weft",
    "upload_type": "software",
    "description": "<p>About.</p>",
    "creators": [{"name": "Arifuddin, Ahraz"}],
    "license": "Apache-2.0",
    "access_right": "open",
}
GOOD_CFF = """\
cff-version: 1.2.0
title: "ML Weft"
authors:
  - family-names: Arifuddin
    given-names: Ahraz
license: Apache-2.0
"""


class CheckTest(unittest.TestCase):
    def run_check(self, meta, cff=GOOD_CFF):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / ".zenodo.json").write_text(
                meta if isinstance(meta, str) else json.dumps(meta), encoding="utf-8"
            )
            (td / "CITATION.cff").write_text(cff, encoding="utf-8")
            saved = (zenodo.ZENODO, zenodo.CITATION, zenodo.find_papers)
            zenodo.ZENODO = td / ".zenodo.json"
            zenodo.CITATION = td / "CITATION.cff"
            zenodo.find_papers = lambda: []
            try:
                return zenodo.check()
            finally:
                zenodo.ZENODO, zenodo.CITATION, zenodo.find_papers = saved

    def test_good_metadata_passes(self) -> None:
        self.assertEqual(self.run_check(GOOD_META), [])

    def test_blank_and_non_string_fields_fail(self) -> None:
        for key, value in [
            ("title", "   "),
            ("title", 123),
            ("description", "   "),
            ("description", 123),
            ("access_right", "   "),
            ("access_right", 123),
            ("access_right", "closed"),
        ]:
            with self.subTest(key=key, value=value):
                meta = copy.deepcopy(GOOD_META)
                meta[key] = value
                self.assertTrue(self.run_check(meta))

    def test_malformed_creators_return_errors(self) -> None:
        for creators in [
            ["Arifuddin, Ahraz"],
            [{}],
            [{"name": "  "}],
            {"name": "Arifuddin, Ahraz"},
            [],
            "Arifuddin, Ahraz",
        ]:
            with self.subTest(creators=creators):
                meta = copy.deepcopy(GOOD_META)
                meta["creators"] = creators
                errors = self.run_check(meta)
                self.assertTrue(any("creator" in e for e in errors), errors)

    def test_malformed_authors_return_errors(self) -> None:
        for cff in [
            GOOD_CFF.replace(
                "authors:\n  - family-names: Arifuddin\n    given-names: Ahraz",
                'authors: "Arifuddin"',
            ),
            GOOD_CFF.replace("    given-names: Ahraz\n", ""),
            GOOD_CFF.replace("family-names: Arifuddin", 'family-names: ""'),
            "- just a list\n",
        ]:
            with self.subTest(cff=cff):
                self.assertTrue(self.run_check(GOOD_META, cff))

    def test_blank_names_do_not_pass_by_matching(self) -> None:
        meta = copy.deepcopy(GOOD_META)
        meta["creators"] = [{"name": ", "}]
        cff = GOOD_CFF.replace("family-names: Arifuddin", 'family-names: ""').replace(
            "given-names: Ahraz", 'given-names: ""'
        )
        self.assertTrue(self.run_check(meta, cff))

    def test_top_level_and_unreadable_files_return_errors(self) -> None:
        self.assertTrue(self.run_check("[]"))
        self.assertTrue(self.run_check("{not json"))
        self.assertTrue(self.run_check(GOOD_META, "title: [unclosed\n"))


if __name__ == "__main__":
    unittest.main()
