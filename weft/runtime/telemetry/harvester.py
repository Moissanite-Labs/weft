#!/usr/bin/env python3
"""
Moissanite-Labs Organization Telemetry Harvester (Codebase C6 — Interfaces I1, I2)
==================================================================================
Fixes Issue #15:
  1. Never publishes `suspended_accounts` or named personal logins in any output
     JSON or public site data.
  2. Explicitly labels offline snapshot data with `"source": "fixture"`.
  3. Supports `--live` (or `live=True` / `WEFT_GITHUB_LIVE=1`) to fetch live
     repository metadata from the GitHub REST API (`https://api.github.com/orgs/Moissanite-Labs/repos`),
     marking the resulting payload `"source": "github-api"`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import tempfile
import time
import urllib.request
from typing import Any, Dict, List, Optional

from .frame64 import compute_gini, encode_frame_64b_bytes, pack_uniform_frame_64b
from .sym2p_codec import encode_sym2p_line

FIXTURE_CAPTURED_AT_UNIX_S: int = 1762560000

MOISSANITE_REPOS_FIXTURE: List[Dict[str, Any]] = [
    {"name": "fixture-node-01", "role": "Synthetic governance-plane sample", "commits": 14, "prs": 3, "issues": 5, "layer": "governance", "tension": 0.18},
    {"name": "fixture-node-02", "role": "Synthetic interface-plane sample", "commits": 42, "prs": 8, "issues": 4, "layer": "interface",  "tension": 0.24},
    {"name": "fixture-node-03", "role": "Synthetic typography-plane sample", "commits": 31, "prs": 6, "issues": 2, "layer": "interface",  "tension": 0.19},
    {"name": "fixture-node-04", "role": "Synthetic substrate-plane sample", "commits": 27, "prs": 5, "issues": 3, "layer": "substrate",  "tension": 0.32},
    {"name": "fixture-node-05", "role": "Synthetic cognition-plane sample", "commits": 19, "prs": 4, "issues": 2, "layer": "cognition",  "tension": 0.21},
    {"name": "fixture-node-06", "role": "Synthetic debate-engine sample", "commits": 16, "prs": 3, "issues": 1, "layer": "cognition",  "tension": 0.17},
    {"name": "fixture-node-07", "role": "Synthetic diagnostic-loop sample", "commits": 22, "prs": 4, "issues": 3, "layer": "substrate",  "tension": 0.28},
    {"name": "fixture-node-08", "role": "Synthetic perception-plane sample", "commits": 15, "prs": 2, "issues": 1, "layer": "interface",  "tension": 0.15},
    {"name": "fixture-node-09", "role": "Synthetic ledger-plane sample", "commits": 21, "prs": 4, "issues": 2, "layer": "ledger",     "tension": 0.22},
    {"name": "fixture-node-10", "role": "Synthetic scheduler-plane sample", "commits": 12, "prs": 2, "issues": 1, "layer": "cognition",  "tension": 0.14},
    {"name": "fixture-node-11", "role": "Synthetic index-plane sample", "commits": 18, "prs": 3, "issues": 2, "layer": "cognition",  "tension": 0.20},
    {"name": "fixture-node-12", "role": "Synthetic rewrite-engine sample", "commits": 29, "prs": 6, "issues": 3, "layer": "substrate",  "tension": 0.29},
    {"name": "fixture-node-13", "role": "Synthetic kinematics-plane sample", "commits": 14, "prs": 2, "issues": 1, "layer": "interface",  "tension": 0.16},
    {"name": "fixture-node-14", "role": "Synthetic layout-plane sample", "commits": 11, "prs": 2, "issues": 1, "layer": "interface",  "tension": 0.13},
    {"name": "fixture-node-15", "role": "Synthetic automata-plane sample", "commits": 24, "prs": 5, "issues": 2, "layer": "substrate",  "tension": 0.26},
    {"name": "fixture-node-16", "role": "Synthetic control-plane sample", "commits": 13, "prs": 2, "issues": 1, "layer": "substrate",  "tension": 0.18},
    {"name": "fixture-node-17", "role": "Synthetic shader-plane sample", "commits": 17, "prs": 3, "issues": 2, "layer": "interface",  "tension": 0.21},
    {"name": "fixture-node-18", "role": "Synthetic plasticity-plane sample", "commits": 20, "prs": 4, "issues": 2, "layer": "cognition",  "tension": 0.25},
    {"name": "fixture-node-19", "role": "Synthetic charter-plane sample", "commits": 9,  "prs": 2, "issues": 1, "layer": "ledger",     "tension": 0.12},
]


# GitHub login form: letters, digits, and single hyphens, no leading or
# trailing hyphen, at most 39 characters.
_ORG_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
# GitHub repository name form: letters, digits, ".", "_" and "-", at
# most 100 characters. "." and ".." match the pattern and are refused
# by name below.
_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_PAGE_SIZE = 100
_MAX_PAGES = 100
# One page holds at most 100 repositories. The cap bounds the bytes
# read before the JSON parse, so a broken or hostile response cannot
# grow memory without limit.
_MAX_PAGE_BYTES = 8 * 1024 * 1024
_OUTPUT_FILES = (
    "moissanite_telemetry.json",
    "moissanite_telemetry.bin",
    "telemetry.jsonl",
)


def _count_field(item: Dict[str, Any], field: str, default: int) -> int:
    value = item.get(field, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(
            f"repository {item.get('name')!r}: {field} must be a "
            f"non-negative integer, got {value!r}"
        )
    return value


def fetch_live_org_repos(org: str = "Moissanite-Labs", timeout: float = 10.0) -> List[Dict[str, Any]]:
    """Fetch live repository metadata from the GitHub REST API (#15).

    Raises ValueError when the response does not have the expected shape,
    so a malformed payload never reaches the output labelled github-api.
    The caller in harvest_moissanite_telemetry falls back to the labelled
    fixture on any failure.
    """
    if not isinstance(org, str) or not _ORG_RE.fullmatch(org):
        raise ValueError(f"org must be a GitHub login name, got {org!r}")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not 0 < timeout < math.inf
    ):
        raise ValueError(
            f"timeout must be a finite number above zero, got {timeout!r}"
        )
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "weft-telemetry-harvester/1.0",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    raw_repos: List[Any] = []
    for page in range(1, _MAX_PAGES + 1):
        url = (
            f"https://api.github.com/orgs/{org}/repos"
            f"?per_page={_PAGE_SIZE}&sort=updated&page={page}"
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(_MAX_PAGE_BYTES + 1)
        if len(raw) > _MAX_PAGE_BYTES:
            raise ValueError(
                f"GitHub repos response for {org!r} page {page} is over "
                f"{_MAX_PAGE_BYTES} bytes"
            )
        page_items = json.loads(raw.decode("utf-8"))
        if not isinstance(page_items, list):
            raise ValueError(
                f"GitHub repos response for {org!r} page {page} must be a "
                f"list, got {type(page_items).__name__}"
            )
        raw_repos.extend(page_items)
        if len(page_items) < _PAGE_SIZE:
            break
    else:
        raise ValueError(
            f"GitHub repos response for {org!r} did not end within "
            f"{_MAX_PAGES} pages"
        )

    by_name = {r["name"]: r for r in MOISSANITE_REPOS_FIXTURE}
    nodes: List[Dict[str, Any]] = []
    seen_names = set()
    for item in raw_repos:
        if not isinstance(item, dict):
            raise ValueError(
                f"repository entry must be an object, got {item!r}"
            )
        name = item.get("name")
        if (
            not isinstance(name, str)
            or name in (".", "..")
            or not _REPO_NAME_RE.fullmatch(name)
        ):
            raise ValueError(
                f"repository name must match the GitHub name form, got {name!r}"
            )
        if name in seen_names:
            raise ValueError(f"duplicate repository name in response: {name!r}")
        seen_names.add(name)
        description = item.get("description")
        if description is not None and not isinstance(description, str):
            raise ValueError(
                f"repository {name!r}: description must be a string or "
                f"null, got {description!r}"
            )
        base = by_name.get(name, {})
        open_issues = _count_field(item, "open_issues_count", 0)
        size_kb = max(1, _count_field(item, "size", 10))
        commits_est = int(base.get("commits", max(1, min(100, size_kb // 8))))
        prs_est = int(base.get("prs", max(1, open_issues // 2)))
        # Cap the count before the float math. Tension already reaches
        # the 0.84 ceiling well below the cap, so results do not change
        # and a huge count cannot overflow the conversion.
        tension = round(
            min(0.84, 0.10 + 0.02 * min(open_issues, 1000) + 0.003 * commits_est), 4
        )
        nodes.append(
            {
                "name": name,
                "role": description or base.get("role", "Moissanite-Labs repository"),
                "commits": commits_est,
                "prs": prs_est,
                "issues": open_issues,
                "layer": base.get("layer", "substrate"),
                "tension": tension,
            }
        )
    return nodes


def _check_output_paths(out_dir: str) -> None:
    """Refuse an output path that cannot take the three files.

    Runs before any fetch, so a caller bug fails before network work.
    A target that is a directory is refused here instead of after the
    first files are written.
    """
    if os.path.lexists(out_dir) and not os.path.isdir(out_dir):
        raise ValueError(
            f"out_dir must be a directory or a new path, got {out_dir!r}"
        )
    for name in _OUTPUT_FILES:
        target = os.path.join(out_dir, name)
        if os.path.isdir(target):
            raise ValueError(
                f"out_dir target {target!r} is a directory, not a file"
            )


def _write_output_files(out_dir: str, contents: Dict[str, bytes]) -> None:
    """Write the three output files as one set.

    Each file goes to a temporary file in the same directory first.
    The renames run only after every temporary file is complete, so a
    failed write leaves the previous set untouched. A target that is
    a symlink is replaced itself, not written through.
    """
    os.makedirs(out_dir, exist_ok=True)
    temps: Dict[str, str] = {}
    try:
        for name in _OUTPUT_FILES:
            fd, temp_path = tempfile.mkstemp(
                dir=out_dir, prefix=".telemetry-", suffix=".tmp"
            )
            temps[name] = temp_path
            with os.fdopen(fd, "wb") as fh:
                fh.write(contents[name])
            target = os.path.join(out_dir, name)
            # A replaced file keeps its mode. A new file takes the
            # directory mode without execute bits, which follows the
            # caller's umask instead of widening access.
            mode = os.stat(out_dir).st_mode & 0o666
            if os.path.exists(target) and not os.path.islink(target):
                mode = os.stat(target).st_mode & 0o777
            os.chmod(temp_path, mode)
        for name in _OUTPUT_FILES:
            os.replace(temps[name], os.path.join(out_dir, name))
            del temps[name]
    finally:
        for temp_path in temps.values():
            try:
                os.unlink(temp_path)
            except OSError:
                pass


def harvest_moissanite_telemetry(
    out_dir: "Optional[str | os.PathLike[str]]" = None,
    *,
    live: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Build the 19-repository telemetry snapshot, 64-byte uniform binary frame,
    and canonical SYM-2P/1.0 packet line.
    """
    # Check both arguments before any fetch, so a caller bug fails fast
    # instead of after network work. A truthy string such as "false"
    # must not decide whether live data is fetched.
    if live is not None and not isinstance(live, bool):
        raise ValueError(f"live must be True, False, or None, got {live!r}")
    if out_dir is not None:
        if isinstance(out_dir, (str, os.PathLike)):
            out_dir = os.fspath(out_dir)
        if not isinstance(out_dir, str) or not out_dir:
            raise ValueError(
                f"out_dir must be None or a non-empty path, got {out_dir!r}"
            )
        _check_output_paths(out_dir)
    if live is None:
        live = os.environ.get("WEFT_GITHUB_LIVE", "").strip().lower() in (
            "1",
            "true",
            "yes",
        )

    source = "fixture"
    repos = [dict(r) for r in MOISSANITE_REPOS_FIXTURE]
    if live:
        try:
            live_repos = fetch_live_org_repos()
            if live_repos:
                repos = live_repos
                source = "github-api"
        except Exception:
            source = "fixture"

    commits = [float(r["commits"]) for r in repos]
    tensions = [float(r["tension"]) for r in repos]
    gini = compute_gini(commits)
    mean_tension = sum(tensions) / max(1, len(tensions))
    active_nodes = float(len(repos))

    barycentric = {
        "rounding": 0.18,
        "density": 0.55,
        "hue": 0.22,
        "contrast": 0.12,
    }
    vel = [float(r["commits"]) / 50.0 for r in repos[:8]]

    captured_unix_s = (
        int(time.time()) if source == "github-api" else FIXTURE_CAPTURED_AT_UNIX_S
    )

    floats_16 = pack_uniform_frame_64b(
        active_nodes=active_nodes,
        org_tension=round(mean_tension, 4),
        system_time=0.0,
        gini_index=round(gini, 4),
        barycentric=barycentric,
        velocities=vel,
    )
    floats_16 = [round(float(x), 4) for x in floats_16]
    binary_frame = encode_frame_64b_bytes(floats_16)

    sym2p_line = encode_sym2p_line(
        role=0x01,
        action_state=0x03,
        sequence=1,
        metrics={
            "active_nodes": int(active_nodes),
            "tension": round(mean_tension, 4),
            "gini": round(gini, 4),
        },
    )

    payload: Dict[str, Any] = {
        "schema": "SYM-2P/1.0",
        "source": source,
        "organization": "Moissanite-Labs",
        "origin_thread": "weft/telemetry-fixture#1",
        "captured_at_unix_s": captured_unix_s,
        "active_nodes": len(repos),
        "org_tension": round(mean_tension, 4),
        "gini_index": round(gini, 4),
        "barycentric_state": barycentric,
        "uniform_frame_64b_floats": floats_16,
        "binary_frame_bytes": len(binary_frame),
        "sym2p_wire_packet": sym2p_line,
        "repositories": repos,
    }

    if out_dir is not None:
        # Serialise before touching the directory, so a payload that
        # cannot be written fails with the previous set untouched.
        _write_output_files(
            out_dir,
            {
                "moissanite_telemetry.json": (
                    json.dumps(payload, indent=2) + "\n"
                ).encode("utf-8"),
                "moissanite_telemetry.bin": binary_frame,
                "telemetry.jsonl": (sym2p_line + "\n").encode("utf-8"),
            },
        )

    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Harvest Moissanite-Labs telemetry (fixture or --live).")
    parser.add_argument("--out-dir", default=None, help="Optional directory to write telemetry files.")
    # default=None keeps "flag absent" apart from "fixture please", so
    # WEFT_GITHUB_LIVE still applies when the flag is not given.
    parser.add_argument("--live", action="store_true", default=None, help="Query live GitHub REST API instead of offline fixture.")
    args = parser.parse_args()
    res = harvest_moissanite_telemetry(args.out_dir, live=args.live)
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
