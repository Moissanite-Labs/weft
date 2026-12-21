#!/usr/bin/env python3
"""The C conformance runner must refuse malformed vector files (#388).

The runner reads vectors.json with a hand-written parser and a binary
differential stream. Each case here passed with a PASS line before the
fix, or, for the leading-whitespace case, was valid JSON that the
runner read as a binary stream and rejected with no message.
"""

import copy
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class TestCInvariantsRunnerInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
        if cc is None:
            raise unittest.SkipTest("C compiler (cc/clang/gcc) is required")
        cls._tmp = tempfile.TemporaryDirectory()
        cls.bin_path = Path(cls._tmp.name) / "test_invariants_c"
        r = subprocess.run(
            [cc, "-std=c11", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
             "-Werror", str(HERE / "test_invariants_c.c"), "-lm",
             "-o", str(cls.bin_path)],
            capture_output=True, text=True,
        )
        if r.returncode != 0:
            raise AssertionError(f"C compile failed: {r.stderr}")
        cls.vectors = json.loads((HERE / "vectors.json").read_text(encoding="utf-8"))
        cls.raw = json.dumps(cls.vectors)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def run_bytes(self, data: bytes) -> subprocess.CompletedProcess:
        path = Path(self._tmp.name) / "case.bin"
        path.write_bytes(data)
        return subprocess.run([str(self.bin_path), str(path)],
                              capture_output=True, text=True)

    def assert_refused(self, data: bytes) -> None:
        r = self.run_bytes(data)
        self.assertNotEqual(r.returncode, 0, f"runner accepted: {r.stdout}")

    def mutated(self, fn) -> bytes:
        d = copy.deepcopy(self.vectors)
        fn(d)
        return json.dumps(d).encode()

    def test_real_vectors_pass(self) -> None:
        r = self.run_bytes((HERE / "vectors.json").read_bytes())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("total=38", r.stdout)

    def test_leading_whitespace_and_bom_pass(self) -> None:
        for prefix in (b"  \n", b"\xef\xbb\xbf"):
            with self.subTest(prefix=prefix):
                r = self.run_bytes(prefix + self.raw.encode())
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_unicode_escape_in_key_passes(self) -> None:
        raw = self.raw.replace('"budget": 10.0', '"\\u0062udget": 10.0', 1)
        r = self.run_bytes(raw.encode())
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_malformed_json_refused(self) -> None:
        gross = self.vectors["royalty_vectors"][0]["gross_wei"]
        cases = {
            "trailing garbage": self.raw + "\nGARBAGE {{{",
            "missing commas": self.raw.replace('", "', '" "', 3),
            "trailing comma": self.raw[:-1] + ",}",
            "duplicate budget": self.raw.replace(
                '"budget": 10.0', '"budget": 999.0, "budget": 10.0', 1),
            "duplicate expected": self.raw.replace(
                '"expected_accepted": false',
                '"expected_accepted": true, "expected_accepted": false', 1),
            "duplicate section": self.raw[:-1] +
                ', "tension_vectors": [{"expected_accepted": true}]}',
            "plus-signed uint64": self.raw.replace(
                f'"gross_wei": {gross}', f'"gross_wei": +{gross}', 1),
            "leading-zero uint64": self.raw.replace(
                f'"gross_wei": {gross}', f'"gross_wei": 0{gross}', 1),
            "hex budget": self.raw.replace('"budget": 10.0', '"budget": 0xA', 1),
            "dot-lead budget": self.raw.replace(
                '"budget": 10.0', '"budget": .1e2', 1),
            "overflow budget": self.raw.replace(
                '"budget": 10.0', '"budget": 1e999', 1),
            "invalid escape": self.raw.replace(
                '"name": "matching_sizes_large_move"',
                '"name": "bad\\qname"', 1),
        }
        for name, raw in cases.items():
            with self.subTest(case=name):
                self.assert_refused(raw.encode())

    def test_missing_fields_refused(self) -> None:
        cases = {
            "empty royalty vector":
                lambda d: d["royalty_vectors"].append({}),
            "tension defaults only":
                lambda d: d["tension_vectors"].append(
                    {"expected_accepted": True}),
            "weight defaults only":
                lambda d: d["weight_update_vectors"].append(
                    {"expected_distance": "Inf"}),
        }
        for name, fn in cases.items():
            with self.subTest(case=name):
                self.assert_refused(self.mutated(fn))

    def test_uint64_overflow_refused(self) -> None:
        def fn(d):
            v = d["royalty_vectors"][0]
            v["gross_wei"] = 2**64 + 5
            v["expected_upstream_wei"] = 2**64 - 1
            v["expected_weaver_wei"] = 0
            v["upstream_bps"] = 10000
        self.assert_refused(self.mutated(fn))

    def test_differential_stream_refused(self) -> None:
        dist = struct.unpack("<f", struct.pack("<f", 1.1))[0] - 1.0

        def stream(expected_dist, length=1, trailing=b""):
            hdr = struct.pack("<IIfffBBHdfI", 1, length, 120.0, 10.0, 1.0,
                              0, 1 if length else 0, 0, expected_dist,
                              9.0 if length else 10.0, 0)
            body = struct.pack("<ff", 1.0, 1.1) if length else b""
            return struct.pack("<I", 1) + hdr + body + trailing

        good = stream(dist)
        r = self.run_bytes(good)
        self.assertEqual(r.returncode, 0, r.stderr)

        cases = {
            "count zero": struct.pack("<I", 0),
            "count zero with trailing": struct.pack("<I", 0) + b"GARBAGE",
            "nan expected distance": stream(float("nan")),
            "zero length": stream(12345.0, length=0),
            "trailing bytes": good + b"XYZ",
        }
        for name, data in cases.items():
            with self.subTest(case=name):
                self.assert_refused(data)


if __name__ == "__main__":
    unittest.main()
