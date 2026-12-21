#!/usr/bin/env python3
"""Fail when a tracked test file is not run by any workflow.

A test file that no workflow runs merges green when it breaks. This check
lists tracked test files (`test_*.py`, `test_*.mjs`, `*.test.mjs`,
`test_*.sh`) and matches each one against the commands in
`.github/workflows/*.yml`. Three command forms count as running a file:

- the exact path appears in a workflow command line;
- `unittest discover -s DIR -p PATTERN` collects it: same directory, or a
  subdirectory reached through `__init__.py` packages only, because
  discovery does not recurse into plain directories;
- `node --test GLOB` matches it at the same depth (or any depth for `**`).

Comment lines do not count. C tests and check scripts not named `test_*`
are outside this rule.

Exit status: 0 when every test file is run, 1 when one is not.
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEST_PATTERNS = ("test_*.py", "test_*.mjs", "*.test.mjs", "test_*.sh")
DISCOVER_RE = re.compile(r"unittest\s+discover\b([^\n]*)")
NODE_TEST_RE = re.compile(r"node\s+--test\b([^\n]*)")


def tracked_files(root: Path = ROOT) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
    ).stdout
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def is_test_file(path: str) -> bool:
    base = posixpath.basename(path)
    return any(fnmatch.fnmatchcase(base, pattern) for pattern in TEST_PATTERNS)


def command_lines(workflow_texts: list[str]) -> str:
    lines = []
    for text in workflow_texts:
        for line in text.splitlines():
            if line.lstrip().startswith("#"):
                continue
            lines.append(line)
    return "\n".join(lines)


def _tokens(tail: str) -> list[str]:
    tail = re.split(r"&&|\|\||;|\|", tail, maxsplit=1)[0]
    try:
        return shlex.split(tail)
    except ValueError:
        return tail.split()


def discover_rules(text: str) -> list[tuple[str, str]]:
    """(start directory, pattern) for each unittest discover command."""
    rules = []
    for match in DISCOVER_RE.finditer(text):
        tokens = _tokens(match.group(1))
        start, pattern = ".", "test*.py"
        i = 0
        while i < len(tokens):
            token = tokens[i]
            if token in ("-s", "--start-directory") and i + 1 < len(tokens):
                start, i = tokens[i + 1], i + 2
            elif token.startswith("--start-directory="):
                start, i = token.split("=", 1)[1], i + 1
            elif token in ("-p", "--pattern") and i + 1 < len(tokens):
                pattern, i = tokens[i + 1], i + 2
            elif token.startswith("--pattern="):
                pattern, i = token.split("=", 1)[1], i + 1
            else:
                i += 1
        start = posixpath.normpath(start)
        rules.append(("" if start == "." else start, pattern))
    return rules


def node_globs(text: str) -> list[str]:
    globs = []
    for match in NODE_TEST_RE.finditer(text):
        for token in _tokens(match.group(1)):
            if not token.startswith("-"):
                globs.append(token)
    return globs


def _discover_covers(path: str, start: str, pattern: str, packages: set[str]) -> bool:
    if not fnmatch.fnmatchcase(posixpath.basename(path), pattern):
        return False
    directory = posixpath.dirname(path)
    if directory == start:
        return True
    prefix = start + "/" if start else ""
    if not directory.startswith(prefix):
        return False
    # Discovery recurses only into packages. Every directory from the first
    # one below the start down to the file's directory needs __init__.py.
    parts = directory[len(prefix) :].split("/")
    walked = start
    for part in parts:
        walked = f"{walked}/{part}" if walked else part
        if walked not in packages:
            return False
    return True


def uncovered(paths: list[str], workflow_texts: list[str]) -> list[str]:
    text = command_lines(workflow_texts)
    rules = discover_rules(text)
    globs = node_globs(text)
    packages = {
        posixpath.dirname(p) for p in paths if posixpath.basename(p) == "__init__.py"
    }
    missing = []
    for path in sorted(p for p in paths if is_test_file(p)):
        if path in text:
            continue
        if any(_discover_covers(path, start, pattern, packages) for start, pattern in rules):
            continue
        if any(
            fnmatch.fnmatchcase(path, glob)
            and ("**" in glob or glob.count("/") == path.count("/"))
            for glob in globs
        ):
            continue
        missing.append(path)
    return missing


def main() -> int:
    paths = tracked_files()
    workflows = [
        p
        for p in paths
        if p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml"))
    ]
    texts = [(ROOT / p).read_text(encoding="utf-8") for p in workflows]
    tests = [p for p in paths if is_test_file(p)]
    missing = uncovered(paths, texts)
    if not missing:
        print(f"test coverage check: all {len(tests)} test files run in a workflow")
        return 0
    print(
        f"test coverage check: {len(missing)} of {len(tests)} test files "
        "are not run by any workflow:",
        file=sys.stderr,
    )
    for path in missing:
        print(f"  {path}", file=sys.stderr)
    print(
        "Add a workflow step that runs each file, or delete the file.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
