#!/usr/bin/env python3
"""Tests for the w3ft.org host check in verify_siliconcordat_bundle.py."""

from __future__ import annotations

import importlib.util
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"failed to load module spec for {name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


verify = _load("verify_siliconcordat_bundle")


class WeftHrefOkTest(unittest.TestCase):
    def test_accepts_plain_w3ft_org_links(self) -> None:
        for href in (
            "https://w3ft.org/papers/",
            "https://w3ft.org",
            "https://W3FT.ORG/papers/",
            "HTTPS://w3ft.org/papers/",
            "https://w3ft.org:443/papers/",
            "https://w3ft.org/!",
            "https://w3ft.org/~",
            "https://w3ft.org/caf\u00e9",
        ):
            with self.subTest(href=href):
                self.assertTrue(verify.weft_href_ok(href))

    def test_rejects_look_alike_hosts(self) -> None:
        for href in (
            "https://w3ft.org.evil.com/x",
            "https://evil-w3ft.org/x",
            "https://evil.com/w3ft.org/x",
            "https://w3ft.org./x",
            "https://w3ft.org%2f.evil.com/x",
            "https://evil.com%40w3ft.org/x",
        ):
            with self.subTest(href=href):
                self.assertFalse(verify.weft_href_ok(href))

    def test_rejects_wrong_scheme_or_missing_scheme(self) -> None:
        for href in (
            "",
            "http://w3ft.org/x",
            "javascript://w3ft.org/%0aalert(1)",
            "w3ft.org/x",
            "//w3ft.org/x",
            "https:w3ft.org/x",
            "https:///w3ft.org/x",
        ):
            with self.subTest(href=href):
                self.assertFalse(verify.weft_href_ok(href))

    def test_rejects_backslash_and_userinfo_authority_confusion(self) -> None:
        for href in (
            "https://evil.com\\@w3ft.org/x",
            "https://w3ft.org\\@evil.com/x",
            "https://w3ft.org/papers\\x",
            "https:\\\\w3ft.org/x",
            "https://user:pass@w3ft.org/x",
            "https://user@w3ft.org/x",
            "https://:pass@w3ft.org/x",
            "https://@w3ft.org/x",
            "https://:@w3ft.org/x",
            "https://evil.com:443@w3ft.org/x",
        ):
            with self.subTest(href=href):
                self.assertFalse(verify.weft_href_ok(href))

    def test_rejects_malformed_or_non_443_ports_and_ipv6_literals(self) -> None:
        for href in (
            "https://w3ft.org:80/x",
            "https://w3ft.org:442/x",
            "https://w3ft.org:444/x",
            "https://w3ft.org:8443/x",
            "https://w3ft.org:0/x",
            "https://w3ft.org:abc/x",
            "https://w3ft.org:99999/x",
            "https://w3ft.org:-1/x",
            "https://[w3ft.org]/x",
            "https://[::1]/x",
            "https://[::1]:443/x",
            "https://[::1/x",
        ):
            with self.subTest(href=href):
                self.assertFalse(verify.weft_href_ok(href))

    def test_rejects_whitespace_and_control_characters(self) -> None:
        for href in (
            " https://w3ft.org/x",
            "https://w3ft.org/x ",
            "https://w3ft.org/a b",
            "https://w3\tft.org/x",
            "https://w3\nft.org/x",
            "https://w3\rft.org/x",
            "\x00https://w3ft.org/x",
            "\x1fhttps://w3ft.org/x",
            "https://w3ft.org/\x7f",
        ):
            with self.subTest(href=href):
                self.assertFalse(verify.weft_href_ok(href))


