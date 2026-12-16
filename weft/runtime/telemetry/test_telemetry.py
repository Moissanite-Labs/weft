#!/usr/bin/env python3
"""Unit tests for Codebase C6 (`weft/runtime/telemetry`) covering Issues #13, #15, #16, #31, #78."""

import struct
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from weft.runtime.telemetry import (
    FIXTURE_CAPTURED_AT_UNIX_S,
    compute_gini,
    FRAME64_SLOT_SPECS,
    MAX_RELATIVE_CLOCK_SECONDS,
    decode_frame_64b_bytes,
    encode_frame_64b_bytes,
    encode_sym2p,
    float32_ulp_spacing,
    harvest_moissanite_telemetry,
    pack_uniform_frame_64b,
    parse_sym2p,
    read_host_hardware_metrics,
)


class TestWeftTelemetry(unittest.TestCase):
    def test_host_metrics_unavailable_never_invents_hardware(self) -> None:
        """Issue #16: when sysctl/procfs is unavailable, return source='unavailable' and None fields."""
        res = read_host_hardware_metrics(force_unavailable=True)
        self.assertEqual(res["source"], "unavailable")
        self.assertIsNone(res["ncpu"])
        self.assertIsNone(res["mem_gb"])
        self.assertIsNone(res["load_1m"])
        self.assertIsNone(res["estimated_load_thermal_c"])
        self.assertTrue(res["thermal_is_estimate"])

    def test_host_metrics_linux_procfs_parser(self) -> None:
        """Issue #16: Linux /proc/meminfo path parses real MemTotal without darwin sysctl."""
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix="_meminfo") as tmp:
            tmp.write("MemTotal:       32768000 kB\nMemFree:        16384000 kB\n")
            tmp.flush()
            res = read_host_hardware_metrics(
                platform_override="linux",
                proc_meminfo_path=tmp.name,
            )
            self.assertEqual(res["source"], "linux-procfs")
            self.assertEqual(res["mem_gb"], round(32768000 / (1024**2), 2))
            self.assertGreater(res["ncpu"], 0)
            self.assertTrue(res["thermal_is_estimate"])

    def test_host_metrics_failed_load_probe_never_invents_load(self) -> None:
        """Issue #276: an unreadable or invalid load gives unavailable, not 0.5 or 0.0."""
        hm = "weft.runtime.telemetry.host_metrics"
        for load_str in ("garbage no numbers", "{ -1.00 0.50 0.25 }", "{ 1.00 }"):
            with self.subTest(load_str=load_str):
                outputs = iter(["8", "17179869184", load_str])
                with patch(f"{hm}.os.path.exists", return_value=True), patch(
                    f"{hm}.subprocess.check_output", side_effect=lambda *a, **k: next(outputs)
                ):
                    res = read_host_hardware_metrics(platform_override="darwin")
                self.assertEqual(res["source"], "unavailable")
                self.assertIsNone(res["load_1m"])

        outputs = iter(["8", "17179869184", "{ 2.50 1.00 0.50 }"])
        with patch(f"{hm}.os.path.exists", return_value=True), patch(
            f"{hm}.subprocess.check_output", side_effect=lambda *a, **k: next(outputs)
        ):
            res = read_host_hardware_metrics(platform_override="darwin")
        self.assertEqual(res["source"], "darwin-sysctl")
        self.assertEqual(res["load_1m"], 2.5)
        self.assertEqual(res["mem_gb"], 16.0)

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix="_meminfo") as tmp:
            tmp.write("MemTotal:       32768000 kB\n")
            tmp.flush()
            for load in (OSError("no load"), (-2.0, 0.0, 0.0), (float("nan"), 0.0, 0.0)):
                with self.subTest(load=load):
                    kwargs = (
                        {"side_effect": load} if isinstance(load, OSError) else {"return_value": load}
                    )
                    with patch(f"{hm}.os.getloadavg", **kwargs):
                        res = read_host_hardware_metrics(
                            platform_override="linux", proc_meminfo_path=tmp.name
                        )
                    self.assertEqual(res["source"], "unavailable")
                    self.assertIsNone(res["load_1m"])

        for meminfo in ("MemTotal:       32768 MB\n", "MemTotal:       32768000\n"):
            with self.subTest(meminfo=meminfo):
                with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix="_meminfo") as tmp:
                    tmp.write(meminfo)
                    tmp.flush()
                    res = read_host_hardware_metrics(
                        platform_override="linux", proc_meminfo_path=tmp.name
                    )
                self.assertEqual(res["source"], "unavailable")
                self.assertIsNone(res["mem_gb"])

    def test_harvester_omits_suspended_accounts_and_separates_wall_clock(self) -> None:
        """Issues #15 & #78: omit suspended_accounts, keep slot 2 relative, and store integer wall time outside frame."""
        with tempfile.TemporaryDirectory() as tmp:
            payload = harvest_moissanite_telemetry(tmp, live=False)
            self.assertEqual(payload["source"], "fixture")
            self.assertNotIn("suspended_accounts", payload)
            self.assertEqual(payload["captured_at_unix_s"], FIXTURE_CAPTURED_AT_UNIX_S)
            self.assertIsInstance(payload["captured_at_unix_s"], int)
            self.assertEqual(payload["uniform_frame_64b_floats"][2], 0.0)
            json_text = (Path(tmp) / "moissanite_telemetry.json").read_text(encoding="utf-8")
            self.assertNotIn("suspended_accounts", json_text)
            raw_bin = (Path(tmp) / "moissanite_telemetry.bin").read_bytes()
            self.assertEqual(len(raw_bin), 64)
            decoded = decode_frame_64b_bytes(raw_bin)
            self.assertEqual(decoded[2], 0.0)

    def test_frame64_slot_map_and_relative_clock_resolution(self) -> None:
        """Issue #78: assert documented meaning/offset/resolution of all 16 slots and reject Unix wall time in slot 2."""
        self.assertEqual(len(FRAME64_SLOT_SPECS), 16)
        for idx, spec in enumerate(FRAME64_SLOT_SPECS):
            self.assertEqual(spec["slot"], idx)
            self.assertEqual(spec["offset"], idx * 4)

        # Demonstrate why Unix timestamps cannot live in slot 2: binary32 ULP at 1,762,560,000 is 128.0 s.
        self.assertEqual(float32_ulp_spacing(1762560000.0), 128.0)
        # Across a 24-hour relative session (86,400 s), binary32 spacing is <= 7.8125 ms;
        # at the inclusive 2^23 s endpoint, spacing is 1.0 s.
        self.assertLessEqual(float32_ulp_spacing(86400.0), 0.0078125)
        self.assertEqual(float32_ulp_spacing(MAX_RELATIVE_CLOCK_SECONDS), 1.0)

        for spec in FRAME64_SLOT_SPECS:
            upper = float(spec["domain"].split(",")[1].rstrip(" ]"))
            spacing = float32_ulp_spacing(upper)
            self.assertAlmostEqual(
                spec["max_ulp"],
                spacing,
                delta=0.001 * spacing,
                msg=f"slot {spec['slot']} {spec['name']} max_ulp {spec['max_ulp']!r} != ulp({upper}) {spacing!r}",
            )

        for bad_time in (1762560000.0, MAX_RELATIVE_CLOCK_SECONDS + 1.0, -0.001, float("nan"), float("inf")):
            with self.subTest(bad_time=bad_time):
                with self.assertRaises(ValueError):
                    pack_uniform_frame_64b(
                        active_nodes=19.0,
                        org_tension=0.2,
                        system_time=bad_time,
                        gini_index=0.2,
                        barycentric={"rounding": 0.18, "density": 0.55, "hue": 0.22, "contrast": 0.12},
                        velocities=[0.1] * 8,
                    )

        # Direct raw float array encoding must also enforce slot 2 relative-clock bounds
        with self.assertRaises(ValueError):
            encode_frame_64b_bytes([19.0, 0.2, 1762560000.0] + [0.0] * 13)

        # Pack and encode enforce the same slot 2 domain on the input value.
        # 8388608.4 rounds to the inclusive endpoint in binary32, so a check
        # after rounding would accept it in encode and reject it in pack (#237).
        for bad_time in (MAX_RELATIVE_CLOCK_SECONDS + 0.4, MAX_RELATIVE_CLOCK_SECONDS + 0.5, -0.001):
            with self.subTest(bad_time=bad_time):
                with self.assertRaises(ValueError):
                    encode_frame_64b_bytes([19.0, 0.2, bad_time] + [0.0] * 13)
        endpoint = encode_frame_64b_bytes([19.0, 0.2, MAX_RELATIVE_CLOCK_SECONDS] + [0.0] * 13)
        self.assertEqual(decode_frame_64b_bytes(endpoint)[2], MAX_RELATIVE_CLOCK_SECONDS)

        # Values that overflow IEEE-754 binary32 raise ValueError, not OverflowError.
        with self.assertRaises(ValueError):
            encode_frame_64b_bytes([1e39] + [0.0] * 15)
        with self.assertRaises(ValueError):
            float32_ulp_spacing(1e39)

    def test_compute_gini_large_finite_and_bad_values(self) -> None:
        """Issue #271: scaling must not change the index, and bad values reject."""
        self.assertEqual(compute_gini([]), 0.0)
        self.assertEqual(compute_gini([0, 0]), 0.0)
        self.assertAlmostEqual(compute_gini([1, 2, 3]), 2.0 / 9.0)
        # Negative values still clamp to 0.
        self.assertAlmostEqual(compute_gini([-5, 5]), 0.5)
        # Large finite values used to overflow the sum and return NaN.
        self.assertEqual(compute_gini([1e308, 1e308]), 0.0)
        self.assertAlmostEqual(compute_gini([1e308, 0]), 0.5)
        self.assertAlmostEqual(compute_gini([1e308, 1e308, 0]), 1.0 / 3.0)
        self.assertAlmostEqual(compute_gini([1e-320, 0]), 0.5)
        for bad in (
            [float("inf"), float("inf")],
            [float("nan"), 1],
            [True, 3],
            ["3", 1],
            [10**400, 1],
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    compute_gini(bad)

    def test_frame64_roundtrip_and_sym2p_roundtrip(self) -> None:
        """Interfaces I1 and I2: 64-byte frame and SYM-2P packet round-trip cleanly."""
        floats = pack_uniform_frame_64b(
            active_nodes=19.0,
            org_tension=0.2662,
            system_time=100.25,
            gini_index=0.2655,
            barycentric={"rounding": 0.18, "density": 0.55, "hue": 0.22, "contrast": 0.12},
            velocities=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8],
        )
        raw = encode_frame_64b_bytes(floats)
        self.assertEqual(len(raw), 64)
        decoded = decode_frame_64b_bytes(raw)
        self.assertEqual(len(decoded), 16)
        self.assertAlmostEqual(decoded[0], 19.0, places=4)
        self.assertAlmostEqual(decoded[2], 100.25, places=4)

        line = encode_sym2p(role=0x02, action_state=0x10, sequence=412, metrics={"active_nodes": 19, "tension": -0.25})
        pkt = parse_sym2p(line)
        self.assertTrue(pkt["hash_valid"])
        self.assertEqual(pkt["sequence"], 412)
        self.assertEqual(pkt["role"], 0x02)
        self.assertEqual(pkt["action_state"], 0x10)
        self.assertAlmostEqual(pkt["metrics"]["tension"], -0.25, places=4)

    def test_frame64_rejects_converted_and_non_finite_values(self) -> None:
        """Issue #340: pack, encode, and decode check before converting."""
        base = dict(
            active_nodes=19.0,
            org_tension=0.2,
            system_time=10.0,
            gini_index=0.2,
            barycentric={"rounding": 0.18, "density": 0.55, "hue": 0.22, "contrast": 0.12},
            velocities=[0.1] * 8,
        )
        # Valid forms keep working: missing barycentric keys take
        # defaults, fewer than eight velocities pad with 0.0, and a
        # descriptive-domain value outside its table range still packs.
        frame = pack_uniform_frame_64b(**{**base, "barycentric": {}, "velocities": [0.5]})
        self.assertEqual(frame[4:8], [0.18, 0.55, 0.22, 0.12])
        self.assertEqual(frame[8:], [0.5] + [0.0] * 7)
        self.assertEqual(
            pack_uniform_frame_64b(**{**base, "active_nodes": -5.0})[0], -5.0
        )

        bad_packs = [
            {**base, "active_nodes": float("nan")},
            {**base, "org_tension": float("inf")},
            {**base, "active_nodes": "19"},
            {**base, "system_time": "10"},
            {**base, "active_nodes": True},
            {**base, "system_time": True},
            {**base, "gini_index": None},
            {**base, "barycentric": {"roundng": 0.9}},
            {**base, "barycentric": {"rounding": float("nan")}},
            {**base, "barycentric": [0.18, 0.55]},
            {**base, "velocities": [0.1] * 8 + [999.0]},
            {**base, "velocities": "12345678"},
            {**base, "velocities": ["0.5"] * 8},
            {**base, "velocities": [float("nan")] * 8},
            {**base, "velocities": None},
        ]
        for kwargs in bad_packs:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    pack_uniform_frame_64b(**kwargs)

        for bad in (["1"] * 16, b"\x01" * 16, [True] * 16, None, [0.0] * 15):
            with self.subTest(encode=bad):
                with self.assertRaises(ValueError):
                    encode_frame_64b_bytes(bad)

        nan_blob = struct.pack("<16f", float("nan"), *([0.0] * 15))
        wall_blob = struct.pack("<16f", 0.0, 0.0, 1762560000.0, *([0.0] * 13))
        for bad in (nan_blob, wall_blob, "x" * 64, [0] * 64, b"\x00" * 63):
            with self.subTest(decode=type(bad).__name__):
                with self.assertRaises(ValueError):
                    decode_frame_64b_bytes(bad)
        # A decoded frame always re-encodes to the same bytes.
        raw = encode_frame_64b_bytes(pack_uniform_frame_64b(**base))
        self.assertEqual(encode_frame_64b_bytes(decode_frame_64b_bytes(raw)), raw)
        self.assertEqual(decode_frame_64b_bytes(bytearray(raw)), decode_frame_64b_bytes(raw))

        for bad in ("1", True, None, 10**400):
            with self.subTest(ulp=bad):
                with self.assertRaises(ValueError):
                    float32_ulp_spacing(bad)
        self.assertEqual(float32_ulp_spacing(float("nan")), float("inf"))
        self.assertEqual(float32_ulp_spacing(float("inf")), float("inf"))
        # The largest finite binary32 has a finite spacing: 2**104.
        self.assertEqual(float32_ulp_spacing(3.4028235e38), float(2**104))
        self.assertEqual(float32_ulp_spacing(-3.4028235e38), float(2**104))


if __name__ == "__main__":
    unittest.main()
