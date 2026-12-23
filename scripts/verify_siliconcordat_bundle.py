#!/usr/bin/env python3
"""CI checks for the generated ml-siliconcordat dist/ tree."""

from __future__ import annotations

import html
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
WEFT = DIST / "weft"

RETIRED = (
    "assets/js/weft-loom.js",
    "assets/shaders/dashboard_layout.wgsl",
    "assets/workers/telemetry-worker.js",
    "data/moissanite_telemetry.json",
    "data/moissanite_telemetry.bin",
    "data/telemetry.jsonl",
)
# The exact root paths count too: /assets, /papers?x and /papers#x are
# unprefixed. /assets-foo and /assetsxyz are different paths and pass.
# A browser reads a backslash as a path separator in a URL, so the
# separator before and after the name may be a backslash as well. A
# mixed pair (/\assets) resolves to a host named assets, and so does
# //assets, so both count. A Windows drive path (C:\assets) is not a
# URL path and passes.
# A backslash before a slash is an escaped slash, as in the regex
# /\/papers\/ in condensed-papers.js, which matches the mirror path
# /weft/papers/ as written. That form passes. A backslash that a
# browser reads as a separator is not followed by a slash.
BAD_WEEFT_PATH = re.compile(
    r"(?<![\w-])(?<![A-Za-z]:)[/\\](?:assets|papers)"
    r"(?=$|[/\?#\s\"'`<>\]\)}]|\\(?![/]))"
)
# Presence of a real prefixed path. /weft/assets-foo does not count.
WEFT_ASSETS = re.compile(r"/weft/assets(?=$|[/\\\?#\s\"'`<>\]\)}])")
WEFT_PAPERS = re.compile(r"/weft/papers(?=$|[/\\\?#\s\"'`<>\]\)}])")
# Text kinds the build copies or rewrites into dist/weft. Extensionless
# files are rewritten by the build too, so they are read here as well.
TEXT_SUFFIXES = {
    ".html", ".htm", ".xhtml", ".css", ".js", ".mjs", ".jsx", ".json",
    ".svg", ".txt", ".xml", ".md", ".map", ".webmanifest", ".jsonld",
    ".ts", ".tsx", ".mts", ".cts",
}
# URL attributes in double quotes, single quotes, or unquoted, with
# optional spaces around "=". The lookbehind keeps data-href and similar
# names out. src, action, formaction and poster load or submit to a URL
# the same way href does.
HREF_VALUE = re.compile(
    r"""(?<![-\w])(?:href|src|action|formaction|poster)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
    re.I,
)
SRCSET_VALUE = re.compile(
    r"""(?<![-\w])srcset\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
    re.I,
)
# data is a URL only on object, and ping only on a and area, so those
# two are read on their own tags instead of everywhere.
OBJECT_DATA = re.compile(
    r"""<object\b[^>]*?(?<![-\w])data\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
    re.I,
)
PING_VALUE = re.compile(
    r"""<(?:a|area)\b[^>]*?(?<![-\w])ping\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
    re.I,
)
META_TAG = re.compile(r"<meta\b[^>]*>", re.I)
CONTENT_VALUE = re.compile(
    r"""(?<![-\w])content\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
    re.I,
)
# CSS url() and @import, in a stylesheet, a style element, or a style
# attribute. The @import string form has no url() around it.
CSS_URL = re.compile(
    r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^\s"'()]+))\s*\)"""
    r"""|@import\s+(?:"([^"]*)"|'([^']*)')""",
    re.I,
)


def fail(msg: str) -> None:
    print(f"verify: {msg}", file=sys.stderr)
    sys.exit(1)


def decoded(text: str) -> str:
    """Decode entities and percent escapes that spell path characters.

    A browser decodes &#47; in an attribute before resolving the URL,
    and a static host may decode %61 in a path, so the checks read the
    decoded form as well as the written one. Only letters, digits and
    / . _ - ~ are decoded, so a valid %20 or %5c in a path stays as
    written and does not turn into a space or a backslash here. A
    numeric entity needs no semicolon in a browser (&#47assets reads
    as /assets), and a backslash entity (&#92;) decodes to a path
    separator. Tab, carriage return, and newline are removed at the
    end, because a browser removes them from a URL before resolving
    it, whether they were written directly or as an entity.
    """
    def entity(match: re.Match) -> str:
        value = html.unescape(match.group(0))
        ok = value.isalnum() or value in "/._-~\\\t\r\n"
        return value if len(value) == 1 and ok else match.group(0)

    def percent(match: re.Match) -> str:
        value = unquote(match.group(0))
        ok = value.isalnum() or value in "/._-~\t\r\n"
        return value if ok else match.group(0)

    text = re.sub(
        r"&(?:#[0-9]+;?|#x[0-9a-fA-F]+;?|[A-Za-z][A-Za-z0-9]+;)", entity, text
    )
    text = re.sub(r"%[0-9a-fA-F]{2}", percent, text)
    return text.translate({0x09: None, 0x0A: None, 0x0D: None})


