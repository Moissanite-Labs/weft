#!/usr/bin/env python3
"""Tests for scripts/vendor.py."""

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import vendor

ORIGINAL_SITE = vendor.SITE
ORIGINAL_MANIFEST = vendor.MANIFEST


class VendorCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.site = Path(self.tmp.name) / "site"
        self.site.mkdir()
        vendor.SITE = self.site
        vendor.MANIFEST = self.site / "VENDORED.json"

        self.manifest = {"sources": {}}
        for name, spec in vendor.SOURCES.items():
            files = {}
            for upstream, local in spec["files"].items():
                path = self.site / local
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"{name}:{upstream}\n", encoding="utf-8")
                files[upstream] = {
                    "path": local,
                    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                }
            self.manifest["sources"][name] = {
                "repository": spec["repository"],
                "commit": "a" * 40,
                "files": files,
            }
        self.write_manifest(self.manifest)

    def tearDown(self):
        vendor.SITE = ORIGINAL_SITE
        vendor.MANIFEST = ORIGINAL_MANIFEST
        self.tmp.cleanup()

    def write_manifest(self, manifest):
        vendor.MANIFEST.write_text(json.dumps(manifest), encoding="utf-8")

    def test_valid_manifest_passes(self):
        self.assertEqual(sum(len(s["files"]) for s in vendor.SOURCES.values()), 14)
        self.assertEqual(vendor.check(), [])

    def test_current_manifest_passes(self):
        vendor.SITE = ORIGINAL_SITE
        vendor.MANIFEST = ORIGINAL_MANIFEST
        self.assertEqual(vendor.check(), [])

    def test_edited_file_cannot_hide_by_removing_its_entry(self):
        (self.site / "assets/js/aesthetic-mixer.js").write_text(
            "local edit\n", encoding="utf-8"
        )
        manifest = copy.deepcopy(self.manifest)
        del manifest["sources"]["eido"]["files"]["src/aesthetic-mixer.js"]
        self.write_manifest(manifest)
        self.assertTrue(any("missing eido:src/aesthetic-mixer.js" in e for e in vendor.check()))

    def test_edited_file_cannot_hide_by_removing_its_source(self):
        (self.site / "assets/js/aesthetic-mixer.js").write_text(
            "local edit\n", encoding="utf-8"
        )
        manifest = copy.deepcopy(self.manifest)
        del manifest["sources"]["eido"]
        self.write_manifest(manifest)
        self.assertTrue(any("missing source eido" in e for e in vendor.check()))

    def test_edited_file_cannot_hide_by_redirecting_its_path(self):
        (self.site / "assets/js/aesthetic-mixer.js").write_text(
            "local edit\n", encoding="utf-8"
        )
        manifest = copy.deepcopy(self.manifest)
        entry = manifest["sources"]["eido"]["files"]["src/aesthetic-mixer.js"]
        other = manifest["sources"]["eido"]["files"]["src/simplex-pad.js"]
        entry["path"] = other["path"]
        entry["sha256"] = other["sha256"]
        self.write_manifest(manifest)
        errors = vendor.check()
        self.assertTrue(any("path must be assets/js/aesthetic-mixer.js" in e for e in errors))
        self.assertTrue(any("differs from eido:src/aesthetic-mixer.js" in e for e in errors))

    def test_repository_commit_and_hash_forms_are_checked(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["sources"]["eido"]["repository"] = "https://example.invalid/other"
        manifest["sources"]["eido"]["commit"] = "not-a-commit"
        manifest["sources"]["eido"]["files"]["src/aesthetic-mixer.js"]["sha256"] = "short"
        self.write_manifest(manifest)
        errors = vendor.check()
        self.assertTrue(any("repository must be" in e for e in errors))
        self.assertTrue(any("commit must be" in e for e in errors))
        self.assertTrue(any("sha256 must be" in e for e in errors))

    def test_unknown_source_and_file_are_rejected(self):
        manifest = copy.deepcopy(self.manifest)
        manifest["sources"]["other"] = {}
        manifest["sources"]["eido"]["files"]["src/other.js"] = {
            "path": "assets/js/other.js",
            "sha256": "b" * 64,
        }
        self.write_manifest(manifest)
        errors = vendor.check()
        self.assertTrue(any("unknown source other" in e for e in errors))
        self.assertTrue(any("unknown file eido:src/other.js" in e for e in errors))

    def test_malformed_manifest_shapes_return_errors(self):
        cases = []
        cases.append([])
        cases.append({"sources": []})

        manifest = copy.deepcopy(self.manifest)
        manifest["sources"]["eido"] = []
        cases.append(manifest)

        manifest = copy.deepcopy(self.manifest)
        manifest["sources"]["eido"]["files"] = []
        cases.append(manifest)

        manifest = copy.deepcopy(self.manifest)
        manifest["sources"]["eido"]["files"]["src/aesthetic-mixer.js"] = []
        cases.append(manifest)

        manifest = copy.deepcopy(self.manifest)
        del manifest["sources"]["eido"]["files"]["src/aesthetic-mixer.js"]["sha256"]
        cases.append(manifest)

        for manifest in cases:
            with self.subTest(manifest=type(manifest).__name__):
                self.write_manifest(manifest)
                self.assertTrue(vendor.check())

    def test_duplicate_manifest_key_is_rejected(self):
        text = json.dumps(self.manifest)
        vendor.MANIFEST.write_text('{"sources": {}, ' + text[1:], encoding="utf-8")
        self.assertTrue(any("duplicate key 'sources'" in e for e in vendor.check()))


class VendorCopyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.site = self.root / "site"
        self.site.mkdir()
        vendor.SITE = self.site
        vendor.MANIFEST = self.site / "VENDORED.json"
        self.addCleanup(setattr, vendor, "SITE", ORIGINAL_SITE)
        self.addCleanup(setattr, vendor, "MANIFEST", ORIGINAL_MANIFEST)
        self.checkouts = {}
        self.heads = {}
        for name, spec in vendor.SOURCES.items():
            checkout = self.root / name
            checkout.mkdir()
            self.git(checkout, "init", "-q")
            self.git(checkout, "config", "user.email", "test@example.invalid")
            self.git(checkout, "config", "user.name", "Test")
            for upstream in spec["files"]:
                path = checkout / upstream
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(f"{name}:{upstream}\n", encoding="utf-8")
            self.git(checkout, "add", "-A")
            self.git(checkout, "commit", "-qm", "vendored files")
            self.checkouts[name] = checkout
            self.heads[name] = self.git(checkout, "rev-parse", "HEAD").strip()

    def git(self, checkout, *args):
        return subprocess.check_output(
            ["git", "-C", str(checkout), *args], text=True
        )

    def test_clean_copy_of_both_sources_passes_check(self):
        manifest = vendor.vendor(self.checkouts)
        for name in vendor.SOURCES:
            self.assertEqual(manifest["sources"][name]["commit"], self.heads[name])
        self.assertEqual(vendor.check(), [])

    def test_dirty_vendored_file_is_refused_and_nothing_is_written(self):
        target = self.checkouts["eido"] / "src/aesthetic-mixer.js"
        target.write_text("uncommitted\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((self.site / "assets/js/aesthetic-mixer.js").exists())
        self.assertFalse(vendor.MANIFEST.exists())

    def test_missing_file_in_second_source_leaves_first_uncopied(self):
        missing = next(iter(vendor.SOURCES["corpus"]["files"]))
        os.remove(self.checkouts["corpus"] / missing)
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((self.site / "assets/js/aesthetic-mixer.js").exists())
        self.assertFalse(vendor.MANIFEST.exists())

    def test_symlink_source_is_refused(self):
        outside = self.root / "outside.js"
        outside.write_text("outside\n", encoding="utf-8")
        link = self.checkouts["eido"] / "src/simplex-pad.js"
        os.remove(link)
        os.symlink(outside, link)
        # Commit the symlink so the tree is clean; the link itself is
        # what must be refused.
        self.git(self.checkouts["eido"], "add", "-A")
        self.git(self.checkouts["eido"], "commit", "-qm", "symlink")
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((self.site / "assets/js/simplex-pad.js").exists())

    def test_symlink_destination_is_refused_and_target_kept(self):
        victim = self.root / "victim.txt"
        victim.write_text("victim\n", encoding="utf-8")
        dst = self.site / "assets/js/cell-layout.js"
        dst.parent.mkdir(parents=True)
        os.symlink(victim, dst)
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertEqual(victim.read_text(encoding="utf-8"), "victim\n")

    def test_malformed_existing_manifest_is_refused_before_copying(self):
        for text in ('{"sources": []}', "{bad json"):
            vendor.MANIFEST.write_text(text, encoding="utf-8")
            with self.assertRaises(SystemExit):
                vendor.vendor(self.checkouts)
            self.assertFalse((self.site / "assets/js/aesthetic-mixer.js").exists())

    def test_unknown_source_is_refused(self):
        with self.assertRaises(SystemExit):
            vendor.vendor({"other": self.checkouts["eido"]})

    def test_symlinked_vendored_file_fails_check(self):
        vendor.vendor(self.checkouts)
        local = self.site / "assets/js/glyph-font.js"
        copy_path = self.root / "copy.js"
        copy_path.write_bytes(local.read_bytes())
        os.remove(local)
        os.symlink(copy_path, local)
        self.assertTrue(
            any("glyph-font.js" in e for e in vendor.check())
        )

    def test_invalid_utf8_manifest_returns_error(self):
        vendor.MANIFEST.write_bytes(b"\xff\xfe{}")
        self.assertTrue(any("cannot read" in e for e in vendor.check()))

    def test_assume_unchanged_edit_is_refused_and_nothing_is_written(self):
        checkout = self.checkouts["eido"]
        self.git(checkout, "update-index", "--assume-unchanged", "src/aesthetic-mixer.js")
        (checkout / "src/aesthetic-mixer.js").write_text(
            "uncommitted\n", encoding="utf-8"
        )
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((self.site / "assets/js/aesthetic-mixer.js").exists())
        self.assertFalse(vendor.MANIFEST.exists())

    def test_skip_worktree_edit_is_refused_and_nothing_is_written(self):
        checkout = self.checkouts["eido"]
        self.git(checkout, "update-index", "--skip-worktree", "src/simplex-pad.js")
        (checkout / "src/simplex-pad.js").write_text(
            "uncommitted\n", encoding="utf-8"
        )
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((self.site / "assets/js/simplex-pad.js").exists())
        self.assertFalse(vendor.MANIFEST.exists())

    def test_crlf_checkout_copies_the_blob_bytes_at_head(self):
        checkout = self.checkouts["eido"]
        (checkout / ".gitattributes").write_text(
            "src/*.js text eol=crlf\n", encoding="utf-8"
        )
        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-qm", "crlf attributes")
        self.heads["eido"] = self.git(checkout, "rev-parse", "HEAD").strip()
        for path in (checkout / "src").glob("*.js"):
            path.unlink()
        self.git(checkout, "checkout", "--", "src")
        self.assertIn(b"\r\n", (checkout / "src/aesthetic-mixer.js").read_bytes())
        manifest = vendor.vendor(self.checkouts)
        copied = (self.site / "assets/js/aesthetic-mixer.js").read_bytes()
        self.assertEqual(copied, b"eido:src/aesthetic-mixer.js\n")
        self.assertEqual(manifest["sources"]["eido"]["commit"], self.heads["eido"])
        self.assertEqual(vendor.check(), [])

    def test_symlinked_parent_directory_fails_check(self):
        vendor.vendor(self.checkouts)
        outside = self.root / "outside-js"
        outside.mkdir()
        for path in (self.site / "assets/js").iterdir():
            (outside / path.name).write_bytes(path.read_bytes())
            path.unlink()
        (self.site / "assets/js").rmdir()
        os.symlink(outside, self.site / "assets/js")
        errors = vendor.check()
        self.assertTrue(any("assets/js" in e for e in errors))

    def test_hard_linked_destination_is_refused_and_target_kept(self):
        victim = self.root / "victim.txt"
        victim.write_text("victim\n", encoding="utf-8")
        dst = self.site / "assets/js/cell-layout.js"
        dst.parent.mkdir(parents=True)
        os.link(victim, dst)
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertEqual(victim.read_text(encoding="utf-8"), "victim\n")

    def test_symlinked_site_directory_is_refused(self):
        real_site = self.root / "real-site"
        self.site.rename(real_site)
        os.symlink(real_site, self.site)
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((real_site / "assets/js/aesthetic-mixer.js").exists())
        self.assertTrue(any("site is a symlink" in e for e in vendor.check()))

    def test_duplicate_manifest_key_is_refused_before_copying(self):
        vendor.MANIFEST.write_text(
            '{"sources": {}, "sources": {}}', encoding="utf-8"
        )
        with self.assertRaises(SystemExit):
            vendor.vendor(self.checkouts)
        self.assertFalse((self.site / "assets/js/aesthetic-mixer.js").exists())


if __name__ == "__main__":
    unittest.main()
