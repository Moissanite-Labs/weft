#!/usr/bin/env python3
"""Tests for the Pages staging allow list in sync_pages_seed.py."""

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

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
        seed.stage_pages_dist(self.dist)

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

    def plant(self, rel, content="planted"):
        path = os.path.join(self.site, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def test_declared_hidden_file_stages_and_undeclared_hidden_refuses(self):
        self.plant(os.path.join(".well-known", "security.txt"), "contact")
        old = seed.PUBLIC_PAGES_FILES
        seed.PUBLIC_PAGES_FILES = old + (".well-known/security.txt",)
        self.addCleanup(setattr, seed, "PUBLIC_PAGES_FILES", old)
        seed.stage_pages_dist(self.dist)
        staged = os.path.join(self.dist, ".well-known", "security.txt")
        with open(staged, encoding="utf-8") as f:
            self.assertEqual(f.read(), "contact")
        self.plant(os.path.join("assets", ".env"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        self.assertTrue(os.path.isfile(os.path.join(self.dist, "index.html")))

    def test_hidden_and_secret_and_backup_names_are_refused(self):
        for rel in (
            os.path.join("assets", ".env"),
            os.path.join("assets", ".git", "config"),
            os.path.join("widgets", "id_rsa"),
            os.path.join("widgets", "id_ed25519.pub"),
            os.path.join("assets", "tls.pem"),
            os.path.join("assets", "tls.key"),
            os.path.join("assets", "credentials.json"),
            os.path.join("assets", "index.html.bak"),
            os.path.join("assets", "site.css~"),
        ):
            with self.subTest(rel=rel):
                path = self.plant(rel)
                with self.assertRaises(RuntimeError):
                    seed.stage_pages_dist(self.dist)
                os.remove(path)
                # Remove directories the plant created, such as assets/.git.
                # A leftover hidden directory would refuse every later case
                # on the hidden rule and mask the secret and backup rules.
                parent = os.path.dirname(path)
                while os.path.dirname(parent) != self.site:
                    try:
                        os.rmdir(parent)
                    except OSError:
                        break
                    parent = os.path.dirname(parent)

    def test_forbidden_name_with_any_extension_is_refused(self):
        for rel in (
            os.path.join("assets", "corpus.md"),
            os.path.join("papers", "program.md"),
            os.path.join("assets", "Corpus.TXT"),
            os.path.join("assets", "mission.txt"),
            os.path.join("assets", "wiki.html"),
        ):
            with self.subTest(rel=rel):
                path = self.plant(rel)
                with self.assertRaises(RuntimeError):
                    seed.stage_pages_dist(self.dist)
                os.remove(path)

    def test_hard_linked_file_is_refused_and_old_dist_survives(self):
        seed.stage_pages_dist(self.dist)
        outside = os.path.join(self.outside, "secret.txt")
        with open(outside, "w", encoding="utf-8") as f:
            f.write("outside")
        os.link(outside, os.path.join(self.site, "assets", "leak.md"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        self.assertTrue(os.path.isfile(os.path.join(self.dist, "index.html")))
        self.assertFalse(os.path.exists(os.path.join(self.dist, "assets", "leak.md")))

    def test_non_regular_file_is_refused_before_removal(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no mkfifo on this platform")
        seed.stage_pages_dist(self.dist)
        os.mkfifo(os.path.join(self.site, "assets", "pipe"))
        with self.assertRaises(RuntimeError):
            seed.stage_pages_dist(self.dist)
        self.assertTrue(os.path.isfile(os.path.join(self.dist, "index.html")))

    def test_write_destination_refuses_symlink_and_directory(self):
        target = os.path.join(self.outside, "target.json")
        with open(target, "w", encoding="utf-8") as f:
            f.write("keep")
        link = os.path.join(self.tmp.name, "seed-manifest.json")
        os.symlink(target, link)
        with self.assertRaises(RuntimeError):
            seed._check_write_destination(link)
        with self.assertRaises(RuntimeError):
            seed._check_write_destination(self.outside)
        seed._check_write_destination(target)
        seed._check_write_destination(os.path.join(self.tmp.name, "missing.json"))

    def test_sync_docs_seed_checks_destinations_before_writing(self):
        aywa = os.path.join(self.root, "aywa")
        web = os.path.join(aywa, "web")
        data = os.path.join(web, "data")
        shaders = os.path.join(web, "assets", "shaders")
        os.makedirs(aywa)
        with open(os.path.join(aywa, "dashboard_layout.wgsl"), "w", encoding="utf-8") as f:
            f.write("shader")
        for name, value in (
            ("AYWA", aywa),
            ("AYWA_WEB", web),
            ("AYWA_WEB_DATA", data),
            ("AYWA_WEB_SHADERS", shaders),
        ):
            old = getattr(seed, name)
            setattr(seed, name, value)
            self.addCleanup(setattr, seed, name, old)

        calls = []

        def harvest(out_dir, live=False):
            calls.append((out_dir, live))

        harvester = types.ModuleType("weft.runtime.telemetry.harvester")
        harvester.harvest_moissanite_telemetry = harvest
        stubs = {
            name: types.ModuleType(name)
            for name in ("weft", "weft.runtime", "weft.runtime.telemetry")
        }
        stubs["weft.runtime.telemetry.harvester"] = harvester

        target = os.path.join(self.outside, "target.json")
        with open(target, "w", encoding="utf-8") as f:
            f.write("keep")
        manifest = os.path.join(self.site, "seed-manifest.json")
        os.remove(manifest)
        os.symlink(target, manifest)
        with mock.patch.dict(sys.modules, stubs):
            with self.assertRaises(RuntimeError):
                seed.sync_docs_seed()
        self.assertEqual(calls, [])
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep")

        os.remove(manifest)
        os.makedirs(shaders)
        shader_target = os.path.join(self.outside, "shader.wgsl")
        with open(shader_target, "w", encoding="utf-8") as f:
            f.write("keep")
        os.symlink(shader_target, os.path.join(shaders, "dashboard_layout.wgsl"))
        with mock.patch.dict(sys.modules, stubs):
            with self.assertRaises(RuntimeError):
                seed.sync_docs_seed()
        self.assertEqual(calls, [])
        with open(shader_target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "keep")
        self.assertFalse(os.path.exists(manifest))

        os.remove(os.path.join(shaders, "dashboard_layout.wgsl"))
        with mock.patch.dict(sys.modules, stubs):
            result = seed.sync_docs_seed()
        self.assertEqual(result["status"], "OK")
        self.assertEqual(calls, [(data, False)])
        with open(os.path.join(shaders, "dashboard_layout.wgsl"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "shader")
        with open(manifest, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["source"], "weft/runtime/aywa/web")


if __name__ == "__main__":
    unittest.main()
