#!/usr/bin/env python3
"""Tests for scripts/check_condensed.py."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "check_condensed", ROOT / "scripts" / "check_condensed.py")
assert spec and spec.loader
condensed = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = condensed
spec.loader.exec_module(condensed)

PAGE = """<html><body><main><article class="paper">
<section id="intro"><h2>Intro heading here</h2>
<p>alpha beta gamma delta epsilon zeta</p></section>
<section id="cite"><h2>Cite this paper</h2>
<p>one two three four five six</p></section>
</article></main></body></html>"""
KEY = condensed.fnv("alpha beta gamma delta epsilon zeta")


def good_data():
    return {
        "blocks": {KEY: ["short form", "shorter", "shortest"]},
        "headings": {"intro": ["one", "two", "three", "four", "five"]},
        "tldr": {"intro": "the short version"},
        "eli5": {"intro": "the simple version"},
    }


class CheckOneTest(unittest.TestCase):
    def check(self, data):
        with tempfile.TemporaryDirectory() as td:
            page = Path(td) / "index.html"
            page.write_text(PAGE, encoding="utf-8")
            data_path = Path(td) / "condensed.json"
            data_path.write_text(json.dumps(data), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                ok = condensed.check_one(page, data_path)
            return ok, out.getvalue()

    def test_complete_entry_passes(self):
        ok, _ = self.check(good_data())
        self.assertTrue(ok)

    def test_section_with_no_entry_passes(self):
        # Back matter such as the cite section has no condensed form.
        ok, _ = self.check({"blocks": {}})
        self.assertTrue(ok)

    def test_blank_versions_fail(self):
        data = good_data()
        data["blocks"][KEY] = ["", "", "  "]
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("blank or non-text version", out)

    def test_non_text_versions_fail(self):
        data = good_data()
        data["blocks"][KEY] = [1, None, True]
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("blank or non-text version", out)

    def test_blank_headings_fail(self):
        data = good_data()
        data["headings"]["intro"] = ["", "", "", "", ""]
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("blank or non-text entry", out)

    def test_non_text_headings_fail(self):
        data = good_data()
        data["headings"]["intro"] = [1, 2, 3, 4, 5]
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("blank or non-text entry", out)

    def test_partial_section_entry_fails(self):
        for data in (
            {"blocks": {}, "headings": {"intro": ["1", "2", "3", "4", "5"]}},
            {"blocks": {}, "tldr": {"intro": "t"}, "eli5": {"intro": "e"}},
            {"blocks": {}, "headings": {"intro": ["1", "2", "3", "4", "5"]},
             "tldr": {"intro": "t"}},
        ):
            with self.subTest(groups=sorted(data)):
                ok, out = self.check(data)
                self.assertFalse(ok)
                self.assertIn("condense.js never shows it", out)

    def test_malformed_shape_fails_without_raising(self):
        for data in ([], {"blocks": []}, {"blocks": {}, "headings": []},
                     {"blocks": {}, "tldr": "x"}):
            with self.subTest(data=data):
                ok, out = self.check(data)
                self.assertFalse(ok)
                self.assertIn("FAIL:", out)


if __name__ == "__main__":
    unittest.main()
