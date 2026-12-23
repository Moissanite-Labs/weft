#!/usr/bin/env python3
"""Check repo-relative links in README.md and site/ files.

Reads every link in README.md and in site/**/*.html, site/**/*.md and
site/**/*.css, keeps the ones that point at a path inside this repo, and
fails when a target file or directory is missing. A target with a scheme
(http:, mailto:, blob:, and the rest), a protocol-relative target, and a
page anchor are skipped: this check covers repo paths only, so it needs
no network and no login.

A path that starts with / is read from the site root (site/) when the
source file is under site/, and from the repo root otherwise. A relative
path is read from the source file's own directory. A link that resolves
outside the repo, or a site-root link that resolves outside site/, counts
as missing.

Usage: python3 scripts/check_links.py [--root DIR]
Exit 0 when every checked link resolves, 1 otherwise.
"""

import argparse
import html.parser
import os
import re
import sys
import urllib.parse

# Inline link: [text](target), [text](<target>), either with an optional
# title in double quotes, single quotes, or parentheses. A bare target may
# carry one level of balanced parentheses, as in docs/a(1).md.
_TARGET = r"<[^>\s]+>|[^\s()]+(?:\([^\s()]*\)[^\s()]*)*"
_TITLE = r"""(?:"[^"]*"|'[^']*'|\([^)]*\))"""
# Link text may hold one level of nested brackets and may wrap over a
# line, and the title may sit on the line after the target. A blank line
# ends the text, so two paragraphs cannot join into one link.
_TEXT = r"(?:[^\[\]\\]|\\.|\[[^\]]*\]|\n(?![ \t]*\n))*"
MARKDOWN_LINK = re.compile(
    r"\[" + _TEXT + r"\]\(\s*(" + _TARGET + r")(?:\s+" + _TITLE + r")?\s*\)"
)
# Reference definition: [label]: target, with an optional title.
MARKDOWN_REFERENCE = re.compile(
    r"^[ ]{0,3}\[(?!\^)[^\]]+\]:\s*(" + _TARGET + r")(?:\s+" + _TITLE + r")?\s*$"
)
# Any scheme (http:, mailto:, blob:, sms:, file:, ...) is not a repo
# path. A colon after a slash, as in docs/a:b.md, is not a scheme.
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
# url(...) and @import "..." in CSS, a <style> element, or a style
# attribute. The @import url(...) form is caught by the url rule.
CSS_URL = re.compile(
    r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)]*?))\s*\)""", re.IGNORECASE
)
CSS_IMPORT = re.compile(
    r"""@import\s+(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE
)


def is_checked_target(target):
    """True when the target is a path inside this repo."""
    target = target.strip()
    if not target:
        return False
    if target.startswith(("#", "?")):
        # An anchor or a query alone points at the current page.
        return False
    if target.startswith("//") or SCHEME.match(target):
        return False
    return True


def srcset_urls(value):
    """The candidate URLs in a srcset value.

    A URL runs to the next space, so a comma inside it (a data URI, a
    file name with a comma) stays part of the URL. Descriptors after
    the URL run to the next comma, which starts the next candidate.
    """
    urls = []
    i, n = 0, len(value)
    while i < n:
        while i < n and value[i] in " \t\n\r\f,":
            i += 1
        if i >= n:
            break
        start = i
        while i < n and value[i] not in " \t\n\r\f":
            i += 1
        url = value[start:i]
        if url.endswith(","):
            url = url.rstrip(",")
            if url:
                urls.append(url)
            continue
        urls.append(url)
        while i < n and value[i] != ",":
            i += 1
    return urls


