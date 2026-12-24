#!/usr/bin/env python3
"""Tests for fetch_live_org_repos payload checks (issue #294).

The network is mocked. Each test feeds one response body, or one body per
page, and checks what comes back or what error is raised.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from weft.runtime.telemetry import harvester


class _Response:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        if size is None or size < 0:
            return self._raw
        return self._raw[:size]


def _fetch(pages, org="Moissanite-Labs"):
    """Run fetch_live_org_repos against mocked pages. Returns (nodes, urls)."""
    if not isinstance(pages, list) or not pages or not isinstance(pages[0], list):
        pages = [pages]
    urls = []
    queue = list(pages)

    def fake_urlopen(req, timeout=None):
        urls.append(req.full_url)
        return _Response(queue.pop(0) if queue else [])

    with mock.patch.object(harvester.urllib.request, "urlopen", fake_urlopen):
        nodes = harvester.fetch_live_org_repos(org=org)
    return nodes, urls


class TestFetchLiveOrgRepos(unittest.TestCase):
    def test_valid_payload_unchanged(self):
        nodes, urls = _fetch(
            [{"name": "a", "open_issues_count": 2, "size": 80, "description": "d"}]
        )
        self.assertEqual(
            nodes,
            [
                {
                    "name": "a",
                    "role": "d",
                    "commits": 10,
                    "prs": 1,
                    "issues": 2,
                    "layer": "substrate",
                    "tension": 0.17,
                }
            ],
        )
        self.assertEqual(
            urls,
            [
                "https://api.github.com/orgs/Moissanite-Labs/repos"
                "?per_page=100&sort=updated&page=1"
            ],
        )

    def test_missing_fields_keep_defaults(self):
        nodes, _ = _fetch([{"name": "a"}])
        self.assertEqual(nodes[0]["issues"], 0)
        self.assertEqual(nodes[0]["role"], "Moissanite-Labs repository")

    def test_null_description_keeps_default_role(self):
        nodes, _ = _fetch([{"name": "a", "description": None}])
        self.assertEqual(nodes[0]["role"], "Moissanite-Labs repository")

    def test_malformed_payloads_raise_value_error(self):
        bad_payloads = [
            {"message": "Not Found"},
            ["just-a-string"],
            [{"name": "a", "open_issues_count": None}],
            [{"name": "a", "open_issues_count": "7"}],
            [{"name": "a", "size": "80"}],
            [{"name": "a", "open_issues_count": True}],
            [{"name": "a", "size": True}],
            [{"name": "a", "open_issues_count": 3.9}],
            [{"name": "a", "open_issues_count": -50}],
            [{"name": "a", "size": -5}],
            [{"name": 123}],
            [{"name": ""}],
            [{"name": "  "}],
            [{"open_issues_count": 1}],
            [{"name": "a", "description": ["x"]}],
            [{"name": "a"}, {"name": "a"}],
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    _fetch(payload)

    def test_repository_name_must_match_github_form(self):
        for name in [" foo ", "a/b", "a\nb", ".", "..", "x" * 101, "caf\u00e9"]:
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "name"):
                    _fetch([{"name": name}])
        for name in ["a", "weft-eido", "a.b_c-d", "x" * 100]:
            with self.subTest(name=name):
                nodes, _ = _fetch([{"name": name}])
                self.assertEqual(nodes[0]["name"], name)

    def test_oversized_page_raises_before_parsing(self):
        payload = [{"name": "a", "description": "x" * 200}]
        with mock.patch.object(harvester, "_MAX_PAGE_BYTES", 64):
            with self.assertRaisesRegex(ValueError, "bytes"):
                _fetch(payload)

    def test_second_page_is_fetched(self):
        page1 = [{"name": f"r{i}", "open_issues_count": 0} for i in range(100)]
        page2 = [{"name": "r100", "open_issues_count": 1}]
        nodes, urls = _fetch([page1, page2])
        self.assertEqual(len(nodes), 101)
        self.assertEqual(nodes[-1]["name"], "r100")
        self.assertEqual(len(urls), 2)
        self.assertTrue(urls[1].endswith("&page=2"))

    def test_org_must_be_a_login_name(self):
        for org in [
            "../../user/repos?per_page=1#",
            "Moissanite-Labs/repos",
            "-leading",
            "trailing-",
            "double--hyphen",
            "",
            "has space",
            "x" * 40,
            None,
            123,
        ]:
            with self.subTest(org=org):
                with self.assertRaises(ValueError):
                    _fetch([], org=org)


_LIVE_NODE = {
    "name": "x",
    "role": "r",
    "commits": 1,
    "prs": 1,
    "issues": 0,
    "layer": "substrate",
    "tension": 0.1,
}


class TestHarvestArguments(unittest.TestCase):
    """Argument checks for harvest_moissanite_telemetry and main (#346)."""

    def _harvest(self, env=None, **kwargs):
        calls = []

        def fake_fetch(*args, **fetch_kwargs):
            calls.append((args, fetch_kwargs))
            return [dict(_LIVE_NODE)]

        with mock.patch.object(harvester, "fetch_live_org_repos", fake_fetch):
            with mock.patch.dict(os.environ, env or {}, clear=False):
                if env is None:
                    os.environ.pop("WEFT_GITHUB_LIVE", None)
                payload = harvester.harvest_moissanite_telemetry(**kwargs)
        return payload, calls

    def test_live_must_be_bool_or_none(self):
        for live in ["false", "0", "yes", 1, 0, 1.0, [], [1]]:
            with self.subTest(live=live):
                with self.assertRaisesRegex(ValueError, "live"):
                    self._harvest(live=live)

    def test_live_bool_still_decides(self):
        payload, calls = self._harvest(live=True)
        self.assertEqual(payload["source"], "github-api")
        self.assertEqual(len(calls), 1)
        payload, calls = self._harvest(live=False)
        self.assertEqual(payload["source"], "fixture")
        self.assertEqual(calls, [])

    def test_env_value_matched_without_case(self):
        for value in ["1", "true", "TRUE", "True", "yes", "YES", " true "]:
            with self.subTest(value=value):
                payload, calls = self._harvest(env={"WEFT_GITHUB_LIVE": value})
                self.assertEqual(payload["source"], "github-api")
                self.assertEqual(len(calls), 1)
        for value in ["0", "false", "on", ""]:
            with self.subTest(value=value):
                payload, calls = self._harvest(env={"WEFT_GITHUB_LIVE": value})
                self.assertEqual(payload["source"], "fixture")
                self.assertEqual(calls, [])

    def test_main_reads_env_when_flag_absent(self):
        calls = []

        def fake_fetch(*args, **kwargs):
            calls.append(1)
            return [dict(_LIVE_NODE)]

        for argv, env, source in [
            (["harvester.py"], {"WEFT_GITHUB_LIVE": "1"}, "github-api"),
            (["harvester.py"], {}, "fixture"),
            (["harvester.py", "--live"], {}, "github-api"),
        ]:
            with self.subTest(argv=argv, env=env):
                calls.clear()
                out = io.StringIO()
                with mock.patch.object(
                    harvester, "fetch_live_org_repos", fake_fetch
                ), mock.patch.dict(os.environ, env, clear=False), mock.patch.object(
                    sys, "argv", argv
                ):
                    if not env:
                        os.environ.pop("WEFT_GITHUB_LIVE", None)
                    with contextlib.redirect_stdout(out):
                        self.assertEqual(harvester.main(), 0)
                self.assertEqual(json.loads(out.getvalue())["source"], source)
                self.assertEqual(len(calls), 1 if source == "github-api" else 0)

    def test_out_dir_checked_before_fetch(self):
        for out_dir in [123, 1.5, ["x"], "", b"/tmp/x"]:
            with self.subTest(out_dir=out_dir):
                with self.assertRaisesRegex(ValueError, "out_dir"):
                    self._harvest(out_dir=out_dir, live=True)

    def test_out_dir_file_refused_before_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "afile"
            target.write_text("x", encoding="utf-8")
            with mock.patch.object(harvester, "fetch_live_org_repos") as fetch:
                with self.assertRaisesRegex(ValueError, "out_dir"):
                    harvester.harvest_moissanite_telemetry(
                        str(target), live=True
                    )
            fetch.assert_not_called()

    def test_output_target_directory_refused_before_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "telemetry.jsonl").mkdir()
            with mock.patch.object(harvester, "fetch_live_org_repos") as fetch:
                with self.assertRaisesRegex(ValueError, "telemetry.jsonl"):
                    harvester.harvest_moissanite_telemetry(tmp, live=True)
            fetch.assert_not_called()
            self.assertFalse((Path(tmp) / "moissanite_telemetry.json").exists())
            self.assertFalse((Path(tmp) / "moissanite_telemetry.bin").exists())

    def test_failed_rename_leaves_previous_set_and_no_temps(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._harvest(out_dir=tmp, live=False)
            before = {
                name: (Path(tmp) / name).read_bytes()
                for name in (
                    "moissanite_telemetry.json",
                    "moissanite_telemetry.bin",
                    "telemetry.jsonl",
                )
            }
            with mock.patch("os.replace", side_effect=OSError("rename failed")):
                with self.assertRaises(OSError):
                    harvester.harvest_moissanite_telemetry(tmp, live=False)
            for name, content in before.items():
                self.assertEqual((Path(tmp) / name).read_bytes(), content)
            self.assertEqual(sorted(os.listdir(tmp)), sorted(before))

    def test_out_dir_path_writes_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload, _ = self._harvest(out_dir=Path(tmp), live=False)
            self.assertEqual(payload["source"], "fixture")
            for name in (
                "moissanite_telemetry.json",
                "moissanite_telemetry.bin",
                "telemetry.jsonl",
            ):
                self.assertTrue((Path(tmp) / name).is_file(), name)


class TestFetchArguments(unittest.TestCase):
    """Timeout, org, and count checks in fetch_live_org_repos (#346)."""

    def test_timeout_must_be_finite_and_above_zero(self):
        for timeout in [None, "10", 0, -1, float("nan"), float("inf"), True]:
            with self.subTest(timeout=timeout):
                with mock.patch.object(
                    harvester.urllib.request, "urlopen"
                ) as urlopen:
                    with self.assertRaisesRegex(ValueError, "timeout"):
                        harvester.fetch_live_org_repos(timeout=timeout)
                urlopen.assert_not_called()

    def test_valid_timeout_reaches_urlopen(self):
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen["timeout"] = timeout
            return _Response([])

        with mock.patch.object(harvester.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(harvester.fetch_live_org_repos(timeout=3), [])
        self.assertEqual(seen["timeout"], 3)

    def test_org_trailing_newline_rejected(self):
        with self.assertRaisesRegex(ValueError, "org"):
            _fetch([], org="abc\n")

    def test_huge_issue_count_caps_tension(self):
        nodes, _ = _fetch(
            [{"name": "a", "open_issues_count": 10**400, "size": 10}]
        )
        self.assertEqual(nodes[0]["tension"], 0.84)
        self.assertEqual(nodes[0]["issues"], 10**400)


if __name__ == "__main__":
    unittest.main()
