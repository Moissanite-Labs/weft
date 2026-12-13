#!/usr/bin/env python3
"""Tests for paper front matter validation in build_papers.py."""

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


if __name__ == "__main__":
    unittest.main()