def url_clean(text: str) -> str:
    """Remove tab, carriage return, and newline, as URL parsing does."""
    return text.translate({0x09: None, 0x0A: None, 0x0D: None})


def require_regular_file(path: Path, label: str) -> None:
    if path.is_symlink() or not path.is_file():
        fail(f"{label} missing or not a regular file")


def read_text(path: Path, label: str) -> str:
    require_regular_file(path, label)
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        fail(f"{label} cannot be read: {exc}")


def check_exists() -> None:
    if WEFT.is_symlink() or not WEFT.is_dir():
        fail("dist/weft missing — run scripts/build_siliconcordat_bundle.py")


def check_retired_absent() -> None:
    for rel in RETIRED:
        # A broken symlink still counts as present: exists() follows
        # the link and returns false for a missing target.
        if (WEFT / rel).exists() or (WEFT / rel).is_symlink():
            fail(f"retired path still present: weft/{rel}")
    for bad_dir in ("data", "assets/shaders", "assets/workers"):
        if (WEFT / bad_dir).exists() or (WEFT / bad_dir).is_symlink():
            fail(f"retired directory present: weft/{bad_dir}")


def iter_weft_text_files():
    for path in WEFT.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.suffix == "":
            yield path


def check_weft_rewrites() -> None:
    saw_assets = saw_papers = False
    # The build writes regular files only. A symlink here, to a file or
    # a directory, came from somewhere else, and rglob does not descend
    # into a symlinked directory, so its files would go unscanned.
    for path in WEFT.rglob("*"):
        if path.is_symlink():
            fail(f"symlink in generated weft tree: {path.relative_to(DIST)}")
        if not path.is_dir() and not path.is_file():
            fail(f"non-regular entry in generated weft tree: {path.relative_to(DIST)}")
    for path in iter_weft_text_files():
        # ASCII paths stay readable even when other bytes are not UTF-8.
        text = path.read_bytes().decode("utf-8", errors="replace")
        # The written form, the form with tab and newline removed, and
        # the decoded form. A browser resolves all three the same way.
        forms = (text, url_clean(text), decoded(text))
        if any(BAD_WEEFT_PATH.search(form) for form in forms):
            fail(f"unprefixed /assets or /papers in {path.relative_to(DIST)}")
        if any(WEFT_ASSETS.search(form) for form in forms):
            saw_assets = True
        if any(WEFT_PAPERS.search(form) for form in forms):
            saw_papers = True
    if not saw_assets or not saw_papers:
        fail("expected /weft/assets and /weft/papers in generated weft HTML/CSS")


def check_headers_catchall() -> None:
    headers = read_text(WEFT / "_headers", "dist/weft/_headers")
    # A rule line starts at the first column. Comment lines and indented
    # header lines do not count, so "# /weft/*" is not a catch-all.
    rules = [
        line.rstrip()
        for line in headers.splitlines()
        if line and not line[0].isspace() and not line.startswith("#")
    ]
    # A path rule holds no space. A line such as "/* # all" is not a
    # rule the host reads as written, so it fails by name instead of
    # passing beside a valid /weft/* rule.
    for rule in rules:
        if any(ch.isspace() for ch in rule):
            fail(f"_headers rule line holds a space: {rule!r}")
    if "/*" in rules:
        fail("_headers catch-all still /* instead of /weft/*")
    if "/weft/*" not in rules:
        fail("_headers missing /weft/* catch-all")


def weft_href_ok(href: str) -> bool:
    """True when href points cleanly at w3ft.org over https.

    Rejects backslashes, ASCII control/whitespace characters, userinfo
    (username/password), non-443 or malformed ports, bracketed/IPv6 hosts,
    and look-alike hosts.
    """
    if any(ch == "\\" or ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in href):
        return False
    try:
        parsed = urlparse(href)
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    if parsed.hostname != "w3ft.org":
        return False
    # urlparse sets username ("" if omitted) whenever userinfo (user[:pass]@) is present.
    if parsed.username is not None:
        return False
    if port not in (None, 443):
        return False
    return True


def _first_group(match: re.Match) -> str:
    return next(group for group in match.groups() if group is not None)