class CheckLabPagesTest(unittest.TestCase):
    def _dist(self, index_html: str) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name)
        (dist / "index.html").write_text(index_html, encoding="utf-8")
        (dist / "styles.css").write_text(":root { --gold: #d9c7a0; }\n", encoding="utf-8")
        (dist / "ml").mkdir()
        (dist / "ml" / "index.html").write_text("<p>ml</p>\n", encoding="utf-8")
        (dist / "assets").mkdir()
        return dist

    def _patched(self, dist: Path):
        return (
            mock.patch.object(verify, "DIST", dist),
            mock.patch.object(verify, "WEFT", dist / "weft"),
        )

    def test_good_w3ft_links_pass(self) -> None:
        dist = self._dist(
            '<a href="https://w3ft.org/papers/">papers</a>\n'
            '<a href="https://w3ft.org">home</a>\n'
        )
        patches = self._patched(dist)
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        verify.check_lab_pages()

    def test_bad_w3ft_hrefs_fail_closed_and_name_the_href(self) -> None:
        for bad in (
            "https://w3ft.org.evil.com/x",
            "https://evil.com\\@w3ft.org/x",
            "https://user:pass@w3ft.org/x",
            "https://[w3ft.org]/x",
            "https://w3ft.org:abc/x",
            "https://w3ft.org:99999/x",
        ):
            with self.subTest(bad=bad):
                dist = self._dist(f'<a href="{bad}">papers</a>\n')
                stderr = io.StringIO()
                with (
                    mock.patch.object(verify, "DIST", dist),
                    mock.patch.object(verify, "WEFT", dist / "weft"),
                    redirect_stderr(stderr),
                    self.assertRaises(SystemExit) as cm,
                ):
                    verify.check_lab_pages()
                self.assertEqual(cm.exception.code, 1)
                self.assertIn(repr(bad), stderr.getvalue())


class HrefFormsTest(unittest.TestCase):
    def _check_lab(self, html: str) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name)
        (dist / "index.html").write_text(html, encoding="utf-8")
        (dist / "styles.css").write_text(
            ":root { --gold: #d9c7a0; }\n", encoding="utf-8"
        )
        (dist / "ml").mkdir()
        (dist / "ml" / "index.html").write_text("<p>ml</p>\n", encoding="utf-8")
        (dist / "assets").mkdir()
        with (
            mock.patch.object(verify, "DIST", dist),
            mock.patch.object(verify, "WEFT", dist / "weft"),
        ):
            verify.check_lab_pages()

    def test_bad_w3ft_href_in_any_form_fails(self) -> None:
        for html in (
            "<a href='https://w3ft.org.evil.com/x'>papers</a>\n",
            '<a href = "https://w3ft.org.evil.com/x">papers</a>\n',
            "<a href=https://w3ft.org.evil.com/x>papers</a>\n",
        ):
            with self.subTest(html=html):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self._check_lab(html)

    def test_weft_mirror_href_in_any_form_fails(self) -> None:
        for html in (
            "<a href='/weft/papers/'>papers</a>\n",
            '<a href = "/weft/papers/">papers</a>\n',
            "<a href=/weft/papers/>papers</a>\n",
        ):
            with self.subTest(html=html):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self._check_lab(html)

    def test_good_href_forms_pass(self) -> None:
        self._check_lab(
            "<a href='https://w3ft.org/papers/'>papers</a>\n"
            '<a href = "https://w3ft.org">home</a>\n'
            "<a href=https://example.com/x>other</a>\n"
        )


class WeftRewriteTextKindsTest(unittest.TestCase):
    def _check_rewrites(self, files: dict[str, str]) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name)
        weft = dist / "weft"
        weft.mkdir()
        (weft / "index.html").write_text(
            '<a href="/weft/assets/site.css">a</a>'
            '<a href="/weft/papers/">p</a>\n',
            encoding="utf-8",
        )
        for name, text in files.items():
            (weft / name).write_text(text, encoding="utf-8")
        with (
            mock.patch.object(verify, "DIST", dist),
            mock.patch.object(verify, "WEFT", weft),
        ):
            verify.check_weft_rewrites()

    def test_unprefixed_path_in_each_text_kind_fails(self) -> None:
        for name in ("fig.svg", "widget.jsx", "notes.txt", "mod.mjs", "data.xml", "page"):
            with self.subTest(name=name):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self._check_rewrites({name: '<a href="/assets/evil.css">x</a>\n'})

    def test_prefixed_path_in_svg_passes(self) -> None:
        self._check_rewrites({"fig.svg": '<a href="/weft/assets/site.css">x</a>\n'})


