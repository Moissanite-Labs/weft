#!/usr/bin/env python3
"""Build dist/ for Worker ml-siliconcordat: lab pages at / and /ml, Weft mirror at /weft."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "siliconcordat" / "sources-manifest.json"
DIST = ROOT / "dist"
SITE = ROOT / "site"

REWRITE_SUFFIXES = {".html", ".css", ".js", ".json", ".svg"}
TEXT_HEADERS_NAME = "_headers"

# Retired #79 paths — must not appear under dist/weft.
RETIRED_REL_PATHS = (
    "assets/js/weft-loom.js",
    "assets/shaders/dashboard_layout.wgsl",
    "assets/workers/telemetry-worker.js",
    "data/moissanite_telemetry.json",
    "data/moissanite_telemetry.bin",
    "data/telemetry.jsonl",
)
RETIRED_DIR_PREFIXES = ("data/", "assets/shaders/", "assets/workers/")
EXCLUDED_SITE_GLOBS = ("lab/field/**",)

SC_WEEFT = "https://siliconcordat.com/weft"
W3FT = "https://w3ft.org"


def load_manifest() -> dict:
    with MANIFEST_PATH.open(encoding="utf-8") as fh:
        return json.load(fh)


def ensure_tree(sha: str) -> bool:
    probe = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{tree}}"],
        cwd=ROOT,
        capture_output=True,
    )
    return probe.returncode == 0


def site_tree_at(rev: str) -> str:
    return subprocess.check_output(
        ["git", "rev-parse", f"{rev}:site"],
        cwd=ROOT,
        text=True,
    ).strip()


def dirty_site_entries() -> list[str]:
    """Working-tree site/ entries that differ from HEAD, or are not in it.

    Ignored files count: copy_weft_tree copies every file under site/, so
    an ignored file there would reach dist/weft without being in the pin.
    Files flagged assume-unchanged or skip-worktree count too, because
    git status does not report their edits.
    """
    status = subprocess.run(
        [
            "git",
            "status",
            "--porcelain=v1",
            "--untracked-files=all",
            "--ignored=matching",
            "--",
            "site",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if status.returncode != 0:
        print(
            f"error: could not check site/ for local changes: {status.stderr.strip()}",
            file=sys.stderr,
        )
        sys.exit(1)
    entries = [line for line in status.stdout.splitlines() if line.strip()]
    flagged = subprocess.run(
        ["git", "ls-files", "-v", "--", "site"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if flagged.returncode != 0:
        print(
            f"error: could not list site/ index flags: {flagged.stderr.strip()}",
            file=sys.stderr,
        )
        sys.exit(1)
    for line in flagged.stdout.splitlines():
        tag, _, path = line.partition(" ")
        if tag.islower() or tag == "S":
            entries.append(f"{tag} {path} (index flag hides local edits)")
    return entries


def assert_weft_pin(manifest: dict) -> None:
    """Require weft.site_tree to exist, equal HEAD:site, and match site/.

    The pin is the git tree hash of site/, not a commit SHA, so it still
    resolves after a squash merge: the squash commit keeps the same site/
    tree. The build copies the working-tree site/ into dist/weft only after
    this check passes, so site/ must also be clean: a local edit, an
    untracked file, or an ignored file under site/ is not in the pin and
    must not reach the deployed mirror.
    """
    pinned = (manifest.get("weft") or {}).get("site_tree")
    if not isinstance(pinned, str) or not pinned:
        print("error: weft site_tree pin is missing", file=sys.stderr)
        sys.exit(1)
    if not ensure_tree(pinned):
        print(
            f"error: pinned weft site tree {pinned} cannot be resolved",
            file=sys.stderr,
        )
        sys.exit(1)
    try:
        head_site = site_tree_at("HEAD")
    except subprocess.CalledProcessError as exc:
        print(f"error: could not resolve site/ tree: {exc}", file=sys.stderr)
        sys.exit(1)
    if head_site != pinned:
        print(
            "error: site/ at HEAD does not match the pinned weft site tree "
            f"{pinned} (HEAD:site={head_site})",
            file=sys.stderr,
        )
        sys.exit(1)
    dirty = dirty_site_entries()
    if dirty:
        print(
            "error: site/ has local changes that are not in the pinned "
            "weft site tree; commit, stash, or remove them before building:",
            file=sys.stderr,
        )
        for entry in dirty:
            print(f"  {entry}", file=sys.stderr)
        sys.exit(1)


def should_skip_site_file(rel: str) -> bool:
    rel_norm = rel.replace("\\", "/")
    for retired in RETIRED_REL_PATHS:
        if rel_norm == retired or rel_norm.endswith("/" + retired):
            return True
    for prefix in RETIRED_DIR_PREFIXES:
        if rel_norm.startswith(prefix):
            return True
    if rel_norm.startswith("lab/field/"):
        return True
    return False


def rewrite_w3ft_urls(text: str) -> str:
    text = text.replace(f"{W3FT}/", f"{SC_WEEFT}/")
    text = text.replace(W3FT, SC_WEEFT)
    return text


def rewrite_root_paths_in_text(text: str) -> str:
    text = rewrite_w3ft_urls(text)

    def qsub(m: re.Match[str]) -> str:
        q, path = m.group(1), m.group(2)
        if path.startswith("/weft"):
            return m.group(0)
        if path == "/":
            return f"{q}/weft/{q}"
        if path.startswith("/#"):
            return f"{q}/weft{path}{q}"
        if re.match(r"^/(assets|papers|widgets)(/|$)", path) or path in (
            "/favicon.svg",
            "/og.png",
            "/404.html",
        ):
            return f"{q}/weft{path}{q}"
        return m.group(0)

    text = re.sub(r'(?P<q>["\'])(/[^"\']*)(?P=q)', qsub, text)
    text = re.sub(
        r"url\(\s*/(?!weft/)(assets/)",
        r"url(/weft/\1",
        text,
    )
    return text


_PATH_LINE = re.compile(r"^(/\S*)$")


def rewrite_headers(text: str) -> str:
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        m = _PATH_LINE.match(bare)
        if m and bare.startswith("/") and not bare.startswith("#"):
            if bare == "/*":
                path = "/weft/*"
            elif bare == "/":
                path = "/weft/"
            elif bare.startswith("/weft"):
                path = bare
            else:
                path = f"/weft{bare}"
            newline = "\n" if line.endswith("\n") else ""
            line = path + newline
        out.append(line)
    return "".join(out)


def rewrite_file(rel: Path, raw: bytes) -> bytes:
    if rel.name == TEXT_HEADERS_NAME:
        return rewrite_headers(raw.decode("utf-8")).encode("utf-8")
    if rel.suffix.lower() in REWRITE_SUFFIXES or rel.suffix == "":
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw
        return rewrite_root_paths_in_text(text).encode("utf-8")
    return raw


def copy_weft_tree() -> None:
    weft_root = DIST / "weft"
    if weft_root.exists():
        shutil.rmtree(weft_root)
    weft_root.mkdir(parents=True)
    for src in sorted(SITE.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(SITE).as_posix()
        if should_skip_site_file(rel):
            continue
        dest = weft_root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        dest.write_bytes(rewrite_file(Path(rel), data))


def fetch_lab_checkout(sha: str, repo_url: str) -> Path:
    cache = ROOT / ".cache" / "siliconcordat-lab" / sha
    if (cache / "docs" / "index.html").is_file():
        return cache
    cache.parent.mkdir(parents=True, exist_ok=True)
    if cache.exists():
        shutil.rmtree(cache)
    subprocess.run(
        ["git", "clone", "--filter=blob:none", "--no-checkout", repo_url, str(cache)],
        check=True,
    )
    subprocess.run(["git", "fetch", "origin", sha], cwd=cache, check=True)
    subprocess.run(["git", "checkout", sha], cwd=cache, check=True)
    return cache


def copy_lab_docs(lab_root: Path, docs_sub: str) -> None:
    docs = lab_root / docs_sub
    mapping = [
        (docs / "index.html", DIST / "index.html"),
        (docs / "styles.css", DIST / "styles.css"),
        (docs / "ml" / "index.html", DIST / "ml" / "index.html"),
    ]
    for src, dest in mapping:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    assets_src = docs / "assets"
    assets_dest = DIST / "assets"
    if assets_dest.exists():
        shutil.rmtree(assets_dest)
    shutil.copytree(assets_src, assets_dest)


def build() -> None:
    manifest = load_manifest()
    assert_weft_pin(manifest)
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    copy_weft_tree()
    lab = manifest["lab_site"]
    lab_root = fetch_lab_checkout(lab["sha"], lab["repo"] + ".git")
    copy_lab_docs(lab_root, lab["docs_path"])
    print(f"Built {DIST} (weft site_tree @ {manifest['weft']['site_tree'][:12]}, lab @ {lab['sha'][:12]})")


def main() -> None:
    build()


if __name__ == "__main__":
    main()
