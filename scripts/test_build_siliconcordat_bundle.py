#!/usr/bin/env python3
"""Tests that the weft site_tree pin matches HEAD:site, survives a squash,
and that a dirty working-tree site/ cannot pass the pin check."""

from __future__ import annotations

import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bundle = _load("build_siliconcordat_bundle")


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
    )


def _init_repo(path: Path) -> str:
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.name", "pin-test")
    _git(path, "config", "user.email", "pin-test@example.com")
    (path / "site").mkdir()
    (path / "site" / "index.html").write_text("<h1>weft</h1>\n", encoding="utf-8")
    _git(path, "add", "site/index.html")
    _git(path, "commit", "-m", "initial site")
    return _git(path, "rev-parse", "HEAD:site").stdout.strip()


def _site_tree(path: Path, rev: str = "HEAD") -> str:
    return _git(path, "rev-parse", f"{rev}:site").stdout.strip()


class BundleAssertWeftPinTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.site_tree = _init_repo(self.root)
        self.patches = [
            mock.patch.object(bundle, "ROOT", self.root),
            mock.patch.object(bundle, "SITE", self.root / "site"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def _pin(self, site_tree: str) -> dict:
        return {"weft": {"site_tree": site_tree}}

    def test_missing_site_tree_exits(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
            bundle.assert_weft_pin({"weft": {}})
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("site_tree pin is missing", stderr.getvalue())

    def test_unresolvable_site_tree_exits(self) -> None:
        missing = "0" * 40
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
            bundle.assert_weft_pin(self._pin(missing))
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("cannot be resolved", stderr.getvalue())
        self.assertIn(missing, stderr.getvalue())

    def test_mismatched_site_tree_exits(self) -> None:
        _git(self.root, "checkout", "-b", "other")
        (self.root / "site" / "index.html").write_text("<h1>other</h1>\n", encoding="utf-8")
        _git(self.root, "add", "site/index.html")
        _git(self.root, "commit", "-m", "other site")
        other_tree = _site_tree(self.root)
        _git(self.root, "checkout", "main")
        self.assertNotEqual(other_tree, self.site_tree)
        # The other tree is still in the object database, but it is not HEAD:site.
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
            bundle.assert_weft_pin(self._pin(other_tree))
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("does not match the pinned weft site tree", stderr.getvalue())
        self.assertIn(other_tree, stderr.getvalue())
        self.assertIn(self.site_tree, stderr.getvalue())

    def test_matching_site_tree_passes(self) -> None:
        bundle.assert_weft_pin(self._pin(self.site_tree))

    def test_pin_survives_squash_of_a_site_changing_branch(self) -> None:
        # Main is self.site_tree. A branch changes site/ and pins the new tree.
        _git(self.root, "checkout", "-b", "feature")
        (self.root / "site" / "index.html").write_text("<h1>feature</h1>\n", encoding="utf-8")
        _git(self.root, "add", "site/index.html")
        _git(self.root, "commit", "-m", "feature site")
        feature_tip = _git(self.root, "rev-parse", "HEAD").stdout.strip()
        feature_tree = _site_tree(self.root)
        self.assertNotEqual(feature_tree, self.site_tree)
        bundle.assert_weft_pin(self._pin(feature_tree))

        # Squash landing onto main: the branch tip is not an ancestor of the
        # squash commit, but site/ (and the pin) are unchanged, so the check
        # still passes.
        _git(self.root, "checkout", "main")
        _git(self.root, "merge", "--squash", "feature")
        _git(self.root, "commit", "-m", "squash feature")
        squash = _git(self.root, "rev-parse", "HEAD").stdout.strip()
        ancestry = _git(
            self.root, "merge-base", "--is-ancestor", feature_tip, squash, check=False
        )
        self.assertNotEqual(ancestry.returncode, 0)
        self.assertEqual(_site_tree(self.root), feature_tree)
        bundle.assert_weft_pin(self._pin(feature_tree))


    def _assert_dirty_site_exits(self, entry: str) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
            bundle.assert_weft_pin(self._pin(self.site_tree))
        self.assertEqual(cm.exception.code, 1)
        self.assertIn("site/ has local changes", stderr.getvalue())
        self.assertIn(entry, stderr.getvalue())

    def test_modified_site_file_exits(self) -> None:
        (self.root / "site" / "index.html").write_text(
            "<h1>dirty</h1>\n", encoding="utf-8"
        )
        self._assert_dirty_site_exits("site/index.html")

    def test_staged_site_file_exits(self) -> None:
        (self.root / "site" / "index.html").write_text(
            "<h1>staged</h1>\n", encoding="utf-8"
        )
        _git(self.root, "add", "site/index.html")
        self._assert_dirty_site_exits("site/index.html")

    def test_untracked_site_file_exits(self) -> None:
        (self.root / "site" / "new.html").write_text(
            "<h1>new</h1>\n", encoding="utf-8"
        )
        self._assert_dirty_site_exits("site/new.html")

    def test_deleted_site_file_exits(self) -> None:
        (self.root / "site" / "index.html").unlink()
        self._assert_dirty_site_exits("site/index.html")

    def test_ignored_site_file_exits(self) -> None:
        (self.root / ".gitignore").write_text("site/ignored.txt\n", encoding="utf-8")
        (self.root / "site" / "ignored.txt").write_text("dirty\n", encoding="utf-8")
        self._assert_dirty_site_exits("site/ignored.txt")

    def test_assume_unchanged_site_file_exits(self) -> None:
        _git(self.root, "update-index", "--assume-unchanged", "site/index.html")
        (self.root / "site" / "index.html").write_text(
            "<h1>hidden</h1>\n", encoding="utf-8"
        )
        self._assert_dirty_site_exits("site/index.html")

    def test_dirty_file_outside_site_passes(self) -> None:
        (self.root / "notes.txt").write_text("dirty\n", encoding="utf-8")
        bundle.assert_weft_pin(self._pin(self.site_tree))


def _valid_manifest() -> dict:
    return {
        "weft": {
            "repo": "https://github.com/Moissanite-Labs/weft",
            "site_tree": "b" * 40,
            "site_path": "site",
        },
        "lab_site": {
            "repo": "https://github.com/Moissanite-Labs/.github",
            "sha": "a" * 40,
            "docs_path": "docs",
        },
    }


class ManifestValidationTest(unittest.TestCase):
    def _assert_manifest_exits(self, manifest, message: str) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
            bundle.validate_manifest(manifest)
        self.assertEqual(cm.exception.code, 1)
        self.assertIn(message, stderr.getvalue())

    def test_valid_manifest_passes(self) -> None:
        manifest = _valid_manifest()
        self.assertIs(bundle.validate_manifest(manifest), manifest)

    def test_duplicate_manifest_key_exits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sources-manifest.json"
            path.write_text(
                '{"weft": {"site_tree": "' + "a" * 40 + '", "site_tree": "'
                + "b" * 40 + '"}, "lab_site": {}}',
                encoding="utf-8",
            )
            stderr = io.StringIO()
            with mock.patch.object(bundle, "MANIFEST_PATH", path):
                with redirect_stderr(stderr), self.assertRaises(SystemExit):
                    bundle.load_manifest()
            self.assertIn("duplicate key", stderr.getvalue())

    def test_manifest_shape_and_keys(self) -> None:
        self._assert_manifest_exits([], "must be a JSON object")
        manifest = _valid_manifest()
        manifest["lab"] = manifest.pop("lab_site")
        self._assert_manifest_exits(manifest, "keys must be exactly lab_site and weft")
        manifest = _valid_manifest()
        manifest["weft"]["extra"] = "x"
        self._assert_manifest_exits(manifest, "weft keys must be exactly")
        manifest = _valid_manifest()
        del manifest["lab_site"]["docs_path"]
        self._assert_manifest_exits(manifest, "lab_site keys must be exactly")
        manifest = _valid_manifest()
        manifest["lab_site"]["sha"] = 123
        self._assert_manifest_exits(manifest, "lab_site.sha must be a non-empty string")

    def test_manifest_values(self) -> None:
        cases = [
            (("weft", "site_tree"), "B" * 40, "weft.site_tree must be 40"),
            (("weft", "site_tree"), "../..", "weft.site_tree must be 40"),
            (("weft", "site_path"), "elsewhere", "weft.site_path must be site"),
            (("lab_site", "sha"), "../..", "lab_site.sha must be 40"),
            (("lab_site", "sha"), "a" * 39, "lab_site.sha must be 40"),
            (("weft", "site_tree"), "b" * 40 + "\n", "weft.site_tree must be 40"),
            (("lab_site", "sha"), "a" * 40 + "\n", "lab_site.sha must be 40"),
            (("lab_site", "repo"), "http://github.com/x/y", "must be an https URL"),
            (("lab_site", "repo"), "ext::sh -c id", "whitespace"),
            (("lab_site", "repo"), "--upload-pack=id", "must be an https URL"),
            (("lab_site", "repo"), "https://user@github.com/x/y", "userinfo"),
            (("lab_site", "repo"), "https://github.com/x/y z", "whitespace"),
            (("lab_site", "docs_path"), "../outside", "parent parts"),
            (("lab_site", "docs_path"), "/etc", "relative path"),
            (("lab_site", "docs_path"), "docs//nested", "parent parts"),
            (("lab_site", "docs_path"), "docs\\nested", "relative path"),
        ]
        for (section, key), value, message in cases:
            with self.subTest(section=section, key=key, value=value):
                manifest = _valid_manifest()
                manifest[section][key] = value
                self._assert_manifest_exits(manifest, message)

    def test_assert_weft_pin_rejects_bad_shapes(self) -> None:
        for manifest in (
            [],
            {"weft": "x"},
            {"weft": {"site_tree": "../.."}},
            {"weft": {"site_tree": "a" * 40 + "\n"}},
        ):
            with self.subTest(manifest=manifest):
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit):
                    bundle.assert_weft_pin(manifest)


class FetchAndCopyBoundaryTest(unittest.TestCase):
    def test_fetch_rejects_bad_sha_and_repo_before_any_work(self) -> None:
        with mock.patch.object(bundle.shutil, "rmtree") as rmtree, mock.patch.object(
            bundle.subprocess, "run"
        ) as run:
            for sha, repo in [
                ("../..", "https://github.com/x/y.git"),
                ("/tmp/evil", "https://github.com/x/y.git"),
                ("a" * 40, "ext::sh -c id"),
                ("a" * 40, "--upload-pack=id"),
                ("a" * 40 + "\n", "https://github.com/x/y.git"),
            ]:
                with self.subTest(sha=sha, repo=repo):
                    with self.assertRaises(ValueError):
                        bundle.fetch_lab_checkout(sha, repo)
            rmtree.assert_not_called()
            run.assert_not_called()

    def _lab_tree(self, root: Path) -> Path:
        lab = root / "lab"
        (lab / "docs" / "ml").mkdir(parents=True)
        (lab / "docs" / "assets").mkdir()
        for rel in ("docs/index.html", "docs/styles.css", "docs/ml/index.html"):
            (lab / rel).write_text("x\n", encoding="utf-8")
        (lab / "docs" / "assets" / "a.txt").write_text("a\n", encoding="utf-8")
        return lab

    def test_copy_lab_docs_rejects_traversal_and_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lab = self._lab_tree(root)
            with mock.patch.object(bundle, "DIST", root / "dist"):
                with self.assertRaises(ValueError):
                    bundle.copy_lab_docs(lab, "../outside")
                outside = root / "outside.txt"
                outside.write_text("outside\n", encoding="utf-8")
                os.symlink(outside, lab / "docs" / "assets" / "linked.txt")
                with self.assertRaises(ValueError):
                    bundle.copy_lab_docs(lab, "docs")
                self.assertFalse((root / "dist" / "index.html").exists())

    def test_copy_lab_docs_copies_a_clean_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lab = self._lab_tree(root)
            with mock.patch.object(bundle, "DIST", root / "dist"):
                bundle.copy_lab_docs(lab, "docs")
            self.assertTrue((root / "dist" / "index.html").is_file())
            self.assertTrue((root / "dist" / "assets" / "a.txt").is_file())

    def test_copy_weft_tree_refuses_a_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "site"
            site.mkdir()
            (site / "index.html").write_text("x\n", encoding="utf-8")
            outside = root / "outside.txt"
            outside.write_text("outside\n", encoding="utf-8")
            os.symlink(outside, site / "linked.txt")
            with mock.patch.object(bundle, "SITE", site), mock.patch.object(
                bundle, "DIST", root / "dist"
            ):
                with self.assertRaises(ValueError):
                    bundle.copy_weft_tree()
            self.assertFalse((root / "dist" / "weft" / "linked.txt").exists())


if __name__ == "__main__":
    unittest.main()
