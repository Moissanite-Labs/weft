#!/usr/bin/env python3
"""Tests for fetch_live_org_repos payload checks (issue #294).

The network is mocked. Each test feeds one response body, or one body per
page, and checks what comes back or what error is raised.
"""

import json
import unittest
from unittest import mock

from weft.runtime.telemetry import harvester


class _Response:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._raw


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


if __name__ == "__main__":
    unittest.main()
