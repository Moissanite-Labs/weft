#!/usr/bin/env python3
"""Check each paper's condensed.json still matches its page.

Recomputes the passage keys the browser computes at runtime and fails
when a condensed.json entry matches no passage on the page.

The browser rules, from site/assets/js/attention.js and condense.js:
- passages are `main p` and `main li` elements, except ones inside
  .hero, .paper-hero, pre, code, button, label, form, .demo, figure,
  table, nav, aside or .crumbs, except ones that contain a nested p
  or li, and except ones with fewer than 4 words;
- a passage key is FNV-1a of its text with runs of whitespace collapsed
  to one space and the ends trimmed;
- sections are `article.paper section` elements, keyed by id (or
  "abstract" for the section with that class), each needing 5 headings,
  one TL;DR line and one ELI5 line. condense.js folds only sections with
  a direct <h2> (`:scope > h2`), so entries for <h3> subsections would
  never be shown; they are an error here, and their results belong in
  the parent section's lines.

Passages with no condensed.json entry are allowed: back matter is not
condensed by design. The other direction is the failure: a JSON entry
with no passage means the paper changed and the file did not, so that
passage silently stops condensing. Two sections with one id fail too:
condense.js looks each section up by id, so both would fold from the
one entry. A missing blocks group fails: loadCondensed returns null
without it, so nothing condenses at all.

Usage: python3 scripts/check_condensed.py              # every site/papers/*/condensed.json
       python3 scripts/check_condensed.py --page PATH --data PATH
"""

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

NOT_TEXT_TAGS = {"pre", "code", "button", "label", "form", "figure",
                 "table", "nav", "aside"}
NOT_TEXT_CLASSES = {"hero", "paper-hero", "demo", "crumbs"}

# The whitespace JavaScript \s matches, which is what condense.js
# collapses with. Python \s differs both ways: it splits on \x1c-\x1f
# and \x85, and it does not split on \ufeff.
JS_WHITESPACE = re.compile(
    "[\\t\\n\\v\\f\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029"
    "\\u202f\\u205f\\u3000\\ufeff]+"
)

# Top-level keys a condensed.json may carry. Anything else is a typo
# for one of these, and the browser would ignore the group it meant.
KNOWN_KEYS = {"version", "levels", "blocks", "headings", "tldr", "eli5"}


def fnv(text):
    """FNV-1a 32-bit, over UTF-16 code units like JS charCodeAt."""
    h = 0x811C9DC5
    raw = text.encode("utf-16-be")
    for i in range(0, len(raw), 2):
        h ^= (raw[i] << 8) | raw[i + 1]
        h = ((h * 0x01000193) & 0xFFFFFFFF)
    return f"{h:08x}"


class Node:
    __slots__ = ("tag", "attrs", "parent", "children", "content")

    def __init__(self, tag, attrs, parent):
        self.tag = tag
        # The browser keeps the first of a duplicated attribute and
        # reads a bare attribute (class with no value) as empty.
        self.attrs = {}
        for name, value in attrs:
            self.attrs.setdefault(name, value or "")
        self.parent = parent
        self.children = []
        # Ordered mix of raw text strings and child Nodes, in document
        # order. textContent concatenates them in this order; keeping
        # direct text separate would move it before every child.
        self.content = []

    @property
    def classes(self):
        return set(self.attrs.get("class", "").split())

    def text_content(self):
        out = []
        for part in self.content:
            if isinstance(part, str):
                out.append(part)
            elif part.tag != "template":
                # Template content lives in a separate fragment in the
                # browser; textContent does not reach it.
                out.append(part.text_content())
        return "".join(out)


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"}


# Start tags that close an open <p> in the browser, so the paragraph
# and the block after it are siblings, not nested.
P_CLOSERS = {"address", "article", "aside", "blockquote", "details",
             "div", "dl", "fieldset", "figcaption", "figure", "footer",
             "form", "h1", "h2", "h3", "h4", "h5", "h6", "header",
             "hgroup", "hr", "main", "menu", "nav", "ol", "p", "pre",
             "search", "section", "table", "ul"}
# Elements that bound the search for an open <p> or <li> to close.
P_SCOPE_STOPS = {"button", "caption", "object", "td", "th"}
LI_SCOPE_STOPS = {"menu", "ol", "ul"}


class TreeParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("root", [], None)
        self.current = self.root

    def _close_implied(self, tag):
        """Pop an open element this start tag closes in the browser."""
        if tag in P_CLOSERS:
            targets, stops = {"p"}, P_SCOPE_STOPS
        elif tag == "li":
            targets, stops = {"li"}, LI_SCOPE_STOPS
        elif tag in ("dt", "dd"):
            targets, stops = {"dt", "dd"}, {"dl"}
        else:
            return
        node = self.current
        while node is not None and node.tag not in stops:
            if node.tag in targets:
                self.current = node.parent
                return
            node = node.parent

    def handle_starttag(self, tag, attrs):
        self._close_implied(tag)
        node = Node(tag, attrs, self.current)
        self.current.children.append(node)
        self.current.content.append(node)
        if tag not in VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        # The browser ignores the slash on a non-void element, so
        # <p/> opens a paragraph. Void elements stay leaves.
        if tag in VOID:
            self._close_implied(tag)
            node = Node(tag, attrs, self.current)
            self.current.children.append(node)
            self.current.content.append(node)
        else:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        node = self.current
        while node is not None and node.tag != tag:
            node = node.parent
        if node is not None and node.parent is not None:
            self.current = node.parent

    def handle_data(self, data):
        self.current.content.append(data)


def walk(node):
    yield node
    if node.tag == "template":
        # querySelectorAll does not reach template content.
        return
    for child in node.children:
        yield from walk(child)


def inside_not_text(node):
    n = node
    while n is not None:
        if n.tag in NOT_TEXT_TAGS or n.classes & NOT_TEXT_CLASSES:
            return True
        n = n.parent
    return False


def has_nested_block(node):
    return any(c.tag in ("p", "li") for c in walk(node) if c is not node)


def parse_page(page_path):
    tree = TreeParser()
    tree.feed(Path(page_path).read_text(encoding="utf-8"))
    tree.close()
    return tree.root


def passage_keys(root):
    """Return (keys, block count) computed from the parsed page."""
    mains = [n for n in walk(root) if n.tag == "main"]
    if not mains:
        raise ValueError("no <main> in the page")
    keys = {}
    blocks = 0
    seen = set()
    for main in mains:
        # `main :is(p, li)` matches under every main, once each even
        # when one main nests inside another.
        for el in walk(main):
            if el.tag not in ("p", "li") or id(el) in seen:
                continue
            seen.add(id(el))
            if inside_not_text(el) or has_nested_block(el):
                continue
            text = JS_WHITESPACE.sub(" ", el.text_content()).strip(" ")
            words = text.split(" ") if text else []
            if len(words) < 4:
                continue
            blocks += 1
            keys[fnv(text)] = text[:60]
    return keys, blocks


def _sections(root):
    """(id, element) for each `article.paper section`, once per element.

    Walking article by article counts a section inside nested
    article.paper elements once per article. querySelectorAll returns
    it once, so walk the page once and test the ancestors instead.
    """
    found = []
    for section in walk(root):
        if section.tag != "section":
            continue
        node = section.parent
        while node is not None and not (
                node.tag == "article" and "paper" in node.classes):
            node = node.parent
        if node is None:
            continue
        sid = section.attrs.get("id") or (
            "abstract" if "abstract" in section.classes else "")
        if sid:
            found.append((sid, section))
    return found


def foldable_section_ids(root):
    """Section ids condense.js can fold: those with a direct <h2> child."""
    return [sid for sid, section in _sections(root)
            if any(c.tag == "h2" for c in section.children)]


def section_ids(root):
    return [sid for sid, _ in _sections(root)]


def _group(data, name, errors):
    value = data.get(name, {})
    if not isinstance(value, dict):
        errors.append(f"{name} is not an object")
        return {}
    return value


