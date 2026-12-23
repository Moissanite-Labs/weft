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
message: "Please cite this software."
type: software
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

    def test_good_optional_fields_pass(self) -> None:
        meta = copy.deepcopy(GOOD_META)
        meta["language"] = "eng"
        meta["keywords"] = ["adaptive models", "AI safety"]
        meta["related_identifiers"] = [
            {
                "identifier": "https://github.com/Moissanite-Labs/weft",
                "relation": "isSupplementTo",
                "resource_type": "software",
                "scheme": "url",
            }
        ]
        meta["creators"] = [
            {"name": "Arifuddin, Ahraz", "affiliation": "Moissanite Labs", "orcid": "0000-0002-1825-0097"}
        ]
        self.assertEqual(self.run_check(meta), [])

    def test_bad_optional_fields_fail(self) -> None:
        cases = [
            ("language", 123),
            ("language", "english!"),
            ("language", "EN"),
            ("keywords", "adaptive models"),
            ("keywords", [123, ""]),
            ("keywords", []),
            ("related_identifiers", "https://example.org"),
            ("related_identifiers", []),
            ("related_identifiers", [{"identifier": "", "relation": "isSupplementTo", "scheme": "url"}]),
            ("related_identifiers", [{"identifier": "https://example.org/a b", "relation": "isSupplementTo", "scheme": "url"}]),
            ("related_identifiers", [{"identifier": "https://example.org", "relation": "isSupplementTo", "scheme": "url", "resorce_type": "software"}]),
            ("creators", [{"name": "Arifuddin, Ahraz", "orcid": "not-an-orcid"}]),
            ("creators", [{"name": "Arifuddin, Ahraz", "affiliation": 123}]),
            ("creators", [{"name": "Arifuddin, Ahraz", "orcd": "0000-0002-1825-0097"}]),
        ]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                meta = copy.deepcopy(GOOD_META)
                meta[key] = value
                self.assertTrue(self.run_check(meta))

    def test_duplicate_keys_fail_in_both_files(self) -> None:
        dup_json = (
            '{"title": "Wrong", "title": "ML Weft", "upload_type": "software",'
            ' "description": "x", "creators": [{"name": "Arifuddin, Ahraz"}],'
            ' "license": "Apache-2.0", "access_right": "open"}'
        )
        self.assertTrue(any("duplicate" in e for e in self.run_check(dup_json)))
        dup_nested = (
            '{"title": "ML Weft", "upload_type": "software", "description": "x",'
            ' "creators": [{"name": "Wrong, A", "name": "Arifuddin, Ahraz"}],'
            ' "license": "Apache-2.0", "access_right": "open"}'
        )
        self.assertTrue(any("duplicate" in e for e in self.run_check(dup_nested)))
        dup_cff = GOOD_CFF.replace('title: "ML Weft"', 'title: "Wrong"\ntitle: "ML Weft"')
        self.assertTrue(any("duplicate" in e for e in self.run_check(GOOD_META, dup_cff)))
        dup_author = GOOD_CFF.replace(
            "family-names: Arifuddin", "family-names: Wrong\n    family-names: Arifuddin"
        )
        self.assertTrue(any("duplicate" in e for e in self.run_check(GOOD_META, dup_author)))

    def test_cff_required_fields_and_type(self) -> None:
        self.assertTrue(self.run_check(GOOD_META, GOOD_CFF.replace("cff-version: 1.2.0\n", "")))
        self.assertTrue(
            self.run_check(GOOD_META, GOOD_CFF.replace('message: "Please cite this software."\n', ""))
        )
        self.assertTrue(self.run_check(GOOD_META, GOOD_CFF.replace("type: software", "type: dataset")))


