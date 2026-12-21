#!/usr/bin/env python3
"""Build dist/ for Worker ml-siliconcordat: lab pages at / and /ml, Weft mirror at /weft."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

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


_HEX40 = re.compile(r"^[0-9a-f]{40}\Z")
_MANIFEST_KEYS = {
    "weft": {"repo", "site_tree", "site_path"},
    "lab_site": {"repo", "sha", "docs_path"},
}


def _fail_manifest(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def _https_repo_error(value: object, field: str) -> str | None:
    """None when value is a plain https repository URL, else the problem."""
    if not isinstance(value, str) or not value:
        return f"{field} must be a non-empty string"
    if any(ch.isspace() or ord(ch) <= 0x20 or ord(ch) == 0x7F or ch == "\\" for ch in value):
        return f"{field} must not contain whitespace or backslashes"
    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError:
        return f"{field} is not a valid https URL"
    if parsed.scheme != "https" or not parsed.hostname:
        return f"{field} must be an https URL with a host"
    if parsed.username is not None or port not in (None, 443):
        return f"{field} must not carry userinfo or a non-443 port"
    if not parsed.path.strip("/") or parsed.query or parsed.fragment:
        return f"{field} must name a repository path, with no query or fragment"
    return None


def _docs_path_error(value: object) -> str | None:
    """None when value is a plain relative path inside the checkout."""
    if not isinstance(value, str) or not value:
        return "lab_site.docs_path must be a non-empty string"
    if "\\" in value or value.startswith("/"):
        return "lab_site.docs_path must be a relative path with forward slashes"
    if any(part in ("", ".", "..") for part in value.split("/")):
        return "lab_site.docs_path must not contain empty, dot, or parent parts"
    return None


def validate_manifest(manifest: object) -> dict:
    """Check the sources manifest shape before any value is used.

    Every value reaches a path, a clone, or a copy, so unknown or
    misspelled keys fail here instead of passing unseen.
    """
    if not isinstance(manifest, dict):
        _fail_manifest("sources manifest must be a JSON object")
    if set(manifest) != set(_MANIFEST_KEYS):
        got = ", ".join(sorted(str(key) for key in manifest)) or "nothing"
        _fail_manifest(f"sources manifest keys must be exactly lab_site and weft, got {got}")
    for section, keys in _MANIFEST_KEYS.items():
        value = manifest[section]
        if not isinstance(value, dict):
            _fail_manifest(f"{section} must be an object")
        if set(value) != keys:
            got = ", ".join(sorted(str(key) for key in value)) or "nothing"
            want = ", ".join(sorted(keys))
            _fail_manifest(f"{section} keys must be exactly {want}, got {got}")
        for key, item in value.items():
            if not isinstance(item, str) or not item:
                _fail_manifest(f"{section}.{key} must be a non-empty string")
    weft = manifest["weft"]
    lab = manifest["lab_site"]
    if not _HEX40.match(weft["site_tree"]):
        _fail_manifest("weft.site_tree must be 40 lowercase hex characters")
    if weft["site_path"] != "site":
        _fail_manifest("weft.site_path must be site; the build does not honour another path")
    for field, value in (("weft.repo", weft["repo"]), ("lab_site.repo", lab["repo"])):
        error = _https_repo_error(value, field)
        if error:
            _fail_manifest(error)
    if not _HEX40.match(lab["sha"]):
        _fail_manifest("lab_site.sha must be 40 lowercase hex characters")
    error = _docs_path_error(lab["docs_path"])
    if error:
        _fail_manifest(error)
    return manifest


def load_manifest() -> dict:
    def no_duplicate_keys(pairs: list) -> dict:
        obj: dict = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate key {key!r} in sources manifest")
            obj[key] = value
        return obj

    with MANIFEST_PATH.open(encoding="utf-8") as fh:
        try:
            manifest = json.load(fh, object_pairs_hook=no_duplicate_keys)
        except ValueError as exc:
            _fail_manifest(f"could not read sources manifest: {exc}")
    return validate_manifest(manifest)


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
    weft = manifest.get("weft") if isinstance(manifest, dict) else None
    pinned = weft.get("site_tree") if isinstance(weft, dict) else None
    if not isinstance(pinned, str) or not pinned:
        print("error: weft site_tree pin is missing", file=sys.stderr)
        sys.exit(1)
    if not _HEX40.match(pinned):
        print(
            "error: weft site_tree pin must be 40 lowercase hex characters",
            file=sys.stderr,
        )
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
    for src in sorted(SITE.rglob("*")):
        rel = src.relative_to(SITE).as_posix()
        if src.is_symlink() and not should_skip_site_file(rel):
            raise ValueError(
                f"site/{rel} is a symlink; refusing to copy its target into dist/weft"
            )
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
    if not isinstance(sha, str) or not _HEX40.match(sha):
        raise ValueError("lab sha must be 40 lowercase hex characters")
    error = _https_repo_error(repo_url, "lab repo")
    if error:
        raise ValueError(error)
    cache = ROOT / ".cache" / "siliconcordat-lab" / sha
    if cache.is_symlink():
        raise ValueError(f"lab cache path {cache} is a symlink")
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


def _lab_docs_sources(lab_root: Path, docs_sub: str) -> tuple[list, Path]:
    """The lab files to copy, checked before anything is copied."""
    error = _docs_path_error(docs_sub)
    if error:
        raise ValueError(error)
    docs = lab_root / docs_sub
    if docs.is_symlink() or not docs.resolve().is_relative_to(lab_root.resolve()):
        raise ValueError(f"lab docs path {docs_sub!r} resolves outside the checkout")
    mapping = [
        (docs / "index.html", DIST / "index.html"),
        (docs / "styles.css", DIST / "styles.css"),
        (docs / "ml" / "index.html", DIST / "ml" / "index.html"),
    ]
    for src, _dest in mapping:
        if src.is_symlink() or not src.is_file():
            raise ValueError(f"lab source {src} is missing or a symlink")
    assets_src = docs / "assets"
    if assets_src.is_symlink() or not assets_src.is_dir():
        raise ValueError(f"lab assets {assets_src} is missing or a symlink")
    for path in sorted(assets_src.rglob("*")):
        if path.is_symlink():
            raise ValueError(
                f"lab asset {path} is a symlink; refusing to copy its target"
            )
    return mapping, assets_src


def copy_lab_docs(lab_root: Path, docs_sub: str) -> None:
    mapping, assets_src = _lab_docs_sources(lab_root, docs_sub)
    for src, dest in mapping:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    assets_dest = DIST / "assets"
    if assets_dest.exists():
        shutil.rmtree(assets_dest)
    shutil.copytree(assets_src, assets_dest)


def build() -> None:
    manifest = load_manifest()
    assert_weft_pin(manifest)
    lab = manifest["lab_site"]
    repo_url = lab["repo"] if lab["repo"].endswith(".git") else lab["repo"] + ".git"
    lab_root = fetch_lab_checkout(lab["sha"], repo_url)
    _lab_docs_sources(lab_root, lab["docs_path"])
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    copy_weft_tree()
    copy_lab_docs(lab_root, lab["docs_path"])
    print(f"Built {DIST} (weft site_tree @ {manifest['weft']['site_tree'][:12]}, lab @ {lab['sha'][:12]})")


def main() -> None:
    build()


if __name__ == "__main__":
    main()