def href_values(text: str) -> list[str]:
    """Every URL a lab page loads, submits to, or sends the reader to.

    That is the URL attributes, each srcset candidate, an object data
    URL, a ping URL, a meta refresh URL, and CSS url() and @import
    values in a stylesheet, a style element, or a style attribute.
    """
    values = [_first_group(match) for match in HREF_VALUE.finditer(text)]
    values += [_first_group(match) for match in OBJECT_DATA.finditer(text)]
    for match in PING_VALUE.finditer(text):
        values += _first_group(match).split()
    for match in SRCSET_VALUE.finditer(text):
        # A candidate is a URL and an optional size descriptor. A data
        # URI holds a comma, so its second half is not a candidate.
        in_data = False
        for part in _first_group(match).split(","):
            tokens = part.split()
            if not tokens:
                continue
            if in_data:
                in_data = False
                continue
            in_data = tokens[0].lower().startswith("data:")
            if not in_data:
                values.append(tokens[0])
    for tag in META_TAG.finditer(text):
        if "refresh" not in tag.group(0).lower():
            continue
        content = CONTENT_VALUE.search(tag.group(0))
        if content is None:
            continue
        value = _first_group(content)
        # The form is "5; url=https://example.com/". The delay alone
        # reloads the same page and holds no URL.
        if ";" in value:
            _, _, rest = value.partition(";")
            rest = rest.strip()
            if rest.lower().startswith("url="):
                rest = rest[4:].strip().strip("\"'")
            if rest:
                values.append(rest)
    values += [_first_group(match) for match in CSS_URL.finditer(text)]
    return values


def mirror_link(value: str, page_dir: str) -> bool:
    """True when a lab link resolves to the /weft mirror.

    page_dir is the page path inside dist: "" for dist/index.html and
    "ml" for dist/ml/index.html. A relative link, a dot segment, a
    backslash, and a tab inside the name all resolve the way a
    browser resolves them. A link to another host is not a mirror
    link, and https://w3ft.org/weft is the w3ft site, not the mirror.
    """
    cleaned = url_clean(value).replace("\\", "/")
    if "siliconcordat.com/weft" in cleaned.lower():
        return True
    parsed = urlparse(cleaned)
    if parsed.netloc:
        if (parsed.hostname or "") != "siliconcordat.com":
            return False
        path = parsed.path
    else:
        path = parsed.path
        if not path:
            return False
        if not path.startswith("/"):
            path = posixpath.join(page_dir, path)
    normalized = posixpath.normpath(path.lstrip("/"))
    while normalized.startswith("../"):
        normalized = normalized[3:]
    if normalized == "..":
        normalized = ""
    return normalized == "weft" or normalized.startswith("weft/")


def lab_files() -> list[Path]:
    # The build copies all three lab files unconditionally, so each one
    # must be present as a regular file.
    paths = [DIST / "index.html", DIST / "styles.css", DIST / "ml" / "index.html"]
    for path in paths:
        require_regular_file(path, f"dist/{path.relative_to(DIST)}")
    return paths


def check_lab_pages() -> None:
    # The build copies the lab assets tree unconditionally, so a
    # missing dist/assets means the bundle is not the build output.
    assets = DIST / "assets"
    if assets.is_symlink() or not assets.is_dir():
        fail("dist/assets missing or not a directory")
    for path in lab_files():
        text = read_text(path, f"dist/{path.relative_to(DIST)}")
        if "#ff5b14" in text.lower() or "--orange" in text:
            fail(f"stale orange token in {path.relative_to(DIST)}")
    styles = read_text(DIST / "styles.css", "dist/styles.css")
    if "#d9c7a0" not in styles and "--gold-flat" not in styles:
        fail("lab styles missing champagne tokens")
    for path in lab_files():
        text = read_text(path, f"dist/{path.relative_to(DIST)}")
        hrefs = href_values(text)
        page_dir = path.relative_to(DIST).parent.as_posix()
        if page_dir == ".":
            page_dir = ""
        for href in hrefs:
            # Check the decoded form too: &#46; and %77 decode before
            # the browser resolves the URL. The cleaned form drops a
            # tab or newline inside the name, as URL parsing does.
            for value in (href, url_clean(href), decoded(href)):
                if "w3ft" in value.lower() and not weft_href_ok(value):
                    fail(f"non-w3ft.org Weft href {href!r} in {path.name}")
        has_mirror = any(
            mirror_link(value, page_dir)
            for href in hrefs
            for value in (href, url_clean(href), decoded(href))
        )
        if has_mirror or "siliconcordat.com/weft" in text.lower():
            if "siliconcordat.com/weft is planned" not in text:
                fail(f"lab page links to /weft mirror in {path.name}")


def main() -> None:
    check_exists()
    check_retired_absent()
    check_weft_rewrites()
    check_headers_catchall()
    check_lab_pages()
    print("verify: dist/ passed all siliconcordat checks")


if __name__ == "__main__":
    main()