class _TextOnly(HTMLParser):
    """The text a condensed entry shows when set as innerHTML.

    Markup around text is normal in these files (em, strong, code, a).
    Markup with no text under it folds a passage to nothing visible,
    which a plain strip() blank check cannot see. Script, style, and
    template content does not show either.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _visible_text(value):
    parser = _TextOnly()
    parser.feed(value)
    parser.close()
    return JS_WHITESPACE.sub(" ", "".join(parser.parts)).strip(" ")


def _blank_or_non_text(values):
    return any(not isinstance(v, str) or not _visible_text(v)
               for v in values)


def _load_data(data_path, errors):
    """Read condensed.json, recording duplicate keys as errors.

    json.loads keeps the last of a duplicated key and drops the rest
    without a word, so an entry can vanish from the check while it
    stays in the file a reader edits.
    """
    duplicates = []

    def pairs_hook(pairs):
        seen = set()
        for key, _ in pairs:
            if key in seen and key not in duplicates:
                duplicates.append(key)
            seen.add(key)
        return dict(pairs)

    data = json.loads(Path(data_path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=pairs_hook)
    for key in duplicates:
        errors.append(f"duplicate key {key!r} in condensed data")
    return data


def check_one(page, data_path):
    errors = []
    try:
        data = _load_data(data_path, errors)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError,
            RecursionError) as exc:
        print(f"FAIL: {data_path}: cannot read condensed data ({exc})")
        return False
    try:
        root = parse_page(page)
        page_keys, n_blocks = passage_keys(root)
        page_sections = section_ids(root)
        foldable = set(foldable_section_ids(root))
    except (OSError, UnicodeDecodeError, ValueError,
            RecursionError) as exc:
        print(f"FAIL: {page}: cannot read page ({exc})")
        return False
    for sid in sorted(set(page_sections)):
        count = page_sections.count(sid)
        if count > 1:
            errors.append(
                f"section id {sid} appears {count} times on the page: "
                "condense.js folds every one from the one entry"
            )

    if not isinstance(data, dict):
        errors.append("condensed data is not an object")
        data = {}
    for key in sorted(set(data) - KNOWN_KEYS):
        errors.append(
            f"unknown top-level key {key!r}: the browser ignores it, "
            "so a group under that name never shows"
        )
    # The shape checks below are the version 1, four-level format:
    # three condensed versions beside the full text, named in levels.
    if "version" in data and (
        not isinstance(data["version"], int)
        or isinstance(data["version"], bool)
        or data["version"] != 1
    ):
        errors.append(f"version is {data['version']!r}, want 1")
    if "levels" in data and (
        not isinstance(data["levels"], list)
        or len(data["levels"]) != 4
        or _blank_or_non_text(data["levels"])
    ):
        errors.append(
            f"levels is {data['levels']!r}, want 4 level names"
        )
    if "blocks" not in data:
        errors.append(
            "no blocks group: loadCondensed returns null without it, "
            "so nothing condenses"
        )
    blocks = _group(data, "blocks", errors)
    groups = {group: _group(data, group, errors)
              for group in ("headings", "tldr", "eli5")}
    for key, versions in blocks.items():
        if key not in page_keys:
            errors.append(f"block {key} matches no passage on the page")
        elif not isinstance(versions, list) or len(versions) != 3:
            errors.append(f"block {key} has {len(versions) if isinstance(versions, list) else 'non-list'} versions, want 3")
        elif _blank_or_non_text(versions):
            errors.append(f"block {key} has a blank or non-text version")
    for group in ("headings", "tldr", "eli5"):
        want = set(page_sections)
        got = set(groups[group])
        for sid in sorted(got - want):
            errors.append(f"{group} has {sid}, no such section on the page")
        for sid in sorted((got & want) - foldable):
            errors.append(f"{group} has {sid}, a section with no direct <h2>: condense.js never shows it")
        # A page section with no entry is allowed: back matter sections
        # such as cite and references have no condensed form by design.
    # A section entry in only some groups is never shown either:
    # condense.js needs headings, tldr and eli5 together.
    entered = set().union(*(set(groups[g]) for g in groups))
    for sid in sorted(entered & foldable):
        missing = [g for g in ("headings", "tldr", "eli5") if sid not in groups[g]]
        if missing:
            errors.append(f"section {sid} has no {' or '.join(missing)} entry: condense.js never shows it")
    for sid, heads in groups["headings"].items():
        if not isinstance(heads, list) or len(heads) != 5:
            errors.append(f"headings for {sid} has {len(heads) if isinstance(heads, list) else 'non-list'} entries, want 5")
        elif _blank_or_non_text(heads):
            errors.append(f"headings for {sid} has a blank or non-text entry")
    for group in ("tldr", "eli5"):
        for sid, line in groups[group].items():
            if not isinstance(line, str) or not _visible_text(line):
                errors.append(f"{group} for {sid} is not a line of text")

    try:
        shown = Path(data_path).resolve().relative_to(Path.cwd())
    except ValueError:
        shown = data_path
    print(f"{shown}: {len(blocks)} blocks, {len(page_keys)} passage keys "
          f"from {n_blocks} page blocks, {len(page_sections)} sections")
    for e in errors:
        print(f"FAIL: {e}")
    return not errors


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--page", help="one paper page (with --data)")
    ap.add_argument("--data", help="its condensed.json (with --page)")
    args = ap.parse_args()
    if bool(args.page) != bool(args.data):
        ap.error("--page and --data go together")
    if args.page:
        pairs = [(args.page, args.data)]
    else:
        root = Path(__file__).resolve().parent.parent / "site" / "papers"
        pairs = [(d / "index.html", d / "condensed.json")
                 for d in sorted(root.iterdir())
                 if (d / "condensed.json").is_file() and (d / "index.html").is_file()]
        if not pairs:
            print("FAIL: no site/papers/*/condensed.json found")
            return 1
    ok = all([check_one(page, data) for page, data in pairs])
    if not ok:
        return 1
    print(f"OK: every condensed.json entry matches its page ({len(pairs)} paper{'s' if len(pairs) != 1 else ''})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
