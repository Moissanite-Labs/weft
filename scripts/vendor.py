#!/usr/bin/env python3
"""Vendor files that live in sibling repositories into site/.

  * Eido design modules from Moissanite-Labs/weft-eido (src/*.js) go to site/assets/js/.
  * The five exported widgets from Moissanite-Labs/weft-corpus
    (weft/browser-sources/widgets/) go to site/widgets/.

site/VENDORED.json records the source repository, the commit copied from and
each file's SHA-256. weft/runtime/aywa/site_selftest.py fails if a vendored
file is edited here, so changes have to go upstream first.

  python3 scripts/vendor.py --eido ../weft-eido --corpus ../weft-corpus
  python3 scripts/vendor.py --check     # verify hashes only (what CI runs)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
MANIFEST = SITE / "VENDORED.json"

SOURCES = {
    "eido": {
        "repository": "https://github.com/Moissanite-Labs/weft-eido",
        "files": {
            f"src/{name}.js": f"assets/js/{name}.js"
            for name in ("aesthetic-mixer", "simplex-pad", "cell-layout", "glyph-font")
        },
    },
    "corpus": {
        "repository": "https://github.com/Moissanite-Labs/weft-corpus",
        "files": {
            f"weft/browser-sources/widgets/{stem}{ext}": f"widgets/{stem}{ext}"
            for stem in (
                "01-sdf-laya-kinetic-typography",
                "02-mind-palace-spatial-memory",
                "03-morphogenetic-bioelectric-field",
                "04-neural-cellular-automata",
                "05-interaction-combinator-net",
            )
            for ext in (".html", ".jsx")
        },
    },
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check() -> list[str]:
    if SITE.is_symlink():
        return ["site is a symlink"]
    errors = []

    def object_without_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                errors.append(f"site/VENDORED.json has duplicate key {key!r}")
            obj[key] = value
        return obj

    try:
        manifest = json.loads(
            MANIFEST.read_text(), object_pairs_hook=object_without_duplicates
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return errors + [f"cannot read site/VENDORED.json: {exc}"]

    if not isinstance(manifest, dict) or not isinstance(manifest.get("sources"), dict):
        return errors + ["site/VENDORED.json must contain a sources object"]

    sources = manifest["sources"]
    for name in SOURCES:
        if name not in sources:
            errors.append(f"site/VENDORED.json is missing source {name}")
    for name in sorted(set(sources) - set(SOURCES)):
        errors.append(f"site/VENDORED.json has unknown source {name}")

    for name, spec in SOURCES.items():
        source = sources.get(name)
        if source is None:
            continue
        if not isinstance(source, dict):
            errors.append(f"site/VENDORED.json source {name} must be an object")
            continue
        if source.get("repository") != spec["repository"]:
            errors.append(
                f"site/VENDORED.json source {name} repository must be {spec['repository']}"
            )
        commit = source.get("commit")
        if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            errors.append(f"site/VENDORED.json source {name} commit must be a full hex commit")
            commit = "unknown"
        files = source.get("files")
        if not isinstance(files, dict):
            errors.append(f"site/VENDORED.json source {name} files must be an object")
            continue
        for upstream in spec["files"]:
            if upstream not in files:
                errors.append(f"site/VENDORED.json is missing {name}:{upstream}")
        for upstream in sorted(set(files) - set(spec["files"])):
            errors.append(f"site/VENDORED.json has unknown file {name}:{upstream}")

        for upstream, expected_path in spec["files"].items():
            entry = files.get(upstream)
            if entry is None:
                continue
            if not isinstance(entry, dict) or set(entry) != {"path", "sha256"}:
                errors.append(
                    f"site/VENDORED.json entry {name}:{upstream} must contain only path and sha256"
                )
                continue
            if entry["path"] != expected_path:
                errors.append(
                    f"site/VENDORED.json entry {name}:{upstream} path must be {expected_path}"
                )
            digest = entry["sha256"]
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                errors.append(
                    f"site/VENDORED.json entry {name}:{upstream} sha256 must be 64 hex characters"
                )
                continue
            link = _symlink_component(SITE, expected_path)
            if link is not None:
                errors.append(
                    f"vendored file site/{expected_path} is under symlinked path site/{link}"
                )
                continue
            local = SITE / expected_path
            if not local.is_file():
                errors.append(f"missing vendored file site/{expected_path} (from {name}:{upstream})")
                continue
            try:
                actual = sha256(local)
            except OSError as exc:
                errors.append(f"cannot read vendored file site/{expected_path}: {exc}")
                continue
            if actual != digest:
                errors.append(
                    f"site/{expected_path} differs from {name}:{upstream}@{commit[:12]}; "
                    "change it upstream, then run scripts/vendor.py"
                )
    return errors


def _symlink_component(base: Path, rel: str) -> str | None:
    """First component of base/rel that is a symlink, as a relative path."""
    current = base
    walked = []
    for part in Path(rel).parts:
        current = current / part
        walked.append(part)
        if current.is_symlink():
            return "/".join(walked)
    return None


def _load_manifest_for_update() -> dict:
    if not MANIFEST.exists():
        return {"sources": {}}
    if MANIFEST.is_symlink() or not MANIFEST.is_file():
        raise SystemExit("site/VENDORED.json is not a regular file")
    if MANIFEST.stat().st_nlink > 1:
        raise SystemExit("site/VENDORED.json is hard-linked")

    def object_without_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate key {key!r}")
            obj[key] = value
        return obj

    try:
        manifest = json.loads(
            MANIFEST.read_text(), object_pairs_hook=object_without_duplicates
        )
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise SystemExit(f"cannot read site/VENDORED.json: {exc}") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("sources", {}), dict):
        raise SystemExit("site/VENDORED.json must contain a sources object")
    manifest.setdefault("sources", {})
    return manifest


def vendor(checkouts: dict[str, Path]) -> dict:
    # Validate everything and read every source byte before writing
    # anything, so a refused run leaves site/ and the manifest as they
    # were. The manifest records a commit, so the vendored paths in the
    # checkout must be clean: dirty bytes are not bytes that commit
    # contains. Symlinks are refused on both sides rather than followed.
    # The copied bytes come from the git object at HEAD, not the working
    # file, so line-ending conversion and clean filters in the checkout
    # cannot put bytes in site/ that the recorded commit does not hold.
    # Index flags that hide working-file edits from git status
    # (assume-unchanged, skip-worktree) are refused by name, so an edit
    # is not silently left behind either.
    if SITE.is_symlink():
        raise SystemExit("site is a symlink")
    manifest = _load_manifest_for_update()
    staged = []  # (destination, bytes)
    records = {}
    for name, checkout in checkouts.items():
        if name not in SOURCES:
            raise SystemExit(f"unknown source {name}")
        spec = SOURCES[name]
        checkout = Path(checkout)
        if checkout.is_symlink() or not checkout.is_dir():
            raise SystemExit(f"{name}: {checkout} is not a checkout directory")
        try:
            commit = subprocess.check_output(
                ["git", "-C", str(checkout), "rev-parse", "HEAD"],
                stderr=subprocess.DEVNULL,
            ).decode().strip()
            status = subprocess.check_output(
                ["git", "-C", str(checkout), "status", "--porcelain", "--", *spec["files"]],
                stderr=subprocess.DEVNULL,
            ).decode()
            index_flags = subprocess.check_output(
                ["git", "-C", str(checkout), "ls-files", "-v", "-z", "--", *spec["files"]],
                stderr=subprocess.DEVNULL,
            ).decode()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise SystemExit(f"{name}: cannot read git state in {checkout}: {exc}") from exc
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit):
            raise SystemExit(f"{name}: HEAD in {checkout} is not a full hex commit")
        if status.strip():
            dirty = ", ".join(line[3:] for line in status.splitlines() if line.strip())
            raise SystemExit(
                f"{name}: vendored paths are not clean in {checkout}: {dirty}; "
                "commit or restore them first"
            )
        hidden = [
            entry[2:]
            for entry in index_flags.split("\0")
            if entry and entry[0] != "H"
        ]
        if hidden:
            raise SystemExit(
                f"{name}: vendored paths carry index flags in {checkout}: "
                f"{', '.join(hidden)}; clear assume-unchanged or skip-worktree first"
            )
        files = {}
        for upstream, local in spec["files"].items():
            link = _symlink_component(checkout, upstream)
            if link is not None:
                raise SystemExit(f"{name}: {link} in {checkout} is a symlink")
            src = checkout / upstream
            if not src.is_file():
                raise SystemExit(f"{name}: missing {upstream} in {checkout}")
            link = _symlink_component(SITE, local)
            if link is not None:
                raise SystemExit(f"site/{link} is a symlink")
            dst = SITE / local
            if dst.exists() and not dst.is_file():
                raise SystemExit(f"site/{local} exists and is not a file")
            if dst.exists() and dst.stat().st_nlink > 1:
                raise SystemExit(f"site/{local} is hard-linked")
            try:
                tree = subprocess.check_output(
                    ["git", "-C", str(checkout), "ls-tree", "-z", "HEAD", "--", upstream],
                    stderr=subprocess.DEVNULL,
                ).decode()
                entry = tree.rstrip("\0")
                meta, _, _ = entry.partition("\t")
                parts = meta.split()
                if len(parts) != 3 or parts[1] != "blob" or parts[0] not in ("100644", "100755"):
                    raise SystemExit(
                        f"{name}: {upstream} is not a regular file at HEAD in {checkout}"
                    )
                data = subprocess.check_output(
                    ["git", "-C", str(checkout), "cat-file", "blob", parts[2]],
                    stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.CalledProcessError) as exc:
                raise SystemExit(
                    f"{name}: cannot read {upstream} at HEAD in {checkout}: {exc}"
                ) from exc
            staged.append((dst, data))
            files[upstream] = {"path": local, "sha256": hashlib.sha256(data).hexdigest()}
        records[name] = {"repository": spec["repository"], "commit": commit, "files": files}

    for dst, data in staged:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    manifest["note"] = "Files copied from sibling repositories. Do not edit here; see scripts/vendor.py."
    manifest["sources"].update(records)
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--eido", type=Path, help="path to a Moissanite-Labs/weft-eido checkout")
    parser.add_argument("--corpus", type=Path, help="path to a Moissanite-Labs/weft-corpus checkout")
    parser.add_argument("--check", action="store_true", help="only verify vendored hashes")
    args = parser.parse_args()
    if not args.check:
        checkouts = {k: v for k, v in (("eido", args.eido), ("corpus", args.corpus)) if v}
        if not checkouts:
            parser.error("give --eido and/or --corpus, or --check")
        vendor(checkouts)
    errors = check()
    for e in errors:
        print(f"FAIL {e}", file=sys.stderr)
    print(json.dumps({"status": "FAIL" if errors else "PASS"}))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