class HeadersCatchallTest(unittest.TestCase):
    def _check_headers(self, text: str) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        weft = Path(tmp.name)
        (weft / "_headers").write_text(text, encoding="utf-8")
        with mock.patch.object(verify, "WEFT", weft):
            verify.check_headers_catchall()

    def test_comment_only_catchall_fails(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self._check_headers("# /weft/*\n")

    def test_exact_rule_line_passes(self) -> None:
        self._check_headers("/weft/*\n  X-Test: 1\n")
        self._check_headers("/weft/*\r\n  X-Test: 1\r\n")

    def test_unprefixed_catchall_fails(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self._check_headers("/*\n  X-Test: 1\n/weft/*\n  X-Test: 1\n")

class BundleShapeTest(unittest.TestCase):
    def _dist(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name)
        weft = dist / "weft"
        weft.mkdir()
        (weft / "index.html").write_text(
            '<a href="/weft/assets/site.css">a</a>'
            '<a href="/weft/papers/">p</a>\n',
            encoding="utf-8",
        )
        (weft / "_headers").write_text("/weft/*\n  X-Test: 1\n", encoding="utf-8")
        (dist / "index.html").write_text(
            '<a href="https://w3ft.org/papers/">papers</a>\n', encoding="utf-8"
        )
        (dist / "styles.css").write_text(
            ":root { --gold: #d9c7a0; }\n", encoding="utf-8"
        )
        (dist / "ml").mkdir()
        (dist / "ml" / "index.html").write_text("<p>ml</p>\n", encoding="utf-8")
        (dist / "assets").mkdir()
        return dist

    def _run(self, dist: Path, fn) -> None:
        with (
            mock.patch.object(verify, "DIST", dist),
            mock.patch.object(verify, "WEFT", dist / "weft"),
        ):
            fn()

    def _fails(self, dist: Path, fn) -> str:
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as cm:
            self._run(dist, fn)
        self.assertEqual(cm.exception.code, 1)
        return stderr.getvalue()

    def test_good_bundle_passes_each_check(self) -> None:
        dist = self._dist()
        for fn in (
            verify.check_exists,
            verify.check_retired_absent,
            verify.check_weft_rewrites,
            verify.check_headers_catchall,
            verify.check_lab_pages,
        ):
            self._run(dist, fn)

    def test_broken_retired_symlink_fails(self) -> None:
        dist = self._dist()
        target = dist / "weft" / "assets" / "js"
        target.mkdir(parents=True)
        (target / "weft-loom.js").symlink_to(dist / "missing.js")
        self.assertIn("retired path", self._fails(dist, verify.check_retired_absent))

    def test_symlink_in_weft_tree_fails(self) -> None:
        dist = self._dist()
        (dist / "weft" / "linked.html").symlink_to(dist / "weft" / "index.html")
        self.assertIn("symlink", self._fails(dist, verify.check_weft_rewrites))

    def test_exact_and_encoded_unprefixed_paths_fail(self) -> None:
        for text in (
            '<a href="/assets">a</a>',
            '<a href="/papers?x=1">p</a>',
            '<a href="/papers#top">p</a>',
            '<a href="/%61ssets/evil.css">a</a>',
            '<a href="&#47;assets/evil.css">a</a>',
            '<a href="%2fassets%2fevil.css">a</a>',
        ):
            with self.subTest(text=text):
                dist = self._dist()
                (dist / "weft" / "extra.html").write_text(text, encoding="utf-8")
                self._fails(dist, verify.check_weft_rewrites)

    def test_similar_paths_pass(self) -> None:
        dist = self._dist()
        (dist / "weft" / "extra.html").write_text(
            '<a href="/assets-foo">a</a><a href="/assetsxyz">b</a>'
            '<a href="x/assets/y">c</a>\n',
            encoding="utf-8",
        )
        self._run(dist, verify.check_weft_rewrites)

    def test_htm_and_xhtml_files_are_scanned(self) -> None:
        for name in ("page.htm", "page.xhtml"):
            with self.subTest(name=name):
                dist = self._dist()
                (dist / "weft" / name).write_text(
                    '<a href="/assets/evil.css">a</a>', encoding="utf-8"
                )
                self._fails(dist, verify.check_weft_rewrites)

    def test_missing_headers_fails_by_name(self) -> None:
        dist = self._dist()
        (dist / "weft" / "_headers").unlink()
        self.assertIn("_headers", self._fails(dist, verify.check_headers_catchall))

    def test_missing_lab_files_fail_by_name(self) -> None:
        for rel in ("index.html", "styles.css", "ml/index.html"):
            with self.subTest(rel=rel):
                dist = self._dist()
                (dist / rel).unlink()
                self.assertIn(rel, self._fails(dist, verify.check_lab_pages))

    def test_encoded_mirror_and_other_url_attributes_fail(self) -> None:
        for html_text in (
            '<a href="/%77eft/papers">m</a>',
            '<a href="&#47;weft/papers">m</a>',
            '<img src="https://w3ft.org.evil.example/x">',
            '<form action="https://w3ft.org.evil.example/">',
            '<button formaction="https://w3ft.org.evil.example/">go</button>',
            '<video poster="https://w3ft.org.evil.example/x.png"></video>',
            '<a href="https://w3ft&#46;org.evil.example/">x</a>',
        ):
            with self.subTest(html=html_text):
                dist = self._dist()
                (dist / "index.html").write_text(html_text, encoding="utf-8")
                self._fails(dist, verify.check_lab_pages)

    def test_valid_encoded_path_on_w3ft_passes(self) -> None:
        dist = self._dist()
        (dist / "index.html").write_text(
            '<a href="https://w3ft.org/papers/a%20b">papers</a>\n',
            encoding="utf-8",
        )
        self._run(dist, verify.check_lab_pages)


class BrowserFormTest(unittest.TestCase):
    """Forms a browser resolves to an unprefixed path, a look-alike
    host, or the /weft mirror, which the checks used to pass."""

    def _dist(self) -> Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name)
        weft = dist / "weft"
        weft.mkdir()
        (weft / "index.html").write_text(
            '<a href="/weft/assets/site.css">a</a>'
            '<a href="/weft/papers/">p</a>\n',
            encoding="utf-8",
        )
        (weft / "_headers").write_text("/weft/*\n  X-Test: 1\n", encoding="utf-8")
        (dist / "index.html").write_text("<p>lab</p>\n", encoding="utf-8")
        (dist / "styles.css").write_text(
            ":root { --gold: #d9c7a0; }\n", encoding="utf-8"
        )
        (dist / "ml").mkdir()
        (dist / "ml" / "index.html").write_text("<p>ml</p>\n", encoding="utf-8")
        (dist / "assets").mkdir()
        return dist

    def _run(self, dist: Path, fn) -> None:
        with (
            mock.patch.object(verify, "DIST", dist),
            mock.patch.object(verify, "WEFT", dist / "weft"),
        ):
            fn()

    def _fails(self, dist: Path, fn) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self._run(dist, fn)

    def test_backslash_tab_and_entity_paths_fail(self) -> None:
        for text in (
            '<a href="/assets\\evil.css">a</a>',
            '<a href="\\assets\\evil.css">a</a>',
            '<a href="/\\assets/evil.css">a</a>',
            '<a href="/ass\tets/evil.css">a</a>',
            '<a href="/ass\nets/evil.css">a</a>',
            '<a href="/ass&#9;ets/evil.css">a</a>',
            '<a href="&#47assets/evil.css">a</a>',
            '<a href="&#92;assets/evil.css">a</a>',
        ):
            with self.subTest(text=text):
                dist = self._dist()
                (dist / "weft" / "extra.html").write_text(text, encoding="utf-8")
                self._fails(dist, verify.check_weft_rewrites)

    def test_windows_and_similar_paths_pass(self) -> None:
        dist = self._dist()
        (dist / "weft" / "extra.html").write_text(
            "<p>C:\\assets\\evil.css and x/assets/y and /assets-foo</p>"
            "<script>const m = /\\/papers\\/([^/]+)\\//;</script>\n",
            encoding="utf-8",
        )
        self._run(dist, verify.check_weft_rewrites)

    def test_md_and_map_files_are_scanned(self) -> None:
        for name in ("notes.md", "app.js.map", "app.webmanifest"):
            with self.subTest(name=name):
                dist = self._dist()
                (dist / "weft" / name).write_text(
                    '<a href="/assets/evil.css">a</a>', encoding="utf-8"
                )
                self._fails(dist, verify.check_weft_rewrites)

    def test_lookalike_presence_does_not_count(self) -> None:
        dist = self._dist()
        (dist / "weft" / "index.html").write_text(
            "<!-- /weft/assets-foo /weft/papers-foo -->\n", encoding="utf-8"
        )
        self._fails(dist, verify.check_weft_rewrites)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_fifo_in_weft_tree_fails(self) -> None:
        dist = self._dist()
        os.mkfifo(dist / "weft" / "pipe")
        self._fails(dist, verify.check_weft_rewrites)

    def test_headers_rule_line_with_space_fails(self) -> None:
        dist = self._dist()
        (dist / "weft" / "_headers").write_text(
            "/* # all\n  X-Test: 1\n/weft/*\n  X-Test: 1\n", encoding="utf-8"
        )
        self._fails(dist, verify.check_headers_catchall)

    def test_lab_url_forms_with_lookalike_host_fail(self) -> None:
        evil = "https://w3ft.org.evil.example/x"
        for html_text in (
            f'<img srcset="{evil}.png 1x">',
            f'<meta http-equiv="refresh" content="0; url={evil}">',
            f'<object data="{evil}"></object>',
            f'<a ping="{evil}" href="/x">m</a>',
            f"<style>.a {{ background: url({evil}.png); }}</style>",
        ):
            with self.subTest(html=html_text):
                dist = self._dist()
                (dist / "index.html").write_text(html_text, encoding="utf-8")
                self._fails(dist, verify.check_lab_pages)
        for css in (
            f'@import "{evil}.css";\n:root {{ --gold: #d9c7a0; }}\n',
            f".a {{ background: url({evil}.png); }}\n"
            ":root { --gold: #d9c7a0; }\n",
        ):
            with self.subTest(css=css):
                dist = self._dist()
                (dist / "styles.css").write_text(css, encoding="utf-8")
                self._fails(dist, verify.check_lab_pages)

    def test_good_lab_url_forms_pass(self) -> None:
        dist = self._dist()
        (dist / "index.html").write_text(
            '<img srcset="https://w3ft.org/x.png 1x, /assets/x.png 2x">'
            '<meta http-equiv="refresh" content="5">'
            '<a href="https://w3ft.org/papers/">papers</a>\n',
            encoding="utf-8",
        )
        self._run(dist, verify.check_lab_pages)

    def test_relative_and_dot_segment_mirror_links_fail(self) -> None:
        for html_text in (
            '<a href="weft/papers">m</a>',
            '<a href="./weft/papers">m</a>',
            '<a href="/ml/../weft/papers">m</a>',
            '<a href="\\weft\\papers">m</a>',
            '<a href="/we\tft/papers">m</a>',
        ):
            with self.subTest(html=html_text):
                dist = self._dist()
                (dist / "index.html").write_text(html_text, encoding="utf-8")
                self._fails(dist, verify.check_lab_pages)
        dist = self._dist()
        (dist / "ml" / "index.html").write_text(
            '<a href="../weft/papers">m</a>', encoding="utf-8"
        )
        self._fails(dist, verify.check_lab_pages)

    def test_ml_relative_weft_and_planned_mirror_pass(self) -> None:
        dist = self._dist()
        (dist / "ml" / "index.html").write_text(
            '<a href="weft/papers">m</a>', encoding="utf-8"
        )
        self._run(dist, verify.check_lab_pages)
        dist = self._dist()
        (dist / "index.html").write_text(
            "<p>siliconcordat.com/weft is planned</p>"
            '<a href="weft/papers">m</a>\n',
            encoding="utf-8",
        )
        self._run(dist, verify.check_lab_pages)

    def test_missing_assets_dir_fails(self) -> None:
        dist = self._dist()
        (dist / "assets").rmdir()
        self._fails(dist, verify.check_lab_pages)


if __name__ == "__main__":
    unittest.main()
