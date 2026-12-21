#!/usr/bin/env python3
"""Tests for the Aywa one-shot telemetry daemon (issues #78, #296)."""

from __future__ import annotations

import contextlib
import io
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import weft_daemon  # noqa: E402
from weft_daemon import MAX_RELATIVE_CLOCK_SECONDS, build_unified_64b_frame, main  # noqa: E402


class TestWeftDaemonElapsedSeconds(unittest.TestCase):
    def test_elapsed_seconds_is_written_to_slot_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = build_unified_64b_frame(tmp, elapsed_seconds=12.5)
        self.assertEqual(res["shm_frame_64b_head"][2], 12.5)

    def test_out_of_range_elapsed_seconds_raises(self) -> None:
        for bad in (-1.0, MAX_RELATIVE_CLOCK_SECONDS + 10.0, float("nan"), float("inf")):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    build_unified_64b_frame(elapsed_seconds=bad)

    def test_default_elapsed_seconds_measures_the_call_not_import(self) -> None:
        # The clock reads 100.0 at the call start and 100.25 after the
        # harvest, whatever the import time was. Slot 2 gets the call
        # interval, 0.25, with no idle time from before the call (#433).
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            weft_daemon.time, "monotonic", side_effect=[100.0, 100.25]
        ):
            res = build_unified_64b_frame(tmp)
        self.assertEqual(res["shm_frame_64b_head"][2], 0.25)

    def test_zero_elapsed_seconds_static_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = build_unified_64b_frame(tmp, elapsed_seconds=0.0)
        self.assertEqual(res["shm_frame_64b_head"][2], 0.0)

    def test_non_real_elapsed_seconds_raises_and_writes_nothing(self) -> None:
        for bad in (True, False, "12.5", " 12.5 ", b"12", 10**400):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "out")
                with self.assertRaises(ValueError):
                    build_unified_64b_frame(out, elapsed_seconds=bad)
                self.assertFalse(os.path.exists(out))

    def test_out_of_range_elapsed_seconds_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            with self.assertRaises(ValueError):
                build_unified_64b_frame(out, elapsed_seconds=-1.0)
            self.assertFalse(os.path.exists(out))

    def test_integer_elapsed_seconds_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = build_unified_64b_frame(tmp, elapsed_seconds=12)
        self.assertEqual(res["shm_frame_64b_head"][2], 12.0)

    def test_non_bool_live_github_raises_and_writes_nothing(self) -> None:
        for bad in ("false", "no", "true", 0, 1, None):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                out = os.path.join(tmp, "out")
                with self.assertRaises(ValueError):
                    build_unified_64b_frame(out, live_github=bad, elapsed_seconds=1.0)
                self.assertFalse(os.path.exists(out))

    def test_bad_out_dir_raises_value_error(self) -> None:
        for bad in (123, b"/tmp/out", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    build_unified_64b_frame(bad, elapsed_seconds=1.0)

    def test_path_out_dir_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = build_unified_64b_frame(pathlib.Path(tmp), elapsed_seconds=1.0)
            self.assertTrue(os.path.exists(os.path.join(tmp, "moissanite_telemetry.bin")))
        self.assertEqual(res["status"], "PASS")


class TestWeftDaemonCommandLine(unittest.TestCase):
    def test_help_prints_help(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("--self-test", out.getvalue())

    def test_unknown_argument_exits_without_running(self) -> None:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            main(["--bogus"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("unrecognized arguments", err.getvalue())

    def test_self_test_still_runs(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(["--self-test"]), 0)
        self.assertIn('"status": "PASS"', out.getvalue())


if __name__ == "__main__":
    unittest.main()
