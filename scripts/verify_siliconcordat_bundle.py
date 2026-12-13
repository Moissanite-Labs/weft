#!/usr/bin/env python3
"""CI checks for the generated ml-siliconcordat dist/ tree."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import urlparse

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
BAD_WEEFT_PATH = re.compile(
    r'(?<![\w-])(?<![\w/])/assets/|(?<![\w-])(?<![\w/])/papers/'
)
WEFT_OK = re.compile(r"/weft/assets/|/weft/papers/")
# Text kinds the build copies or rewrites into dist/weft. Extensionless
# files are rewritten by the build too, so they are read here as well.
TEXT_SUFFIXES = {".html", ".css", ".js", ".mjs", ".jsx", ".json", ".svg", ".txt", ".xml"}
# href in double quotes, single quotes, or unquoted, with optional spaces
# around "=". The lookbehind keeps data-href and similar names out.
HREF_VALUE = re.compile(
    r"""(?<![-\w])href\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'`=<>]+))""",
    re.I,
)


def fail(msg: str) -> None:
    print(f"verify: {msg}", file=sys.stderr)
    sys.exit(1)


def check_exists() -> None:
    if not WEFT.is_dir():
        fail("dist/weft missing — run scripts/build_siliconcordat_bundle.py")


def check_retired_absent() -> None:
    for rel in RETIRED:
        if (WEFT / rel).exists():
            fail(f"retired path still present: weft/{rel}")
    for bad_dir in ("data", "assets/shaders", "assets/workers"):
        if (WEFT / bad_dir).exists():
            fail(f"retired directory present: weft/{bad_dir}")


def iter_weft_text_files():
    for path in WEFT.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.suffix == "":
            yield path


def check_weft_rewrites() -> None:
    saw_assets = saw_papers = False
    for path in iter_weft_text_files():
        # ASCII paths stay readable even when other bytes are not UTF-8.
        text = path.read_bytes().decode("utf-8", errors="replace")
        if BAD_WEEFT_PATH.search(text):
            fail(f"unprefixed /assets or /papers in {path.relative_to(DIST)}")
        if "/weft/assets" in text:
            saw_assets = True
        if "/weft/papers" in text:
            saw_papers = True
    if not saw_assets or not saw_papers:
        fail("expected /weft/assets and /weft/papers in generated weft HTML/CSS")


def check_headers_catchall() -> None:
    headers = (WEFT / "_headers").read_text(encoding="utf-8")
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
    paths = [DIST / "index.html", DIST / "styles.css", DIST / "ml" / "index.html"]
    return [p for p in paths if p.is_file()]


def check_lab_pages() -> None:
    for path in lab_files():
        text = path.read_text(encoding="utf-8")
        if "#ff5b14" in text.lower() or "--orange" in text:
            fail(f"stale orange token in {path.relative_to(DIST)}")
    styles = (DIST / "styles.css").read_text(encoding="utf-8")
    if "#d9c7a0" not in styles and "--gold-flat" not in styles:
        fail("lab styles missing champagne tokens")
    for path in lab_files():
        text = path.read_text(encoding="utf-8")
        hrefs = href_values(text)
        for href in hrefs:
            if "w3ft" in href.lower() and not weft_href_ok(href):
                fail(f"non-w3ft.org Weft href {href!r} in {path.name}")
        mirror_link = any(
            href == "/weft"
            or href.startswith(("/weft/", "/weft?", "/weft#"))
            or "siliconcordat.com/weft" in href.lower()
            for href in hrefs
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