def blank_markdown_code(text):
    """Blank out fenced blocks and inline code spans, keeping line numbers.

    Link-shaped text in code is not a link a reader can click. Every
    non-newline character of code becomes a space, so the lines that
    remain keep their numbers.
    """
    lines = text.split("\n")
    fence = None  # (marker character, run length) of the open fence
    for i, line in enumerate(lines):
        # A fence is indented at most three spaces. It closes only on a
        # run of the same character at least as long as the opening run,
        # so a ``` line inside a ```` block is content, not the close.
        match = re.match(r" {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                fence = (match.group(1)[0], len(match.group(1)))
                lines[i] = " " * len(line)
        else:
            lines[i] = " " * len(line)
            if (
                match
                and match.group(1)[0] == fence[0]
                and len(match.group(1)) >= fence[1]
                and not match.group(2).strip()
            ):
                fence = None
    text = "\n".join(lines)
    return re.sub(
        r"(`+)(.+?)\1",
        lambda m: "".join("\n" if c == "\n" else " " for c in m.group(0)),
        text,
        flags=re.DOTALL,
    )


def _bare_target(target):
    """Drop the angle brackets from an angle-bracket link target."""
    if target.startswith("<") and target.endswith(">"):
        return target[1:-1]
    return target


def strip_suffix(target):
    """Drop a #fragment or ?query from a link target."""
    return target.split("#", 1)[0].split("?", 1)[0]


def css_links(text, first_line=1):
    """Return (line, target) pairs for url(...) and @import in CSS text.

    Comments are blanked first, keeping line numbers, so a url(...) in a
    comment is not read as a reference the browser loads.
    """
    text = re.sub(
        r"/\*.*?\*/",
        lambda m: "".join("\n" if c == "\n" else " " for c in m.group(0)),
        text,
        flags=re.DOTALL,
    )
    found = []
    for pattern in (CSS_URL, CSS_IMPORT):
        for match in pattern.finditer(text):
            target = next(g for g in match.groups() if g is not None).strip()
            if target:
                line = first_line + text.count("\n", 0, match.start())
                found.append((line, target))
    return found


class LinkFinder(html.parser.HTMLParser):
    """Collects link-bearing attribute values from an HTML file."""

    # href, src and poster, plus the other attributes a browser follows
    # or loads: a form action, an object data, and a cite on a quote.
    ATTRS = ("href", "src", "poster", "action", "data", "cite")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        if tag == "style":
            self.in_style = True
        for name, value in attrs:
            if name in self.ATTRS and value and value.strip():
                self.links.append((self.getpos()[0], value.strip()))
            elif name == "srcset" and value:
                for url in srcset_urls(value):
                    self.links.append((self.getpos()[0], url))
            elif name == "style" and value:
                self.links.extend(css_links(value, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False

    def handle_data(self, data):
        if self.in_style:
            self.links.extend(css_links(data, self.getpos()[0]))


def links_in_file(path, relpath):
    """Return (line, target) pairs found in one Markdown, HTML or CSS file."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    found = []
    if relpath.lower().endswith(".css"):
        return css_links(text)
    if relpath.lower().endswith(".md"):
        text = blank_markdown_code(text)
        for match in MARKDOWN_LINK.finditer(text):
            # An escaped opening bracket is text, not a link. An even
            # run of backslashes escapes itself and leaves the link.
            backslashes = len(text[: match.start()]) - len(
                text[: match.start()].rstrip("\\")
            )
            if backslashes % 2:
                continue
            lineno = text.count("\n", 0, match.start()) + 1
            found.append((lineno, _bare_target(match.group(1))))
        for lineno, line in enumerate(text.splitlines(), 1):
            reference = MARKDOWN_REFERENCE.match(line)
            if reference:
                found.append((lineno, _bare_target(reference.group(1))))
    parser = LinkFinder()
    parser.feed(text)
    found.extend(parser.links)
    return found


def resolve(root, source_relpath, target):
    """Resolve a checked target to a path inside the repo, or None.

    None also covers a target that resolves outside its allowed tree:
    the repo for a relative or repo-root link, site/ for a site-root link.
    """
    target = urllib.parse.unquote(strip_suffix(target))
    if not target:
        return None
    root = os.path.abspath(root)
    if target.startswith("/"):
        base = os.path.join(root, "site") if source_relpath.startswith("site/") else root
        resolved = os.path.normpath(os.path.join(base, target.lstrip("/")))
        allowed = base
    else:
        source_dir = os.path.dirname(os.path.join(root, source_relpath))
        resolved = os.path.normpath(os.path.join(source_dir, target))
        allowed = root
    if os.path.commonpath([resolved, allowed]) != allowed:
        return None
    # A symlink inside the tree can still point out of it. The real
    # path has to stay inside the allowed tree too.
    real_allowed = os.path.realpath(allowed)
    real_resolved = os.path.realpath(resolved)
    if os.path.commonpath([real_resolved, real_allowed]) != real_allowed:
        return None
    return resolved


def scan(root):
    """Return (checked, missing) for the links in README and site files."""
    checked = 0
    missing = []
    sources = []
    readme = os.path.join(root, "README.md")
    if os.path.isfile(readme):
        sources.append(readme)
    else:
        checked += 1
        missing.append(("README.md", 0, "README.md (missing)"))
    site_dir = os.path.join(root, "site")
    if os.path.isdir(site_dir):
        for dirpath, _dirnames, filenames in os.walk(site_dir):
            for name in sorted(filenames):
                if name.lower().endswith((".html", ".htm", ".md", ".css")):
                    sources.append(os.path.join(dirpath, name))
    else:
        checked += 1
        missing.append(("site", 0, "site/ (missing)"))
    for source in sorted(sources):
        relpath = os.path.relpath(source, root)
        try:
            links = links_in_file(source, relpath)
        except (OSError, UnicodeDecodeError):
            checked += 1
            missing.append((relpath, 0, "file cannot be read as UTF-8"))
            continue
        for lineno, target in links:
            target = target.strip()
            if not is_checked_target(target):
                continue
            checked += 1
            resolved = resolve(root, relpath, target)
            if resolved is None or not os.path.exists(resolved):
                missing.append((relpath, lineno, target))
    return checked, missing


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None,
                        help="repo root (default: parent of scripts/)")
    args = parser.parse_args(argv)
    root = args.root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    checked, missing = scan(root)
    if missing:
        for relpath, lineno, target in missing:
            print(f"{relpath}:{lineno}: missing target: {target}")
        print(f"Link check failed: {len(missing)} of {checked} links "
              "point at missing targets.")
        return 1
    print(f"Link check passed: {checked} repo links resolve.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
