#!/usr/bin/env python3
"""Tests for the Pages staging allow list in sync_pages_seed.py."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sync_pages_seed as seed


class StagePagesDistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "repo")
        self.site = os.path.join(self.root, "site")
        for name in seed.PUBLIC_PAGES_DIRS:
            os.makedirs(os.path.join(self.site, name))
        for name in seed.PUBLIC_PAGES_FILES:
            path = os.path.join(self.site, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(name)
        self.outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(self.outside)
        with open(os.path.join(self.outside, "roadmap.md"), "w", encoding="utf-8") as f:
            f.write("internal")
        self.dist = os.path.join(self.root, "dist")
        old = (seed.SITE, seed.ROOT)
        seed.SITE, seed.ROOT = self.site, self.root
        self.addCleanup(setattr, seed, "SITE", old[0])
        self.addCleanup(setattr, seed, "ROOT", old[1])

    def test_stages_allow_list_and_restages_over_previous_dist(self):
        result = seed.stage_pages_dist(self.dist)
        self.assertEqual(result["leaked_internal_docs"], [])
        self.assertTrue(os.path.isfile(os.path.join(self.dist, "index.html")))
        self.assertTrue(os.path.isdir(os.path.join(self.dist, "assets")))
        nested = os.path.join(self.dist, ".well-known", "security.txt")
        self.assertTrue(os.path.isfile(nested))
        with open(nested, encoding="utf-8") as f:
            self.assertEqual(f.read(), ".well-known/security.txt")
        seed.stage_pages_dist(self.dist)
        self.assertTrue(os.path.isfile(nested))

    def test_unowned_sibling_beside_nested_file_is_refused(self):
        seed.stage_pages_dist(self.dist)
        sibling = os.path.join(self.dist, ".well-known", "unowned.txt")
        with open(sibling, "w", encoding="utf-8") as f:
            f.write("keep")
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        with open(sibling, encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep")
        self.assertTrue(os.path.isfile(os.path.join(self.dist, "index.html")))
        self.assertTrue(
            os.path.isfile(os.path.join(self.dist, ".well-known", "security.txt"))
        )

    def test_symlinked_file_and_directory_are_refused(self):
        os.symlink(
            os.path.join(self.outside, "roadmap.md"),
            os.path.join(self.site, "assets", "leak.md"),
        )
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        os.remove(os.path.join(self.site, "assets", "leak.md"))
        os.symlink(self.outside, os.path.join(self.site, "widgets", "internal"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)

    def test_allow_listed_file_as_symlink_is_refused(self):
        os.remove(os.path.join(self.site, "og.png"))
        os.symlink(os.path.join(self.outside, "roadmap.md"), os.path.join(self.site, "og.png"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)

    def test_missing_allow_listed_entry_is_refused(self):
        os.remove(os.path.join(self.site, "index.html"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)

    def test_nested_and_case_variant_forbidden_names_are_refused(self):
        os.makedirs(os.path.join(self.site, "assets", "corpus"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        os.rmdir(os.path.join(self.site, "assets", "corpus"))
        os.makedirs(os.path.join(self.site, "assets", "js"))
        with open(os.path.join(self.site, "assets", "js", "Weft-Loom.js"), "w") as f:
            f.write("retired")
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)

    def test_dist_overlapping_source_is_refused_and_source_survives(self):
        for path in (self.site, self.root, self.tmp.name, os.path.join(self.site, "dist")):
            with self.assertRaises(RuntimeError):
                seed.stage_pages_dist(path)
        self.assertTrue(os.path.isfile(os.path.join(self.site, "index.html")))

    def test_dist_holding_other_files_is_refused(self):
        os.makedirs(self.dist)
        with open(os.path.join(self.dist, "keep.txt"), "w") as f:
            f.write("keep")
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        self.assertTrue(os.path.isfile(os.path.join(self.dist, "keep.txt")))


if __name__ == "__main__":
    unittest.main()