class BoundaryTest(unittest.TestCase):
    run_check = CheckTest.run_check

    def test_unknown_top_level_key_fails(self) -> None:
        for key in ("keyword", "licence"):
            with self.subTest(key=key):
                meta = copy.deepcopy(GOOD_META)
                meta[key] = ["x"]
                self.assertTrue(any("unknown key" in e for e in self.run_check(meta)))

    def test_orcid_check_digit(self) -> None:
        meta = copy.deepcopy(GOOD_META)
        meta["creators"] = [{"name": "Arifuddin, Ahraz", "orcid": "0000-0002-1825-0098"}]
        self.assertTrue(any("check digit" in e for e in self.run_check(meta)))
        meta["creators"] = [{"name": "Arifuddin, Ahraz", "orcid": "0000-0002-1825-0097"}]
        self.assertEqual(self.run_check(meta), [])

    def test_related_identifier_form(self) -> None:
        base = {
            "identifier": "https://github.com/Moissanite-Labs/weft",
            "relation": "isSupplementTo",
            "resource_type": "software",
            "scheme": "url",
        }
        for change in (
            {"relation": "isBananaOf"},
            {"identifier": "10.5281/zenodo.123"},
            {"identifier": "https://"},
            {"identifier": "ftp://example.org/x"},
            {"scheme": "doi"},
            {"scheme": "doi", "identifier": "not-a-doi"},
        ):
            with self.subTest(change=change):
                meta = copy.deepcopy(GOOD_META)
                meta["related_identifiers"] = [dict(base, **change)]
                self.assertTrue(self.run_check(meta))
        meta = copy.deepcopy(GOOD_META)
        meta["related_identifiers"] = [
            dict(base, scheme="doi", identifier="10.5281/zenodo.1234567")
        ]
        self.assertEqual(self.run_check(meta), [])

    def test_duplicate_and_padded_keywords_fail(self) -> None:
        for keywords in (["a", "a"], ["a", " A "], [" adaptive models "]):
            with self.subTest(keywords=keywords):
                meta = copy.deepcopy(GOOD_META)
                meta["keywords"] = keywords
                self.assertTrue(self.run_check(meta))

    def test_cff_version_author_keys_and_keywords(self) -> None:
        self.assertTrue(self.run_check(GOOD_META, GOOD_CFF.replace("1.2.0", "banana")))
        bad_key = GOOD_CFF.replace(
            "given-names: Ahraz", "given-names: Ahraz\n    orcd: 0000-0002-1825-0097"
        )
        self.assertTrue(self.run_check(GOOD_META, bad_key))
        bad_orcid = GOOD_CFF.replace(
            "given-names: Ahraz",
            "given-names: Ahraz\n    orcid: 'https://orcid.org/0000-0002-1825-0098'",
        )
        self.assertTrue(self.run_check(GOOD_META, bad_orcid))
        good_orcid = GOOD_CFF.replace(
            "given-names: Ahraz",
            "given-names: Ahraz\n    orcid: 'https://orcid.org/0000-0002-1825-0097'",
        )
        self.assertEqual(self.run_check(GOOD_META, good_orcid), [])
        self.assertTrue(self.run_check(GOOD_META, GOOD_CFF + "keywords: adaptive models\n"))
        self.assertTrue(
            self.run_check(GOOD_META, GOOD_CFF + "keywords:\n  - a\n  - A\n")
        )
        self.assertEqual(
            self.run_check(GOOD_META, GOOD_CFF + "keywords:\n  - adaptive models\n"), []
        )

    def test_abstract_links_code_and_escapes(self) -> None:
        self.assertEqual(
            zenodo.abstract_html("See [the glossary](https://example.org/g) now."),
            '<p>See <a href="https://example.org/g">the glossary</a> now.</p>',
        )
        self.assertEqual(
            zenodo.abstract_html("Run `**not bold** and $x$` here."),
            "<p>Run <code>**not bold** and $x$</code> here.</p>",
        )
        self.assertEqual(
            zenodo.abstract_html(r"Escaped \*star\* here."),
            "<p>Escaped *star* here.</p>",
        )
        self.assertEqual(
            zenodo.abstract_html("A **bold *nested* end** b."),
            "<p>A <strong>bold <em>nested</em> end</strong> b.</p>",
        )
        self.assertEqual(zenodo.abstract_html(""), "")
        self.assertEqual(
            zenodo.abstract_html("Bad [link](javascript:alert) stays."),
            "<p>Bad [link](javascript:alert) stays.</p>",
        )

    def test_argument_combinations_fail(self) -> None:
        saved = sys.argv
        try:
            for argv in (
                ["zenodo_metadata.py", "--check", "papers"],
                ["zenodo_metadata.py", "--software-doi", "10.5281/zenodo.123"],
                ["zenodo_metadata.py", "--out", "somewhere"],
            ):
                with self.subTest(argv=argv):
                    sys.argv = argv
                    with self.assertRaises(SystemExit) as caught:
                        zenodo.main()
                    self.assertEqual(caught.exception.code, 2)
        finally:
            sys.argv = saved


class PaperRecordTest(unittest.TestCase):
    PAPER = {
        "slug": "overview",
        "title": "ML Weft",
        "subtitle": "Overview",
        "date": "2026-01-01",
        "version": "1",
        "number": 0,
        "commit": "0f82f1a3",
        "status": "early research",
        "abstract": "About.",
        "keywords": ["adaptive models"],
    }

    def test_software_doi_form(self) -> None:
        record = zenodo.paper_record(self.PAPER, [], "10.5281/zenodo.1234567")
        dois = [r for r in record["related_identifiers"] if r["scheme"] == "doi"]
        self.assertEqual([r["identifier"] for r in dois], ["10.5281/zenodo.1234567"])
        self.assertEqual(
            [r for r in zenodo.paper_record(self.PAPER, [], None)["related_identifiers"] if r["scheme"] == "doi"],
            [],
        )
        for bad in ["not a doi", "https://doi.org/10.5281/zenodo.123", "10.5281/zenodo.123\n", " 10.5281/zenodo.123 ", "10.5281/zenodo.abc", ""]:
            with self.subTest(doi=bad):
                with self.assertRaises(ValueError):
                    zenodo.paper_record(self.PAPER, [], bad)

    def test_datetime_date_writes_the_date_part(self) -> None:
        import datetime as dt

        paper = dict(self.PAPER, date=dt.datetime(2026, 1, 1, 12, 30))
        self.assertEqual(zenodo.paper_record(paper, [], None)["publication_date"], "2026-01-01")


if __name__ == "__main__":
    unittest.main()
