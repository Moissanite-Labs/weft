#!/usr/bin/env python3
"""
Synchronize Aywa field-test artifacts into `weft/runtime/aywa/web/` and stage a
deployable public bundle (`dist/`) for w3ft.org from `site/`.

Everything under `site/` is public. Field fixtures and the retired WebGPU loom
live under `weft/runtime/aywa/web/` and are excluded from deploy (#79).

  python3 scripts/sync_pages_seed.py                 # regenerate telemetry fixtures and shader copy
  python3 scripts/sync_pages_seed.py --stage-dist dist   # also stage dist/ for deploy
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
from typing import Any, Dict, List

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

AYWA = os.path.join(ROOT, "weft", "runtime", "aywa")
AYWA_WEB = os.path.join(AYWA, "web")
AYWA_WEB_DATA = os.path.join(AYWA_WEB, "data")
AYWA_WEB_SHADERS = os.path.join(AYWA_WEB, "assets", "shaders")
SITE = os.path.join(ROOT, "site")

# Issue #19: only these site files/directories are staged into the deploy bundle.
PUBLIC_PAGES_FILES = ("index.html", "404.html", "favicon.svg", "og.png", "_headers", "seed-manifest.json")
PUBLIC_PAGES_DIRS = ("assets", "widgets", "papers")
FORBIDDEN_INTERNAL_DOCS = (
    "corpus",
    "program",
    "whitepapers",
    "design-notes",
    "tech",
    "interfaces",
    "wiki",
    "mission.md",
    "glossary.md",
    "roadmap.md",
)

# Issue #79: retired field assets must not reappear under site/.
FORBIDDEN_SITE_FIELD_PATHS = (
    "assets/js/weft-loom.js",
    "assets/shaders/dashboard_layout.wgsl",
    "assets/workers/telemetry-worker.js",
    "data/moissanite_telemetry.json",
    "data/moissanite_telemetry.bin",
    "data/telemetry.jsonl",
)


# Names that must never ride along inside an allow-listed directory (#396).
# The directories are copied whole, so a name rule is the only guard a
# planted file meets. Hidden segments cover `.env` and `.git`; the lists
# below cover the non-hidden secret and backup shapes.
SECRET_NAME_PREFIXES = ("id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
                        "credentials.", "credentials-", "credentials_")
SECRET_NAME_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
BACKUP_NAME_SUFFIXES = (".bak", ".orig", ".swp", ".swo", "~")


def _check_staged_source() -> None:
    """Every allow-listed entry must exist as a real file or directory.

    A symlink anywhere in the staged tree would copy its target, which can
    sit outside `site/`, so symlinks are refused rather than followed. A
    hard link does the same with no target to read, so a file with more
    than one link is refused too. Forbidden internal names, hidden names,
    secret-shaped names, backup names, and retired field paths are refused
    at any depth and in any case, not only at the top level. A forbidden
    name matches with any extension, so `corpus.md` meets the `corpus`
    rule. Non-regular files are refused here, before the old dist is
    removed, instead of failing inside the copy.
    """
    forbidden_names = {name.lower() for name in FORBIDDEN_INTERNAL_DOCS}
    forbidden_stems = {name.rsplit(".", 1)[0] for name in forbidden_names}
    forbidden_paths = {rel.lower() for rel in FORBIDDEN_SITE_FIELD_PATHS}

    def check(rel: str) -> None:
        # A file named in PUBLIC_PAGES_FILES may carry a hidden segment,
        # as .well-known/security.txt does. The exception covers that
        # exact declared path only. A hidden name anywhere else, such
        # as assets/.env, still refuses.
        declared = rel in PUBLIC_PAGES_FILES
        parts = rel.split(os.sep)
        for part in parts:
            lower = part.lower()
            stem = lower.split(".", 1)[0]
            if lower in forbidden_names or stem in forbidden_stems:
                raise RuntimeError(f"Forbidden internal docs in Pages source: {rel}")
            if part.startswith(".") and not declared:
                raise RuntimeError(f"Hidden name in Pages source: {rel}")
            if lower == "credentials" or lower.startswith(SECRET_NAME_PREFIXES) or lower.endswith(SECRET_NAME_SUFFIXES):
                raise RuntimeError(f"Secret-shaped name in Pages source: {rel}")
            if lower.endswith(BACKUP_NAME_SUFFIXES):
                raise RuntimeError(f"Backup name in Pages source: {rel}")
        if rel.lower() in forbidden_paths:
            raise RuntimeError(f"Retired field assets in Pages source (#79): {rel}")

    def check_file(path: str, rel: str) -> None:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError(f"Non-regular file in Pages source: {rel}")
        if info.st_nlink > 1:
            raise RuntimeError(f"Hard-linked file in Pages source would copy its other name: {rel}")

    for fname in PUBLIC_PAGES_FILES:
        src = os.path.join(SITE, fname)
        if os.path.islink(src) or not os.path.isfile(src):
            raise RuntimeError(f"Allow-listed Pages file missing or a symlink: {fname}")
        check(fname)
        check_file(src, fname)
    for dname in PUBLIC_PAGES_DIRS:
        src = os.path.join(SITE, dname)
        if os.path.islink(src) or not os.path.isdir(src):
            raise RuntimeError(f"Allow-listed Pages directory missing or a symlink: {dname}")
        check(dname)
        for dirpath, dirnames, filenames in os.walk(src):
            for name in dirnames:
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, SITE)
                if os.path.islink(path):
                    raise RuntimeError(f"Symlink in Pages source would copy its target: {rel}")
                check(rel)
            for name in filenames:
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, SITE)
                if os.path.islink(path):
                    raise RuntimeError(f"Symlink in Pages source would copy its target: {rel}")
                check(rel)
                check_file(path, rel)


def _check_write_destination(path: str) -> None:
    """Refuse to write through a symlink or onto a non-regular file.

    The sync step writes `site/seed-manifest.json` and copies the shader
    before staging runs, so the staging symlink check cannot protect a
    write destination. A missing destination is fine; it is created.
    """
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
        raise RuntimeError(f"Refusing to write through a symlink or non-regular file: {path}")


def stage_pages_dist(dist_dir: str) -> Dict[str, Any]:
    """
    Stage ONLY the allow-listed public site files from `site/` into `dist_dir`
    so internal docs (`docs/corpus/`, `docs/program/`, `docs/whitepapers/`, etc.)
    never enter the published Pages artifact (#19).
    """
    dist = os.path.realpath(dist_dir)
    site = os.path.realpath(SITE)
    root = os.path.realpath(ROOT)
    # The dist tree is removed before staging, so it must not be the
    # source tree, a parent of it, or inside `site/`. A fresh `dist/`
    # inside the repository stays allowed, as the docstring shows.
    if dist in (site, root) or site.startswith(dist + os.sep) or root.startswith(dist + os.sep):
        raise RuntimeError(f"Pages dist path overlaps the source tree: {dist_dir}")
    if dist.startswith(site + os.sep):
        raise RuntimeError(f"Pages dist path is inside site/: {dist_dir}")
    # Validate the source before removing any previous dist, so a bad
    # source tree leaves the last good bundle in place.
    _check_staged_source()
    if os.path.lexists(dist):
        if os.path.islink(dist) or not os.path.isdir(dist):
            raise RuntimeError(f"Pages dist path exists and is not a directory: {dist_dir}")
        # Only a previous staging result may be removed. Anything else
        # at the dist path is a wrong path, not a bundle to replace.
        known = {name.split("/")[0] for name in PUBLIC_PAGES_FILES} | set(PUBLIC_PAGES_DIRS)
        unknown = sorted(set(os.listdir(dist)) - known)
        if unknown:
            raise RuntimeError(f"Pages dist path holds files staging did not write: {unknown}")
        # A nested declared file owns only its own path. The parent
        # directory in a previous bundle may hold the declared entries
        # and nothing else, or removing the bundle would delete a file
        # staging did not write.
        checked_parents = set()
        for fname in PUBLIC_PAGES_FILES:
            parts = fname.split("/")
            for depth in range(1, len(parts)):
                parent_parts = tuple(parts[:depth])
                if parent_parts in checked_parents:
                    continue
                checked_parents.add(parent_parts)
                parent = os.path.join(dist, *parent_parts)
                if not os.path.lexists(parent):
                    continue
                if os.path.islink(parent) or not os.path.isdir(parent):
                    raise RuntimeError(
                        f"Pages dist path holds files staging did not write: {['/'.join(parent_parts)]}"
                    )
                allowed = {
                    other.split("/")[depth]
                    for other in PUBLIC_PAGES_FILES
                    if len(other.split("/")) > depth
                    and tuple(other.split("/")[:depth]) == parent_parts
                }
                extra = sorted(set(os.listdir(parent)) - allowed)
                if extra:
                    paths = ["/".join(parent_parts + (name,)) for name in extra]
                    raise RuntimeError(f"Pages dist path holds files staging did not write: {paths}")
        shutil.rmtree(dist)
    os.makedirs(dist)

    staged: List[str] = []
    for fname in PUBLIC_PAGES_FILES:
        dest = os.path.join(dist, fname)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(os.path.join(SITE, fname), dest)
        staged.append(fname)

    for dname in PUBLIC_PAGES_DIRS:
        shutil.copytree(os.path.join(SITE, dname), os.path.join(dist, dname))
        staged.append(f"{dname}/")

    return {"dist_dir": dist_dir, "staged": staged, "leaked_internal_docs": []}


def sync_docs_seed() -> Dict[str, Any]:
    from weft.runtime.telemetry.harvester import harvest_moissanite_telemetry

    _check_write_destination(os.path.join(SITE, "seed-manifest.json"))
    _check_write_destination(os.path.join(AYWA_WEB_SHADERS, "dashboard_layout.wgsl"))
    os.makedirs(AYWA_WEB_DATA, exist_ok=True)
    os.makedirs(AYWA_WEB_SHADERS, exist_ok=True)
    harvest_moissanite_telemetry(AYWA_WEB_DATA, live=False)
    shutil.copy2(
        os.path.join(AYWA, "dashboard_layout.wgsl"),
        os.path.join(AYWA_WEB_SHADERS, "dashboard_layout.wgsl"),
    )
    still_present = [rel for rel in FORBIDDEN_SITE_FIELD_PATHS if os.path.exists(os.path.join(SITE, rel))]
    if still_present:
        raise RuntimeError(f"Retired field assets still under site/ (#79): {still_present}")

    manifest = {
        "source": "weft/runtime/aywa/web",
        "field_assets": [
            "weft/runtime/aywa/web/data/moissanite_telemetry.json",
            "weft/runtime/aywa/web/data/moissanite_telemetry.bin",
            "weft/runtime/aywa/web/data/telemetry.jsonl",
            "weft/runtime/aywa/web/assets/shaders/dashboard_layout.wgsl",
            "weft/runtime/aywa/web/assets/js/weft-loom.js",
            "weft/runtime/aywa/web/assets/workers/telemetry-worker.js",
        ],
        "vendored": "VENDORED.json (Eido modules and corpus widgets; see scripts/vendor.py)",
        "public_pages_allowlist": list(PUBLIC_PAGES_FILES) + [f"{d}/" for d in PUBLIC_PAGES_DIRS],
    }
    with open(os.path.join(SITE, "seed-manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    return {"status": "OK", "site": SITE, "aywa_web": AYWA_WEB, "manifest": manifest}


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync Aywa web fixtures and optionally stage allow-listed dist/")
    parser.add_argument("--stage-dist", default=None, help="Directory to stage allow-listed Pages bundle into.")
    args = parser.parse_args()
    res = sync_docs_seed()
    if args.stage_dist:
        res["staged_dist"] = stage_pages_dist(args.stage_dist)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
