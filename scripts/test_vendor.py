#!/usr/bin/env python3
"""Tests for scripts/vendor.py."""

import copy
import hashlib
import json
import os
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


if __name__ == "__main__":
    unittest.main()
