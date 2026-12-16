#!/usr/bin/env python3
"""Boundary tests for read_host_hardware_metrics (#344)."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from weft.runtime.telemetry.host_metrics import read_host_hardware_metrics

HM = "weft.runtime.telemetry.host_metrics"


def _meminfo_result(content: str) -> dict:
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", suffix="_meminfo"
    ) as tmp:
        tmp.write(content)
        tmp.flush()
        return read_host_hardware_metrics(
            platform_override="linux", proc_meminfo_path=tmp.name
        )


def _darwin_result(ncpu: str, mem_bytes: str, load: str) -> dict:
    outputs = iter([ncpu, mem_bytes, load])
    with patch(f"{HM}.os.path.exists", return_value=True), patch(
        f"{HM}.subprocess.check_output",
        side_effect=lambda *a, **k: next(outputs),
    ):
        return read_host_hardware_metrics(platform_override="darwin")


class TestHostMetricsArguments(unittest.TestCase):
    def test_bad_arguments_raise_value_error_naming_the_argument(self) -> None:
        cases = [
            ({"force_unavailable": "false"}, "force_unavailable"),
            ({"force_unavailable": 1}, "force_unavailable"),
            ({"force_unavailable": None}, "force_unavailable"),
            ({"platform_override": 123}, "platform_override"),
            ({"platform_override": b"linux"}, "platform_override"),
            ({"platform_override": ""}, "platform_override"),
            (
                {"platform_override": "linux", "proc_meminfo_path": None},
                "proc_meminfo_path",
            ),
            (
                {"platform_override": "linux", "proc_meminfo_path": 123},
                "proc_meminfo_path",
            ),
            (
                {"platform_override": "linux", "proc_meminfo_path": ""},
                "proc_meminfo_path",
            ),
        ]
        for kwargs, name in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaisesRegex(ValueError, name):
                    read_host_hardware_metrics(**kwargs)

    def test_path_like_meminfo_path_still_works(self) -> None:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", suffix="_meminfo"
        ) as tmp:
            tmp.write("MemTotal:       32768000 kB\n")
            tmp.flush()
            res = read_host_hardware_metrics(
                platform_override="linux", proc_meminfo_path=Path(tmp.name)
            )
        self.assertEqual(res["source"], "linux-procfs")
        self.assertEqual(res["mem_gb"], 31.25)


class TestHostMetricsMeminfoForm(unittest.TestCase):
    def test_memtotal_must_be_exactly_digits_and_kb(self) -> None:
        for content in (
            "MemTotal: 1_000_000 kB\n",
            "MemTotal: +16384000 kB\n",
            "MemTotal: 16384000 kB extra\n",
            "MemTotal:16384000 kB\n",
        ):
            with self.subTest(content=content):
                res = _meminfo_result(content)
                self.assertEqual(res["source"], "unavailable")
                self.assertIsNone(res["mem_gb"])

    def test_measured_source_never_reports_zero_gb(self) -> None:
        res = _meminfo_result("MemTotal: 1 kB\n")
        self.assertEqual(res["source"], "unavailable")
        self.assertIsNone(res["mem_gb"])

        res = _darwin_result("8", "1024", "{ 1.00 0.50 0.25 }")
        self.assertEqual(res["source"], "unavailable")
        self.assertIsNone(res["mem_gb"])


class TestHostMetricsDarwinLoadForm(unittest.TestCase):
    def test_load_braces_must_match(self) -> None:
        for load in ("{1.50 1.00 0.50", "1.50 1.00 0.50}"):
            with self.subTest(load=load):
                res = _darwin_result("8", "17179869184", load)
                self.assertEqual(res["source"], "unavailable")
                self.assertIsNone(res["load_1m"])

    def test_load_with_both_braces_or_neither_still_works(self) -> None:
        for load in ("{ 1.50 1.00 0.50 }", "1.50 1.00 0.50"):
            with self.subTest(load=load):
                res = _darwin_result("8", "17179869184", load)
                self.assertEqual(res["source"], "darwin-sysctl")
                self.assertEqual(res["load_1m"], 1.5)
                self.assertEqual(res["mem_gb"], 16.0)


if __name__ == "__main__":
    unittest.main()
