#!/usr/bin/env python3
"""Check repo-relative links in README.md and site/ files.

Reads every link in README.md and in site/**/*.html and site/**/*.md,
keeps the ones that point at a path inside this repo, and fails when a
target file or directory is missing. External links (http, GitHub, w3ft.org),
page anchors, mailto links, and localhost links are skipped: this check
covers repo paths only, so it needs no network and no login.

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
MARKDOWN_LINK = re.compile(
    r"\[[^\]]*\]\(\s*(" + _TARGET + r")(?:\s+" + _TITLE + r")?\s*\)"
)
# Reference definition: [label]: target, with an optional title.
MARKDOWN_REFERENCE = re.compile(
    r"^[ ]{0,3}\[(?!\^)[^\]]+\]:\s*(" + _TARGET + r")(?:\s+" + _TITLE + r")?\s*$"
)
# Schemes and hosts this check does not follow.
SKIP_PREFIXES = (
    "http://",
    "https://",
    "//",
    "mailto:",
    "tel:",
    "data:",
    "javascript:",
    "ftp://",
)


def is_checked_target(target):
    """True when the target is a path inside this repo."""
    target = target.strip()
    if not target:
        return False
    if target.startswith(("#", "?")):
        # An anchor or a query alone points at the current page.
        return False
    if target.lower().startswith(SKIP_PREFIXES):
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
    fence = None
    for i, line in enumerate(lines):
        stripped = line.lstrip()
        marker = None
        for ch in ("`", "~"):
            if stripped.startswith(ch * 3):
                marker = ch
                break
        if fence is None and marker:
            fence = marker
            lines[i] = " " * len(line)
        elif fence is not None:
            lines[i] = " " * len(line)
            if marker == fence:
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


class LinkFinder(html.parser.HTMLParser):
    """Collects href/src/srcset values from an HTML file."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if name in ("href", "src", "poster") and value and value.strip():
                self.links.append((self.getpos()[0], value.strip()))
            elif name == "srcset" and value:
                for url in srcset_urls(value):
                    self.links.append((self.getpos()[0], url))


def links_in_file(path, relpath):
    """Return (line, target) pairs found in one Markdown or HTML file."""
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    found = []
    if relpath.lower().endswith(".md"):
        text = blank_markdown_code(text)
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in MARKDOWN_LINK.finditer(line):
                found.append((lineno, _bare_target(match.group(1))))
            reference = MARKDOWN_REFERENCE.match(line)
            if reference:
                found.append((lineno, _bare_target(reference.group(1))))
        parser = LinkFinder()
        parser.feed(text)
        found.extend(parser.links)
    else:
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
                if name.lower().endswith((".html", ".htm", ".md")):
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
