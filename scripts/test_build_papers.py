#!/usr/bin/env python3
"""Tests for paper front matter validation in build_papers.py."""

import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_papers as bp

PAPER = """---
title: "Test Paper"
subtitle: "A subtitle"
number: {number}
slug: {slug}
version: {version}
date: {date}
authors: {authors}
status: "ok"
commit: {commit}
abstract: {abstract}
{extra}---
Body.
"""


def paper_text(**overrides):
    values = {
        "number": "9",
        "slug": "test-paper",
        "version": '"1.0"',
        "date": "2026-01-01",
        "authors": '"A Author"',
        "commit": "abcdef1234567",
        "abstract": '"Hello world. More here."',
        "extra": "",
    }
    values.update(overrides)
    return PAPER.format(**values)


class LoadPaperTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write_paper(self, name="09-test", text=None):
        directory = self.root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "paper.md").write_text(text if text is not None else paper_text(),
                                           encoding="utf-8")
        return directory

    def test_valid_paper_loads(self):
        meta = bp.load_paper(self.write_paper())
        self.assertEqual(meta["slug"], "test-paper")
        self.assertEqual(bp.pdf_name(meta), "ml-weft-paper-9-test-paper-v1.0.pdf")

    def test_slug_cannot_leave_the_output_directory(self):
        for slug in ("../../outside", "/tmp/outside", "Test-Paper", "test--paper",
                     "-test", "test-", '""', "test_paper"):
            with self.subTest(slug=slug):
                directory = self.write_paper(text=paper_text(slug=slug))
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)

    def test_number_must_be_an_integer(self):
        for number in ("true", '"9"', "9.0", "-1"):
            with self.subTest(number=number):
                directory = self.write_paper(text=paper_text(number=number))
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)

    def test_version_must_be_a_quoted_token(self):
        for version in ("1.10", "1", '"../1.0"', '""'):
            with self.subTest(version=version):
                directory = self.write_paper(text=paper_text(version=version))
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)
        meta = bp.load_paper(self.write_paper(text=paper_text(version='"1.10"')))
        self.assertEqual(meta["version"], "1.10")

    def test_text_fields_must_be_non_empty_strings(self):
        for overrides in ({"abstract": "42"}, {"abstract": '""'}, {"authors": "[A, B]"}):
            with self.subTest(overrides=overrides):
                directory = self.write_paper(text=paper_text(**overrides))
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)

    def test_date_and_commit_are_checked(self):
        for overrides in ({"date": "not-a-date"}, {"date": "2026-13-01"},
                          {"commit": "1234567"}, {"commit": '"not hex!"'}):
            with self.subTest(overrides=overrides):
                directory = self.write_paper(text=paper_text(**overrides))
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)

    def test_keywords_must_be_a_list_of_strings(self):
        directory = self.write_paper(text=paper_text(extra="keywords: abc\n"))
        with self.assertRaises(SystemExit):
            bp.load_paper(directory)
        meta = bp.load_paper(self.write_paper(
            text=paper_text(extra="keywords: [alpha, beta]\n")))
        self.assertEqual(meta["keywords"], ["alpha", "beta"])

    def test_doi_is_optional_checked_and_reaches_the_bibtex(self):
        meta = bp.load_paper(self.write_paper(
            text=paper_text(extra='doi: "10.5281/zenodo.1234567"\n')))
        self.assertEqual(meta["doi"], "10.5281/zenodo.1234567")
        self.assertIn("doi         = {10.5281/zenodo.1234567},", bp.bibtex(meta))
        plain = bp.load_paper(self.write_paper("10-test"))
        self.assertNotIn("doi", bp.bibtex(plain))
        for doi in ('"https://doi.org/10.5281/zenodo.1234567"', '"10.5281/zenodo. 123"',
                    '"10.5281"', '""', "1234567", '"10.5281/zenodo.{123}"'):
            with self.subTest(doi=doi):
                directory = self.write_paper(text=paper_text(extra=f"doi: {doi}\n"))
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)

    def test_doi_bibtex_reaches_site_and_print_templates(self):
        # Releasing step 5 rests on this: a doi rebuild changes the PDF as
        # well as the page, because both templates carry the BibTeX. If a
        # site-only citation field replaces this, update that step too.
        for name in ("site-paper.html", "print-paper.html"):
            with self.subTest(template=name):
                text = (bp.TEMPLATES / name).read_text(encoding="utf-8")
                self.assertEqual(text.count("{{bibtex}}"), 1)
        plain = bp.load_paper(self.write_paper())
        with_doi = bp.load_paper(self.write_paper(
            "10-test", text=paper_text(extra='doi: "10.5281/zenodo.1234567"\n')))
        self.assertEqual(bp.pdf_name(plain), bp.pdf_name(with_doi))
        self.assertNotEqual(plain["source_sha256"], with_doi["source_sha256"])

    def test_front_matter_must_be_a_mapping(self):
        for text in ("---\n\n---\nBody.\n", "---\njust a string\n---\nBody.\n",
                     "---\n- title\n---\nBody.\n"):
            with self.subTest(text=text):
                directory = self.write_paper(text=text)
                with self.assertRaises(SystemExit):
                    bp.load_paper(directory)

    def test_figures_must_be_regular_files(self):
        directory = self.write_paper()
        (directory / "figures" / "sub").mkdir(parents=True)
        with self.assertRaises(SystemExit):
            bp.load_paper(directory)

        directory = self.write_paper("10-test")
        (directory / "figures").mkdir()
        outside = self.root / "secret.txt"
        outside.write_text("secret", encoding="utf-8")
        os.symlink(outside, directory / "figures" / "fig.svg")
        with self.assertRaises(SystemExit):
            bp.load_paper(directory)

    def test_duplicate_slug_and_number_are_refused(self):
        self.write_paper("09-one")
        self.write_paper("10-two", paper_text(number="10"))
        with mock.patch.object(bp, "PAPERS", self.root):
            with self.assertRaises(SystemExit):
                bp.find_papers()

        (self.root / "10-two" / "paper.md").write_text(
            paper_text(slug="other-paper"), encoding="utf-8")
        with mock.patch.object(bp, "PAPERS", self.root):
            with self.assertRaises(SystemExit):
                bp.find_papers()



class BoundaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write_paper(self, text=None, name="09-test"):
        directory = self.root / name
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "paper.md").write_text(
            text if text is not None else paper_text(), encoding="utf-8")
        return directory

    def test_duplicate_and_unknown_front_matter_keys_fail(self):
        for text in (
                paper_text().replace('title: "Test Paper"',
                                     'title: "Wrong"\ntitle: "Test Paper"'),
                paper_text(extra="keyword: [alpha]\n"),
                paper_text(extra="bogus: 123\n")):
            with self.subTest(text=text[:60]):
                with self.assertRaises(SystemExit):
                    bp.load_paper(self.write_paper(text))

    def test_keywords_must_not_repeat(self):
        with self.assertRaises(SystemExit):
            bp.load_paper(self.write_paper(
                paper_text(extra='keywords: [alpha, " alpha "]\n')))

    def test_quoted_date_must_be_a_calendar_date(self):
        for date in ('"20260101"', '"2026-W01-4"'):
            with self.subTest(date=date):
                with self.assertRaises(SystemExit):
                    bp.load_paper(self.write_paper(paper_text(date=date)))
        meta = bp.load_paper(self.write_paper(paper_text(date='"2026-01-01"')))
        self.assertEqual(str(meta["date"]), "2026-01-01")

    def test_empty_body_fails(self):
        with self.assertRaises(SystemExit):
            bp.load_paper(self.write_paper(paper_text().replace("Body.\n", "")))

    def test_upcoming_entries_are_checked(self):
        path = self.root / "series.yml"
        good = ("upcoming:\n  - number: 3\n    title: \"Eido\"\n"
                "    subtitle: \"Style\"\n    status: \"Planned\"\n")
        path.write_text(good, encoding="utf-8")
        self.assertEqual([u["number"] for u in bp.load_upcoming(path)], [3])
        for text in (
                good.replace("number: 3", "number: 3\n    number: 4"),
                good.replace("number: 3", "number: true"),
                good.replace('title: "Eido"', "title: 42"),
                good.replace('    status: "Planned"\n', ""),
                good + good.split("upcoming:\n", 1)[1],
                "upcoming: soon\n",
                "planned: []\n"):
            with self.subTest(text=text[:60]):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(SystemExit):
                    bp.load_upcoming(path)

    def manifest_fixture(self):
        meta = bp.load_paper(self.write_paper())
        out = self.root / "site-papers"
        pdf = out / meta["slug"] / bp.pdf_name(meta)
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(b"%PDF-test")
        manifest = {"pandoc": f"pandoc {bp.PANDOC_VERSION}", "papers": [{
            "slug": meta["slug"], "number": meta["number"],
            "version": meta["version"], "pdf": bp.pdf_name(meta),
            "pdf_bytes": pdf.stat().st_size,
            "source_sha256": meta["source_sha256"],
            "templates_sha256": "a" * 64}]}
        return meta, out, manifest

    def test_manifest_is_checked_against_papers_and_pdf(self):
        meta, out, manifest = self.manifest_fixture()
        with mock.patch.object(bp, "OUT", out):
            self.assertEqual(bp.manifest_errors(manifest, [meta], "a" * 64), [])
            bad = []
            dup = copy.deepcopy(manifest)
            dup["papers"].append(copy.deepcopy(dup["papers"][0]))
            bad.append(dup)
            unknown = copy.deepcopy(manifest)
            unknown["papers"][0]["slug"] = "gone"
            bad.append(unknown)
            wrong_pandoc = copy.deepcopy(manifest)
            wrong_pandoc["pandoc"] = "pandoc 9.9.9"
            bad.append(wrong_pandoc)
            wrong_size = copy.deepcopy(manifest)
            wrong_size["papers"][0]["pdf_bytes"] += 1
            bad.append(wrong_size)
            bool_size = copy.deepcopy(manifest)
            bool_size["papers"][0]["pdf_bytes"] = True
            bad.append(bool_size)
            extra_key = copy.deepcopy(manifest)
            extra_key["papers"][0]["note"] = "hi"
            bad.append(extra_key)
            bad.append({"papers": []})
            bad.append([])
            for manifest_bad in bad:
                with self.subTest(manifest=str(manifest_bad)[:60]):
                    self.assertTrue(
                        bp.manifest_errors(manifest_bad, [meta], "a" * 64))

    def test_previous_versions_must_be_plain_files(self):
        meta, out, _ = self.manifest_fixture()
        slug_dir = out / meta["slug"]
        (slug_dir / "ml-weft-paper-9-test-paper-v0.9.pdf").write_bytes(b"x")
        with mock.patch.object(bp, "OUT", out):
            self.assertIn("v0.9", bp.previous_versions(meta))
            (slug_dir / "ml-weft-paper-9-test-paper-v2.0.pdf").mkdir()
            with self.assertRaises(SystemExit):
                bp.previous_versions(meta)

    def test_human_size_rejects_bad_sizes(self):
        for size in (-5, True, 1.5, "10"):
            with self.subTest(size=size):
                with self.assertRaises(ValueError):
                    bp.human_size(size)
        self.assertEqual(bp.human_size(2048), "2 KB")


if __name__ == "__main__":
    unittest.main()
