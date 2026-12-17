#!/usr/bin/env python3
"""CI checks for the generated ml-siliconcordat dist/ tree."""

from __future__ import annotations

import html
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
BAD_WEEFT_PATH = re.compile(
    r"(?<![\w-])(?<![\w/])/(?:assets|papers)(?=$|[/\?#\s\"'`<>\]\)}])"
)
WEFT_OK = re.compile(r"/weft/assets/|/weft/papers/")
# Text kinds the build copies or rewrites into dist/weft. Extensionless
# files are rewritten by the build too, so they are read here as well.
TEXT_SUFFIXES = {".html", ".htm", ".xhtml", ".css", ".js", ".mjs", ".jsx", ".json", ".svg", ".txt", ".xml"}
# URL attributes in double quotes, single quotes, or unquoted, with
# optional spaces around "=". The lookbehind keeps data-href and similar
# names out. src, action, formaction and poster load or submit to a URL
# the same way href does.
HREF_VALUE = re.compile(
    r"""(?<![-\w])(?:href|src|action|formaction|poster)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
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
    written and does not turn into a space or a backslash here.
    """
    def entity(match: re.Match) -> str:
        value = html.unescape(match.group(0))
        return value if len(value) == 1 and (value.isalnum() or value in "/._-~") else match.group(0)

    def percent(match: re.Match) -> str:
        value = unquote(match.group(0))
        return value if value.isalnum() or value in "/._-~" else match.group(0)

    text = re.sub(r"&(?:#[0-9]+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]+);", entity, text)
    return re.sub(r"%[0-9a-fA-F]{2}", percent, text)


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
    for path in iter_weft_text_files():
        # ASCII paths stay readable even when other bytes are not UTF-8.
        text = path.read_bytes().decode("utf-8", errors="replace")
        if BAD_WEEFT_PATH.search(text) or BAD_WEEFT_PATH.search(decoded(text)):
            fail(f"unprefixed /assets or /papers in {path.relative_to(DIST)}")
        if "/weft/assets" in text:
            saw_assets = True
        if "/weft/papers" in text:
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


def href_values(text: str) -> list[str]:
    return [
        next(group for group in match.groups() if group is not None)
        for match in HREF_VALUE.finditer(text)
    ]


def lab_files() -> list[Path]:
    # The build copies all three lab files unconditionally, so each one
    # must be present as a regular file.
    paths = [DIST / "index.html", DIST / "styles.css", DIST / "ml" / "index.html"]
    for path in paths:
        require_regular_file(path, f"dist/{path.relative_to(DIST)}")
    return paths


def check_lab_pages() -> None:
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
        for href in hrefs:
            # Check the decoded form too: &#46; and %77 decode before
            # the browser resolves the URL.
            for value in (href, decoded(href)):
                if "w3ft" in value.lower() and not weft_href_ok(value):
                    fail(f"non-w3ft.org Weft href {href!r} in {path.name}")
        mirror_link = any(
            value == "/weft"
            or value.startswith(("/weft/", "/weft?", "/weft#"))
            or "siliconcordat.com/weft" in value.lower()
            for href in hrefs
            for value in (href, decoded(href))
        )
        if mirror_link or "siliconcordat.com/weft" in text.lower():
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
