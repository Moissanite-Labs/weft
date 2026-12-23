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
    def check(self, data, page_text=PAGE, raw=None):
        with tempfile.TemporaryDirectory() as td:
            page = Path(td) / "index.html"
            page.write_text(page_text, encoding="utf-8")
            data_path = Path(td) / "condensed.json"
            data_path.write_text(
                raw if raw is not None else json.dumps(data), encoding="utf-8"
            )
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

    def test_misspelled_group_name_fails(self):
        # The browser needs data.blocks; a group under any other name
        # never shows, so the check must not pass it as empty.
        ok, out = self.check({"block": {KEY: ["a", "b", "c"]}})
        self.assertFalse(ok)
        self.assertIn("unknown top-level key 'block'", out)

    def test_version_and_levels_are_checked(self):
        ok, _ = self.check({**good_data(), "version": 1,
                            "levels": ["Full", "Concise", "Terse", "Caveman"]})
        self.assertTrue(ok)
        for data in ({**good_data(), "version": 2},
                     {**good_data(), "levels": ["Full", "Concise"]},
                     {**good_data(), "version": True}):
            with self.subTest(data=data):
                ok, out = self.check(data)
                self.assertFalse(ok)
                self.assertIn("FAIL:", out)

    def test_duplicate_json_key_fails(self):
        raw = '{"blocks": {"deadbeef": ["a", "b", "c"]}, "blocks": {}}'
        ok, out = self.check(None, raw=raw)
        self.assertFalse(ok)
        self.assertIn("duplicate key 'blocks'", out)

    def test_unreadable_input_fails_without_raising(self):
        ok, out = self.check(None, raw="{not json")
        self.assertFalse(ok)
        self.assertIn("cannot read condensed data", out)
        ok, out = self.check(
            {"blocks": {}}, page_text="<html><body><p>no main here</p>"
        )
        self.assertFalse(ok)
        self.assertIn("no <main>", out)

    def test_bare_class_attribute_does_not_crash(self):
        page = PAGE.replace("<p>", "<p class>", 1)
        ok, _ = self.check(good_data(), page_text=page)
        self.assertTrue(ok)

    def test_duplicate_attribute_keeps_the_first_value(self):
        # The browser keeps class="hero" here, so the passage is
        # excluded and its entry matches nothing.
        page = PAGE.replace(
            "<p>", '<p class="hero" class="">', 1
        )
        ok, out = self.check(good_data(), page_text=page)
        self.assertFalse(ok)
        self.assertIn("matches no passage", out)
        page = PAGE.replace(
            "<p>", '<p class="" class="hero">', 1
        )
        ok, _ = self.check(good_data(), page_text=page)
        self.assertTrue(ok)

    def test_second_main_is_scanned(self):
        key = condensed.fnv("one two three four five six")
        page = PAGE.replace(
            "</body>", "<main><p>one two three four five six</p></main></body>"
        )
        data = good_data()
        data["blocks"][key] = ["a", "b", "c"]
        ok, _ = self.check(data, page_text=page)
        self.assertTrue(ok)

    def test_template_content_is_not_a_passage(self):
        page = PAGE.replace(
            "</main>",
            "<template><p>hidden template words stay hidden</p></template></main>",
        )
        key = condensed.fnv("hidden template words stay hidden")
        data = good_data()
        data["blocks"][key] = ["a", "b", "c"]
        ok, out = self.check(data, page_text=page)
        self.assertFalse(ok)
        self.assertIn("matches no passage", out)

    def test_implied_end_tags_make_siblings(self):
        # The browser closes the first p at the div and the first li
        # at the second li, so all four blocks are passages.
        page = (
            "<main><p>alpha beta gamma delta<div>block</div>"
            "<p>one two three four five"
            "<ul><li>red orange yellow green"
            "<li>blue indigo violet white</ul></main>"
        )
        texts = [
            "alpha beta gamma delta",
            "one two three four five",
            "red orange yellow green",
            "blue indigo violet white",
        ]
        data = {"blocks": {condensed.fnv(t): ["a", "b", "c"] for t in texts}}
        ok, out = self.check(data, page_text=page)
        self.assertTrue(ok, out)

    def test_whitespace_follows_javascript(self):
        # \ufeff is whitespace to JavaScript \s and collapses; \x1c
        # is not, so it stays in the hashed text.
        page = (
            "<main><p>alpha\ufeffbeta gamma delta epsilon</p>"
            "<p>one\x1ctwo three four five six</p></main>"
        )
        data = {"blocks": {
            condensed.fnv("alpha beta gamma delta epsilon"): ["a", "b", "c"],
            condensed.fnv("one\x1ctwo three four five six"): ["a", "b", "c"],
        }}
        ok, out = self.check(data, page_text=page)
        self.assertTrue(ok, out)

    def test_duplicate_section_id_fails(self):
        # condense.js looks each section up by id, so two sections with
        # one id both fold from the one entry.
        page = PAGE.replace(
            "</article>",
            '<section id="intro"><h2>Again</h2>'
            "<p>one two three four five</p></section></article>",
        )
        ok, out = self.check(good_data(), page_text=page)
        self.assertFalse(ok)
        self.assertIn("section id intro appears 2 times", out)

    def test_abstract_id_collision_fails(self):
        # An id="abstract" section and a class="abstract" section with
        # no id share the key condense.js looks up.
        page = (
            '<main><article class="paper">'
            '<section id="abstract"><h2>A</h2>'
            "<p>alpha beta gamma delta epsilon zeta</p></section>"
            '<section class="abstract"><h2>B</h2>'
            "<p>one two three four five six</p></section>"
            "</article></main>"
        )
        data = {
            "blocks": {KEY: ["a", "b", "c"]},
            "headings": {"abstract": ["1", "2", "3", "4", "5"]},
            "tldr": {"abstract": "t"},
            "eli5": {"abstract": "e"},
        }
        ok, out = self.check(data, page_text=page)
        self.assertFalse(ok)
        self.assertIn("section id abstract appears 2 times", out)

    def test_nested_article_counts_section_once(self):
        # querySelectorAll returns the section once, so the count and
        # the duplicate check must too.
        page = PAGE.replace(
            '<article class="paper">',
            '<article class="paper"><article class="paper">',
        ).replace("</article>", "</article></article>")
        ok, out = self.check(good_data(), page_text=page)
        self.assertTrue(ok, out)
        self.assertIn("2 sections", out)

    def test_missing_blocks_group_fails(self):
        # loadCondensed returns null without data.blocks, so nothing
        # condenses. An empty blocks object stays allowed.
        data = good_data()
        del data["blocks"]
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("no blocks group", out)
        ok, out = self.check({})
        self.assertFalse(ok)
        self.assertIn("no blocks group", out)

    def test_markup_only_versions_fail(self):
        # The browser sets versions as innerHTML, so markup with no
        # text under it folds a passage to nothing visible.
        data = good_data()
        data["blocks"][KEY] = ["<b></b>", "<!--x-->", "<br>"]
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("blank or non-text version", out)
        data = good_data()
        data["headings"]["intro"] = ["<b></b>"] * 5
        data["tldr"]["intro"] = "<br>"
        data["eli5"]["intro"] = "&nbsp;"
        ok, out = self.check(data)
        self.assertFalse(ok)
        self.assertIn("blank or non-text entry", out)
        self.assertIn("tldr for intro is not a line of text", out)
        self.assertIn("eli5 for intro is not a line of text", out)

    def test_markup_around_text_passes(self):
        data = good_data()
        data["blocks"][KEY] = ["<em>short</em> form", "a &lt; b", "shortest"]
        ok, out = self.check(data)
        self.assertTrue(ok, out)

    def test_bom_data_file_loads(self):
        # fetch().json() strips a UTF-8 byte order mark.
        ok, out = self.check(None, raw="\ufeff" + json.dumps(good_data()))
        self.assertTrue(ok, out)

    def test_deeply_nested_page_fails_without_raising(self):
        page = (
            "<main>" + "<div>" * 2000
            + "<p>alpha beta gamma delta</p>" + "</div>" * 2000 + "</main>"
        )
        ok, out = self.check({"blocks": {}}, page_text=page)
        self.assertFalse(ok)
        self.assertIn("cannot read page", out)


if __name__ == "__main__":
    unittest.main()
