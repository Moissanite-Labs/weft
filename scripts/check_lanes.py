#!/usr/bin/env python3
"""Keep research records out of the build repository.

weft holds code, CI, the site, the papers and the program documents. Experiment
records, audits, incident write-ups and design notes live in
Moissanite-Labs/weft-loom. This check reads the tracked tree, so it needs no
history and runs the same on a pull request, a merge group and main.

Exit status: 0 when the tree is clean, 1 when a research path is tracked here.
"""

from __future__ import annotations

import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOM = "https://github.com/Moissanite-Labs/weft-loom"

# Directories that belong to weft-loom. Nothing may be tracked under them here.
RESEARCH_DIRS = (
    "docs/program/experiments/",
    "docs/program/audit/",
    "experiments/",
    "audit/",
    "incidents/",
    "notes/",
)

# Design notes that stay here because papers, the site self-test or the README
# cite them by path. New design notes go to weft-loom's notes/.
DESIGN_NOTES_DIR = "docs/design-notes/"
KEPT_DESIGN_NOTES = frozenset(
    {
        "docs/design-notes/apple-silicon-dissipative-swarm.md",
        "docs/design-notes/constitution-vs-contract.md",
    }
)


def tracked_files(root: Path = ROOT) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
    ).stdout
    # surrogateescape keeps a non-UTF-8 filename readable instead of
    # crashing the check; the ASCII directory names still match.
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def _clean(component: str) -> str:
    # One directory name, read the way a reader or another system reads it.
    # NFKC folds fullwidth letters to plain ones and a non-breaking space to
    # a space. Format characters (zero-width space, byte order mark, bidi
    # controls, soft hyphen) render as nothing in a file list, so they go.
    # A trailing space or dot is stripped by Windows on checkout, so
    # "experiments " and "experiments." land as experiments/ there.
    text = unicodedata.normalize("NFKC", component)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return text.lower().strip().rstrip(" .")


def _components(path: str) -> tuple[str, ...]:
    # A backslash is a separator on a Windows checkout, so a tracked name
    # like "notes\idea.md" is a notes directory there. Empty parts and "."
    # carry no directory.
    parts = (_clean(part) for part in re.split(r"[/\\]", path))
    return tuple(part for part in parts if part and part != ".")


_RESEARCH_PARTS = tuple(tuple(d.strip("/").split("/")) for d in RESEARCH_DIRS)
_DESIGN_NOTES_PARTS = tuple(DESIGN_NOTES_DIR.strip("/").split("/"))


def misplaced(paths: list[str]) -> list[str]:
    bad = []
    for path in paths:
        # Git paths are case sensitive, so Experiments/ is a new directory
        # that the exact lowercase prefixes would miss. A symlink or a
        # submodule named experiments is listed with no trailing slash, and
        # the part match below covers that bare name as well. Cleaning each
        # part also catches the same name with a trailing space or dot, an
        # invisible character, fullwidth letters, or a backslash separator.
        parts = _components(path)
        if any(parts[: len(d)] == d for d in _RESEARCH_PARTS):
            bad.append(path)
        elif parts[: len(_DESIGN_NOTES_PARTS)] == _DESIGN_NOTES_PARTS and (
            path not in KEPT_DESIGN_NOTES
        ):
            bad.append(path)
    return sorted(bad)


def main() -> int:
    bad = misplaced(tracked_files())
    if not bad:
        print("lane check: no research records tracked in weft")
        return 0
    print(
        f"lane check: {len(bad)} file(s) belong in weft-loom ({LOOM}), not here:",
        file=sys.stderr,
    )
    for path in bad[:50]:
        print(f"  {path}", file=sys.stderr)
    if len(bad) > 50:
        print(f"  ... and {len(bad) - 50} more", file=sys.stderr)
    print(
        "Experiment records go to weft-loom experiments/, audits to audit/, design "
        "notes to notes/. See CONTRIBUTING.md, 'Where things live'.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
