#!/usr/bin/env python3
"""Tests for the site self-test header and widget checks (issue #298)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import site_selftest  # noqa: E402

FIRST_PARTY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; frame-ancestors 'none'; object-src 'none'"
)
WIDGET = (
    "default-src 'none'; script-src 'unsafe-inline' https://www.gstatic.com; "
    "frame-ancestors 'self'"
)


class SiteTreeCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.site = self._tmp.name
        self._old_site = site_selftest.SITE
        self._old_widgets = site_selftest.WIDGETS_DOC
        site_selftest.SITE = self.site
        site_selftest.WIDGETS_DOC = os.path.join(self.site, "widgets")

    def tearDown(self) -> None:
        site_selftest.SITE = self._old_site
        site_selftest.WIDGETS_DOC = self._old_widgets
        self._tmp.cleanup()

    def write_site(self, headers: str, pages: list[str]) -> None:
        with open(os.path.join(self.site, "_headers"), "w", encoding="utf-8") as f:
            f.write(headers)
        for page in pages:
            full = os.path.join(self.site, page)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write("<html></html>")


class TestSecurityHeaders(SiteTreeCase):
    def check(self, headers: str, pages: list[str]) -> dict:
        self.write_site(headers, pages)
        return site_selftest.assert_security_headers()

    def test_first_party_policy_passes(self) -> None:
        result = self.check(f"/\n  Content-Security-Policy: {FIRST_PARTY}\n", ["index.html"])
        self.assertEqual(result, {"pages_checked": 1})

    def test_exported_widget_may_load_third_party_hosts(self) -> None:
        seed = site_selftest.WIDGET_SEEDS[0]
        result = self.check(
            f"/widgets/{seed}\n  Content-Security-Policy: {WIDGET}\n",
            [f"widgets/{seed}.html"],
        )
        self.assertEqual(result, {"pages_checked": 1})

    def test_html_only_rule_does_not_cover_the_served_path(self) -> None:
        # auto-trailing-slash serves a plain file page without .html and
        # redirects the .html path there, so a policy on the .html path
        # alone never reaches the response a reader lands on.
        seed = site_selftest.WIDGET_SEEDS[0]
        with self.assertRaises(AssertionError):
            self.check(
                f"/widgets/{seed}.html\n  Content-Security-Policy: {WIDGET}\n",
                [f"widgets/{seed}.html"],
            )
        with self.assertRaises(AssertionError):
            self.check(
                f"/404.html\n  Content-Security-Policy: {FIRST_PARTY}\n",
                ["404.html"],
            )

    def test_extensionless_rule_covers_a_plain_page(self) -> None:
        result = self.check(
            f"/404\n  Content-Security-Policy: {FIRST_PARTY}\n", ["404.html"]
        )
        self.assertEqual(result, {"pages_checked": 1})

    def test_third_party_sources_fail_in_every_form(self) -> None:
        bad_sources = (
            "https://evil.example",
            "http://evil.example",
            "//evil.example",
            "evil.example",
            "*.evil.example",
            "*",
            "blob:",
            "'unsafe-eval'",
        )
        for source in bad_sources:
            with self.subTest(source=source):
                with self.assertRaises(AssertionError):
                    self.check(
                        f"/\n  Content-Security-Policy: default-src 'self'; "
                        f"script-src {source}; frame-ancestors 'none'\n",
                        ["index.html"],
                    )

    def test_frame_ancestors_must_be_a_real_directive(self) -> None:
        bad = (
            "default-src 'self'; report-uri /frame-ancestors",
            "default-src 'self'; frame-ancestors *",
            "default-src 'self'; frame-ancestors https://evil.example",
            "default-src 'self'",
            "default-src 'self'; frame-ancestors 'none'; frame-ancestors 'self'",
        )
        for csp in bad:
            with self.subTest(csp=csp):
                with self.assertRaises(AssertionError):
                    self.check(f"/\n  Content-Security-Policy: {csp}\n", ["index.html"])

    def test_widget_prefix_does_not_exempt_other_pages(self) -> None:
        with self.assertRaises(AssertionError):
            self.check(
                "/widgets/0evil\n"
                "  Content-Security-Policy: default-src https://evil.example; "
                "frame-ancestors 'none'\n",
                ["widgets/0evil.html"],
            )

    def test_uppercase_html_page_is_checked(self) -> None:
        with self.assertRaises(AssertionError):
            self.check(f"/\n  Content-Security-Policy: {FIRST_PARTY}\n", ["index.html", "PAGE.HTML"])

    def test_duplicate_csp_lines_are_counted(self) -> None:
        with self.assertRaises(AssertionError):
            self.check(
                "/\n"
                "  Content-Security-Policy: default-src https://evil.example; "
                "frame-ancestors 'none'\n"
                f"  Content-Security-Policy: {FIRST_PARTY}\n",
                ["index.html"],
            )

    def test_header_name_case_does_not_hide_the_policy(self) -> None:
        result = self.check(f"/\n  content-security-policy: {FIRST_PARTY}\n", ["index.html"])
        self.assertEqual(result, {"pages_checked": 1})


class TestVendoredWidgets(SiteTreeCase):
    def setUp(self) -> None:
        super().setUp()
        vendor = types.ModuleType("scripts.vendor")
        vendor.check = lambda: []
        scripts = types.ModuleType("scripts")
        scripts.vendor = vendor
        self._old_modules = {name: sys.modules.get(name) for name in ("scripts", "scripts.vendor")}
        sys.modules["scripts"] = scripts
        sys.modules["scripts.vendor"] = vendor
        os.makedirs(site_selftest.WIDGETS_DOC)
        with open(os.path.join(self.site, "VENDORED.json"), "w", encoding="utf-8") as f:
            json.dump({"sources": {"eido": {"commit": "abc123"}}}, f)

    def tearDown(self) -> None:
        for name, module in self._old_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        super().tearDown()

    def write_widgets(self, names: list[str]) -> None:
        for name in names:
            with open(os.path.join(site_selftest.WIDGETS_DOC, name), "w", encoding="utf-8") as f:
                f.write("<html></html>")

    def test_seed_widget_names_pass(self) -> None:
        self.write_widgets([f"{seed}.html" for seed in site_selftest.WIDGET_SEEDS] + ["index.html"])
        self.assertEqual(site_selftest.assert_vendored_files_intact(), {"eido": "abc123"})

    def test_wrong_widget_names_fail(self) -> None:
        self.write_widgets(["a.html", "b.html", "c.html", "d.html", "e.html", "index.html"])
        with self.assertRaises(AssertionError):
            site_selftest.assert_vendored_files_intact()

    def test_uppercase_widget_copy_fails(self) -> None:
        self.write_widgets(
            [f"{seed}.html" for seed in site_selftest.WIDGET_SEEDS]
            + ["index.html", "EXTRA.HTML"]
        )
        with self.assertRaises(AssertionError):
            site_selftest.assert_vendored_files_intact()


class TestHeadersParsing(SiteTreeCase):
    def check(self, headers: str, pages: list[str] | None = None) -> dict:
        self.write_site(headers, ["index.html"] if pages is None else pages)
        return site_selftest.assert_security_headers()

    def test_unicode_indent_is_not_a_header_line(self) -> None:
        for indent in ("\u00a0", "\u2003"):
            with self.subTest(indent=repr(indent)):
                with self.assertRaises(AssertionError):
                    self.check(f"/\n{indent}Content-Security-Policy: {FIRST_PARTY}\n")

    def test_unicode_line_join_is_not_a_line_break(self) -> None:
        for joiner in ("\u2028", "\u0085", "\x0b"):
            with self.subTest(joiner=repr(joiner)):
                with self.assertRaises(AssertionError):
                    self.check(f"/{joiner}  Content-Security-Policy: {FIRST_PARTY}\n")

    def test_non_breaking_space_before_colon_hides_the_header_name(self) -> None:
        with self.assertRaises(AssertionError):
            self.check(f"/\n  Content-Security-Policy\u00a0: {FIRST_PARTY}\n")

    def test_non_breaking_space_inside_csp_hides_frame_ancestors(self) -> None:
        with self.assertRaises(AssertionError):
            self.check(
                "/\n  Content-Security-Policy: default-src 'self'; "
                "frame-ancestors\u00a0'none'\n"
            )

    def test_tab_indent_and_crlf_lines_still_pass(self) -> None:
        result = self.check(f"/\r\n\tContent-Security-Policy: {FIRST_PARTY}\r\n")
        self.assertEqual(result, {"pages_checked": 1})

    def test_no_html_pages_fails(self) -> None:
        with self.assertRaises(AssertionError):
            self.check(f"/\n  Content-Security-Policy: {FIRST_PARTY}\n", pages=[])

    def test_missing_headers_file_fails_by_name(self) -> None:
        with open(os.path.join(self.site, "index.html"), "w", encoding="utf-8") as f:
            f.write("<html></html>")
        with self.assertRaises(AssertionError):
            site_selftest.assert_security_headers()

    def test_parse_headers_file_rejects_non_strings(self) -> None:
        for bad in (None, 123, b"/\n"):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(ValueError):
                    site_selftest.parse_headers_file(bad)


class TestVendoredManifest(SiteTreeCase):
    def setUp(self) -> None:
        super().setUp()
        vendor = types.ModuleType("scripts.vendor")
        vendor.check = lambda: []
        scripts = types.ModuleType("scripts")
        scripts.vendor = vendor
        self._old_modules = {name: sys.modules.get(name) for name in ("scripts", "scripts.vendor")}
        sys.modules["scripts"] = scripts
        sys.modules["scripts.vendor"] = vendor
        os.makedirs(site_selftest.WIDGETS_DOC)
        for seed in site_selftest.WIDGET_SEEDS:
            with open(
                os.path.join(site_selftest.WIDGETS_DOC, f"{seed}.html"), "w", encoding="utf-8"
            ) as f:
                f.write("<html></html>")

    def tearDown(self) -> None:
        for name, module in self._old_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        super().tearDown()

    def check(self, manifest_text: str) -> dict:
        with open(os.path.join(self.site, "VENDORED.json"), "w", encoding="utf-8") as f:
            f.write(manifest_text)
        return site_selftest.assert_vendored_files_intact()

    def test_directory_named_like_a_widget_fails(self) -> None:
        seed = site_selftest.WIDGET_SEEDS[0]
        os.remove(os.path.join(site_selftest.WIDGETS_DOC, f"{seed}.html"))
        os.makedirs(os.path.join(site_selftest.WIDGETS_DOC, f"{seed}.html"))
        with self.assertRaises(AssertionError):
            self.check('{"sources": {"eido": {"commit": "abc123"}}}')

    def test_manifest_shape_problems_fail_by_name(self) -> None:
        bad = (
            "{}",
            '{"sources": []}',
            '{"sources": {}}',
            '{"sources": {"eido": {}}}',
            '{"sources": {"eido": {"commit": 123}}}',
            '{"sources": {"eido": {"commit": ""}}}',
            "[]",
            "{",
            '{"sources": {"eido": {"commit": "first"}},'
            ' "sources": {"eido": {"commit": "second"}}}',
        )
        for manifest_text in bad:
            with self.subTest(manifest=manifest_text):
                with self.assertRaises(AssertionError):
                    self.check(manifest_text)


if __name__ == "__main__":
    unittest.main()
