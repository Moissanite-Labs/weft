#!/usr/bin/env python3
"""Tests for scripts/check_links.py."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import check_links


def make_tree(files, site=True):
    """Create a temp repo root holding {relpath: content}.

    A bare site page is added unless the files already hold one, so a
    test about README links is not also a test about a missing site/.
    Pass site=False to leave the site directory out.
    """
    files = dict(files)
    if site and not any(p.startswith("site/") for p in files):
        files["site/index.html"] = "<p>home</p>\n"
    root = tempfile.mkdtemp()
    for relpath, content in files.items():
        path = os.path.join(root, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(content, bytes):
            with open(path, "wb") as handle:
                handle.write(content)
        else:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
    return root


class CheckLinksTest(unittest.TestCase):
    def test_relative_link_resolves(self):
        root = make_tree({
            "README.md": "See [the plan](docs/program/plan.md).\n",
            "docs/program/plan.md": "plan\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])

    def test_missing_target_is_reported_with_location(self):
        root = make_tree({
            "README.md": "See [the plan](docs/program/no-such-page.md).\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [("README.md", 1, "docs/program/no-such-page.md")])

    def test_site_root_relative_link_resolves_under_site(self):
        root = make_tree({
            "README.md": "",
            "site/index.html": '<a href="/assets/css/site.css">x</a>\n',
            "site/assets/css/site.css": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])

    def test_site_root_relative_link_missing_is_reported(self):
        root = make_tree({
            "README.md": "",
            "site/index.html": '<a href="/papers/no-such-paper/">x</a>\n',
            "site/papers/index.html": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(missing, [("site/index.html", 1, "/papers/no-such-paper/")])

    def test_directory_target_counts_as_existing(self):
        root = make_tree({
            "README.md": "Papers live in [papers/](papers/).\n",
            "papers/paper.md": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])

    def test_external_anchor_and_mailto_links_are_skipped(self):
        root = make_tree({
            "README.md": (
                "[site](https://w3ft.org/papers/)\n"
                "[anchor](#try)\n"
                "[mail](mailto:team@example.org)\n"
                "[doc](docs/a.md)\n"
            ),
            "docs/a.md": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])

    def test_fragment_and_query_are_stripped_before_the_check(self):
        root = make_tree({
            "README.md": "[doc](docs/a.md#section?x=1)\n",
            "docs/a.md": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])

    def test_titled_and_reference_links_are_checked(self):
        root = make_tree({
            "README.md": (
                '[titled](docs/missing.md "Title")\n'
                "[ref][r]\n"
                "\n"
                "[r]: docs/also-missing.md\n"
                '[ok](docs/a.md "Title")\n'
                "[ok-ref][s]\n"
                "\n"
                "[s]: <docs/a.md>\n"
            ),
            "docs/a.md": "a\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 4)
        self.assertEqual(missing, [
            ("README.md", 1, "docs/missing.md"),
            ("README.md", 4, "docs/also-missing.md"),
        ])

    def test_link_forms_that_resolve(self):
        root = make_tree({
            "README.md": (
                "[angle](<docs/a.md>)\n"
                "[encoded](docs/my%20file.md)\n"
                "[parens](docs/a(1).md)\n"
                "[external](HTTPS://example.org/a)\n"
            ),
            "docs/a.md": "a\n",
            "docs/my file.md": "a\n",
            "docs/a(1).md": "a\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 3)
        self.assertEqual(missing, [])

    def test_links_escaping_the_tree_count_as_missing(self):
        root = make_tree({
            "README.md": "[x](../outside_probe.txt)\n",
            "site/index.html": '<a href="/../README.md">x</a>\n',
        })
        outside = os.path.join(os.path.dirname(root), "outside_probe.txt")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("x\n")
        try:
            checked, missing = check_links.scan(root)
        finally:
            os.unlink(outside)
        self.assertEqual(checked, 2)
        self.assertEqual(sorted(missing), [
            ("README.md", 1, "../outside_probe.txt"),
            ("site/index.html", 1, "/../README.md"),
        ])

    def test_srcset_urls_keep_their_commas(self):
        root = make_tree({
            "README.md": "",
            "site/index.html": (
                '<img srcset="data:image/png;base64,iVBORw0KGgo= 1x, '
                'img/a,b.png 2x, img/c.png">\n'
            ),
            "site/img/a,b.png": "x\n",
            "site/img/c.png": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 2)
        self.assertEqual(missing, [])

    def test_symlink_out_of_the_tree_counts_as_missing(self):
        root = make_tree({"README.md": "[x](link.txt)\n"})
        outside = os.path.join(os.path.dirname(root), "outside_link_probe.txt")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("x\n")
        try:
            os.symlink(outside, os.path.join(root, "link.txt"))
        except OSError:
            self.skipTest("symlinks unavailable")
        try:
            checked, missing = check_links.scan(root)
        finally:
            os.unlink(outside)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [("README.md", 1, "link.txt")])

    def test_markdown_code_is_not_a_link(self):
        root = make_tree({
            "README.md": (
                "`[x](missing.md)`\n"
                "\n"
                "```\n"
                "[y](also-missing.md)\n"
                "```\n"
                "[real](docs/a.md)\n"
            ),
            "docs/a.md": "a\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])

    def test_missing_readme_and_site_are_reported_not_crashed(self):
        root = make_tree({"docs/a.md": "a\n"}, site=False)
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 2)
        self.assertEqual(sorted(missing), [
            ("README.md", 0, "README.md (missing)"),
            ("site", 0, "site/ (missing)"),
        ])

    def test_unreadable_file_is_reported_not_crashed(self):
        root = make_tree({
            "README.md": b"\xff [a](a.md)\n",
            "a.md": "a\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [("README.md", 0, "file cannot be read as UTF-8")])

    def test_query_only_and_padded_targets(self):
        root = make_tree({
            "README.md": "[a](?page=2)\n[b](docs/a.md)\n",
            "docs/a.md": "a\n",
            "site/index.html": '<a href="  docs/b.html  ">x</a>\n',
            "site/docs/b.html": "x\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 2)
        self.assertEqual(missing, [])

    def test_upper_case_and_htm_site_files_are_scanned(self):
        root = make_tree({
            "README.md": "",
            "site/PAGE.HTML": '<a href="missing.html">x</a>\n',
            "site/page.htm": '<a href="missing2.html">x</a>\n',
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 2)
        self.assertEqual(sorted(missing), [
            ("site/PAGE.HTML", 1, "missing.html"),
            ("site/page.htm", 1, "missing2.html"),
        ])

    def test_poster_is_checked(self):
        root = make_tree({
            "README.md": "",
            "site/index.html": '<video poster="missing.png"></video>\n',
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [("site/index.html", 1, "missing.png")])

    def test_html_action_data_and_cite_are_checked(self):
        root = make_tree({
            "README.md": "",
            "site/index.html": (
                '<form action="missing.html"></form>\n'
                '<object data="missing.pdf"></object>\n'
                '<blockquote cite="missing2.html">x</blockquote>\n'
            ),
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 3)
        self.assertEqual([target for _f, _l, target in missing],
                         ["missing.html", "missing.pdf", "missing2.html"])

    def test_style_element_and_attribute_urls_are_checked(self):
        root = make_tree({
            "README.md": "",
            "site/index.html": (
                "<style>@import \"missing.css\";"
                "a{background:url(missing.png)}</style>\n"
                '<div style="background:url(missing2.png)"></div>\n'
            ),
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 3)
        self.assertEqual(sorted(target for _f, _l, target in missing),
                         ["missing.css", "missing.png", "missing2.png"])

    def test_site_css_files_are_scanned(self):
        root = make_tree({
            "README.md": "",
            "site/assets/css/site.css": (
                "/* url(commented.png) */\n"
                "@font-face{src:url(/assets/fonts/missing.woff2)}\n"
                '@import "also-missing.css";\n'
            ),
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 2)
        self.assertEqual(missing, [
            ("site/assets/css/site.css", 2, "/assets/fonts/missing.woff2"),
            ("site/assets/css/site.css", 3, "also-missing.css"),
        ])

    def test_markdown_nested_and_wrapped_links_are_checked(self):
        root = make_tree({
            "README.md": (
                "[a [b]](docs/missing.md)\n"
                "[wrapped\ntext](docs/also-missing.md)\n"
                '[titled](docs/third.md\n "Title")\n'
            ),
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 3)
        self.assertEqual([target for _f, _l, target in missing],
                         ["docs/missing.md", "docs/also-missing.md",
                          "docs/third.md"])

    def test_any_scheme_is_skipped_but_a_colon_in_a_path_is_not(self):
        root = make_tree({
            "README.md": (
                "[a](blob:https://example.com/123)\n"
                "[b](sms:+123)\n"
                "[c](file:///etc/passwd)\n"
                "[d](docs/a:b.md)\n"
            ),
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [("README.md", 4, "docs/a:b.md")])

    def test_long_fence_and_escaped_bracket_are_not_links(self):
        root = make_tree({
            "README.md": (
                "````\n"
                "```\n"
                "[x](missing.md)\n"
                "````\n"
                "\\[not a link](also-missing.md)\n"
                "[real](docs/a.md)\n"
            ),
            "docs/a.md": "a\n",
        })
        checked, missing = check_links.scan(root)
        self.assertEqual(checked, 1)
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
