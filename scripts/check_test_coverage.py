#!/usr/bin/env python3
"""Fail when a tracked test file is not run by any workflow.

A test file that no workflow runs merges green when it breaks. This check
lists tracked test files (`test_*.py`, `test_*.mjs`, `*.test.mjs`,
`test_*.sh`) and matches each one against the `run:` commands in
`.github/workflows/*.yml`. Three command forms count as running a file:

- an interpreter command names the exact path, as in
  `python3 scripts/test_a.py`, or the path is the command itself;
- `unittest discover -s DIR -p PATTERN` collects it: same directory, or a
  subdirectory reached through `__init__.py` packages only, because
  discovery does not recurse into plain directories;
- `node --test GLOB` matches it at the same depth (or any depth for `**`).
  A bare `node --test` counts for `*.test.mjs` files, which is what Node
  collects on its own.

Only `run:` commands count. Naming a file in a step name, an `env:` value,
an `echo`, or a comment does not run it, and neither does a longer path
that merely contains it, such as `scripts/test_a.py.bak`. C tests and
check scripts not named `test_*` are outside this rule.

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
INTERPRETERS = re.compile(r"^(python|python3(\.\d+)?|node|bash|sh|zsh|perl|ruby)$")
# node flags whose next token is a value, not a test file or glob.
NODE_VALUE_FLAGS = frozenset(
    {
        "--test-concurrency",
        "--test-isolation",
        "--test-name-pattern",
        "--test-reporter",
        "--test-reporter-destination",
        "--test-shard",
        "--test-timeout",
    }
)
RUN_RE = re.compile(r"^(\s*)(-\s+)?run:\s*(.*)$")
BLOCK_RE = re.compile(r"^(\s*)(-\s+)?[\w-]+:\s*[|>][+-]?\s*(#.*)?$")
BLOCK_VALUE_RE = re.compile(r"^[|>][+-]?\s*(#.*)?$")


def tracked_files(root: Path = ROOT) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, check=True, capture_output=True
    ).stdout
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def is_test_file(path: str) -> bool:
    base = posixpath.basename(path)
    return any(fnmatch.fnmatchcase(base, pattern) for pattern in TEST_PATTERNS)


def run_commands(workflow_texts: list[str]) -> list[str]:
    """The shell commands in `run:` steps, one string per command line.

    A `run: |` block contributes its lines. A block under any other key,
    such as a `script:` input, contributes nothing. Lines joined with a
    trailing backslash come back as one command.
    """
    commands = []
    for text in workflow_texts:
        block_indent = None
        block_is_run = False
        for line in text.splitlines():
            if block_indent is not None:
                if not line.strip():
                    continue
                indent = len(line) - len(line.lstrip())
                if indent > block_indent:
                    if block_is_run:
                        commands.append(line.strip())
                    continue
                block_indent = None
            match = RUN_RE.match(line)
            if match:
                key_indent = len(match.group(1)) + (2 if match.group(2) else 0)
                rest = match.group(3).strip()
                if BLOCK_VALUE_RE.match(rest):
                    block_indent, block_is_run = key_indent, True
                elif rest:
                    if len(rest) > 1 and rest[0] == rest[-1] and rest[0] in "'\"":
                        rest = rest[1:-1].replace("''", "'")
                    commands.append(rest)
                continue
            match = BLOCK_RE.match(line)
            if match:
                block_indent = len(match.group(1)) + (2 if match.group(2) else 0)
                block_is_run = False
    joined = []
    for command in commands:
        if joined and joined[-1].endswith("\\") and not joined[-1].endswith("\\\\"):
            joined[-1] = joined[-1][:-1].rstrip() + " " + command
        else:
            joined.append(command)
    return joined


def _strip_comment(command: str) -> str:
    quote = None
    for i, char in enumerate(command):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#" and (i == 0 or command[i - 1] in " \t"):
            return command[:i].rstrip()
    return command


def _segments(command: str) -> list[str]:
    """Split a shell command on &&, ||, ;, | and & outside quotes."""
    parts, current, quote, i = [], [], None, 0
    while i < len(command):
        char = command[i]
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            i += 1
        elif char in "'\"":
            quote = char
            current.append(char)
            i += 1
        elif command.startswith(("&&", "||"), i):
            parts.append("".join(current))
            current, i = [], i + 2
        elif char in ";|&\n":
            parts.append("".join(current))
            current, i = [], i + 1
        else:
            current.append(char)
            i += 1
    parts.append("".join(current))
    return [part.strip().lstrip("(").strip() for part in parts if part.strip()]


def _tokens(segment: str) -> list[str]:
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()
    while tokens and (
        re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[0])
        or tokens[0] in ("sudo", "command", "exec", "env")
    ):
        tokens = tokens[1:]
    return tokens


def command_tokens(workflow_texts: list[str]) -> list[list[str]]:
    """Token lists for each shell segment in each `run:` command.

    A `bash -c '...'` segment also contributes the segments inside it.
    """
    found = []
    queue = run_commands(workflow_texts)
    while queue:
        command = queue.pop(0)
        for segment in _segments(_strip_comment(command)):
            tokens = _tokens(segment)
            if not tokens:
                continue
            found.append(tokens)
            if posixpath.basename(tokens[0]) in ("bash", "sh", "zsh") and "-c" in tokens:
                index = tokens.index("-c")
                if index + 1 < len(tokens):
                    queue.append(tokens[index + 1])
    return found


def discover_rules(segments: list[list[str]]) -> list[tuple[str, str]]:
    """(start directory, pattern) for each unittest discover command."""
    rules = []
    for tokens in segments:
        head = posixpath.basename(tokens[0])
        if INTERPRETERS.match(head) and tokens[1:3] == ["-m", "unittest"]:
            args = tokens[3:]
        elif head == "unittest":
            args = tokens[1:]
        else:
            continue
        if not args or args[0] != "discover":
            continue
        start, pattern = ".", "test*.py"
        i = 1
        while i < len(args):
            token = args[i]
            if token in ("-s", "--start-directory") and i + 1 < len(args):
                start, i = args[i + 1], i + 2
            elif token.startswith("--start-directory="):
                start, i = token.split("=", 1)[1], i + 1
            elif token in ("-p", "--pattern") and i + 1 < len(args):
                pattern, i = args[i + 1], i + 2
            elif token.startswith("--pattern="):
                pattern, i = token.split("=", 1)[1], i + 1
            else:
                i += 1
        start = posixpath.normpath(start)
        rules.append(("" if start == "." else start, pattern))
    return rules


def node_globs(segments: list[list[str]]) -> list[str]:
    globs = []
    for tokens in segments:
        if posixpath.basename(tokens[0]) != "node" or "--test" not in tokens:
            continue
        found, i = [], tokens.index("--test") + 1
        while i < len(tokens):
            token = tokens[i]
            if token == "--":
                found.extend(tokens[i + 1 :])
                break
            if token in NODE_VALUE_FLAGS:
                i += 2
                continue
            if not token.startswith("-"):
                found.append(token)
            i += 1
        globs.extend(found or ["**/*.test.mjs"])
    return globs


def _invokes(path: str, tokens: list[str]) -> bool:
    if tokens[0] in (path, "./" + path):
        return True
    head = posixpath.basename(tokens[0])
    if not INTERPRETERS.match(head) or "-m" in tokens:
        return False
    # Under node --test a path token can be a flag value, such as a
    # --test-name-pattern. The node glob rule decides those segments.
    if head == "node" and "--test" in tokens:
        return False
    return path in tokens[1:] or "./" + path in tokens[1:]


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
    segments = command_tokens(workflow_texts)
    rules = discover_rules(segments)
    globs = node_globs(segments)
    packages = {
        posixpath.dirname(p) for p in paths if posixpath.basename(p) == "__init__.py"
    }
    missing = []
    for path in sorted(p for p in paths if is_test_file(p)):
        if any(_invokes(path, tokens) for tokens in segments):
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
    # GitHub runs only the workflow files directly in .github/workflows/.
    workflows = [
        p
        for p in paths
        if posixpath.dirname(p) == ".github/workflows"
        and p.endswith((".yml", ".yaml"))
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
