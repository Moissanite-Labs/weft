#!/usr/bin/env python3
"""
Weft Sovereign Autonomic Daemon (Aywa 64-Byte Telemetry Bridge)
===============================================================
Delegates host hardware probing and organization harvesting to Codebase C6
(`weft/runtime/telemetry/`) so hardware unavailability is reported honestly (#16),
`suspended_accounts` is never emitted (#15), and slot 2 (`system_time`) carries
the one-shot harvest interval (or an explicit `elapsed_seconds`) rather than
wall-clock or thermal proxies (#78).
"""

from __future__ import annotations

import argparse
import json
import math
import numbers
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from weft.runtime.telemetry.frame64 import (  # noqa: E402
    MAX_RELATIVE_CLOCK_SECONDS,
    encode_frame_64b_bytes,
)
from weft.runtime.telemetry.harvester import harvest_moissanite_telemetry  # noqa: E402
from weft.runtime.telemetry.host_metrics import (  # noqa: E402
    read_darwin_hardware_metrics,
    read_host_hardware_metrics,
)

SHM_BRIDGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "data", "moissanite_telemetry.bin")


def _checked_elapsed_seconds(elapsed_seconds: float | None) -> float | None:
    if elapsed_seconds is None:
        # Resolved after the harvest, so slot 2 still carries the harvest
        # interval. An explicit value is checked here, before any work.
        return None
    elif isinstance(elapsed_seconds, bool) or not isinstance(elapsed_seconds, numbers.Real):
        raise ValueError(
            f"elapsed_seconds ({elapsed_seconds!r}) must be a real number of "
            f"relative seconds in [0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}]"
        )
    else:
        try:
            rel_s = float(elapsed_seconds)
        except OverflowError:
            raise ValueError(
                f"elapsed_seconds ({elapsed_seconds!r}) must be finite relative seconds in "
                f"[0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}]"
            ) from None
    if not math.isfinite(rel_s) or rel_s < 0.0 or rel_s > MAX_RELATIVE_CLOCK_SECONDS:
        raise ValueError(
            f"elapsed_seconds ({rel_s!r}) must be finite relative seconds in "
            f"[0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}]"
        )
    return rel_s


def build_unified_64b_frame(
    out_dir: str | os.PathLike[str] | None = None,
    *,
    live_github: bool = False,
    elapsed_seconds: float | None = None,
) -> Dict[str, Any]:
    # Check every argument before the host probe, the harvest, and any file
    # write, so a rejected call has no side effects (#296).
    rel_s = _checked_elapsed_seconds(elapsed_seconds)
    if not isinstance(live_github, bool):
        raise ValueError(f"live_github ({live_github!r}) must be True or False")
    if out_dir is not None:
        if isinstance(out_dir, bytes) or not isinstance(out_dir, (str, os.PathLike)):
            raise ValueError(f"out_dir ({out_dir!r}) must be a directory path or None")
        out_dir = os.fspath(out_dir)
        if not out_dir:
            raise ValueError("out_dir must not be empty")

    # Slot 2 default is the time spent in this call, measured from here.
    # An import-time epoch would put idle time before the call into the
    # frame and cross the 2^23 s bound in a long-lived importer (#433).
    call_start_monotonic = time.monotonic()
    hw = read_host_hardware_metrics()
    moiss = harvest_moissanite_telemetry(out_dir, live=live_github)

    floats = list(moiss["uniform_frame_64b_floats"])
    blended_tension = round(0.65 * float(moiss["org_tension"]) + 0.35 * float(hw["cpu_strain"] or 0.0), 4)
    floats[1] = blended_tension
    if rel_s is None:
        rel_s = max(0.0, time.monotonic() - call_start_monotonic)
        if rel_s > MAX_RELATIVE_CLOCK_SECONDS:
            raise ValueError(
                f"elapsed_seconds ({rel_s!r}) must be finite relative seconds in "
                f"[0.0, {MAX_RELATIVE_CLOCK_SECONDS:.1f}]"
            )
    floats[2] = round(rel_s, 4)

    packed = encode_frame_64b_bytes(floats)
    if out_dir is not None:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "moissanite_telemetry.bin"), "wb") as fh:
            fh.write(packed)

    return {
        "status": "PASS",
        "hardware": hw,
        "moissanite_source": moiss["source"],
        "moissanite_nodes": moiss["active_nodes"],
        "org_tension": moiss["org_tension"],
        "gini_index": moiss["gini_index"],
        "shm_frame_64b_head": floats[:8],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build one 64-byte telemetry frame. With no flag, the "
        "telemetry files are written next to this script."
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Build the frame in a temporary directory and write nothing here.",
    )
    args = parser.parse_args(argv)
    if args.self_test:
        with tempfile.TemporaryDirectory(prefix="weft-daemon-selftest-") as scratch:
            print(json.dumps(build_unified_64b_frame(scratch), indent=2))
    else:
        here = os.path.dirname(os.path.abspath(__file__))
        print(json.dumps(build_unified_64b_frame(here), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
