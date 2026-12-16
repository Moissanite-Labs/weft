#!/usr/bin/env python3
"""
Host Hardware & Autonomic Telemetry Collector (Codebase C6 — Interface I1)
==========================================================================
Collects real host CPU, memory, and load metrics without inventing fallback
hardware numbers when `sysctl` is unavailable (#16):
  - On macOS (`darwin`): queries `/usr/sbin/sysctl` (`source = "darwin-sysctl"`).
  - On Linux (`linux`): reads `os.cpu_count()`, `/proc/meminfo`, and `os.getloadavg()`
    (`source = "linux-procfs"`).
  - When neither source is available or a probe fails: returns
    `source = "unavailable"` with `ncpu = None`, `mem_gb = None`, `load_1m = None`.
  - Thermal value is explicitly marked as a load-derived estimate
    (`estimated_load_thermal_c`, `thermal_is_estimate = True`).
"""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from typing import Any, Dict, Optional


def _probe_darwin_sysctl() -> Optional[Dict[str, Any]]:
    sysctl_bin = "/usr/sbin/sysctl"
    if not os.path.exists(sysctl_bin):
        return None
    try:
        ncpu = int(
            subprocess.check_output([sysctl_bin, "-n", "hw.ncpu"], text=True, stderr=subprocess.DEVNULL).strip()
        )
        mem_bytes = int(
            subprocess.check_output([sysctl_bin, "-n", "hw.memsize"], text=True, stderr=subprocess.DEVNULL).strip()
        )
        load_str = subprocess.check_output(
            [sysctl_bin, "-n", "vm.loadavg"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        m = re.fullmatch(
            r"(?:\{\s*([+-]?[0-9]+(?:\.[0-9]+)?)\s+"
            r"[+-]?[0-9]+(?:\.[0-9]+)?\s+"
            r"[+-]?[0-9]+(?:\.[0-9]+)?\s*\}"
            r"|([+-]?[0-9]+(?:\.[0-9]+)?)\s+"
            r"[+-]?[0-9]+(?:\.[0-9]+)?\s+"
            r"[+-]?[0-9]+(?:\.[0-9]+)?)",
            load_str,
        )
        if m is None:
            return None
        load_1m = float(m.group(1) or m.group(2))
        if ncpu <= 0 or mem_bytes <= 0 or not math.isfinite(load_1m) or load_1m < 0.0:
            return None
        mem_gb = round(mem_bytes / (1024**3), 2)
        if not math.isfinite(mem_gb) or mem_gb <= 0.0:
            # A measured source never reports 0.0 GB. Memory below the
            # two-decimal reporting precision is a failed probe.
            return None
        strain = min(1.0, load_1m / max(1, ncpu))
        est_temp = round(38.5 + strain * 35.0, 2)
        return {
            "source": "darwin-sysctl",
            "ncpu": ncpu,
            "mem_gb": mem_gb,
            "load_1m": round(load_1m, 2),
            "cpu_strain": round(strain, 4),
            "estimated_load_thermal_c": est_temp,
            "est_core_temp_c": est_temp,
            "thermal_is_estimate": True,
        }
    except Exception:
        return None


def _probe_linux_procfs(
    proc_meminfo_path: "str | os.PathLike[str]" = "/proc/meminfo",
) -> Optional[Dict[str, Any]]:
    if not os.path.exists(proc_meminfo_path):
        return None
    try:
        ncpu = os.cpu_count()
        if not ncpu or ncpu <= 0:
            return None
        mem_kb = None
        with open(proc_meminfo_path, "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    # The kernel writes exactly "MemTotal: <digits> kB".
                    # int() alone also reads signs and underscores, and
                    # tokens after the unit were ignored.
                    if (
                        len(parts) == 3
                        and parts[0] == "MemTotal:"
                        and parts[1].isascii()
                        and parts[1].isdigit()
                        and parts[2] == "kB"
                    ):
                        mem_kb = int(parts[1])
                    break
        if not mem_kb or mem_kb <= 0:
            return None
        mem_gb = round(mem_kb / (1024**2), 2)
        if not math.isfinite(mem_gb) or mem_gb <= 0.0:
            return None
        try:
            load_1m = float(os.getloadavg()[0])
        except (OSError, IndexError, TypeError, ValueError):
            return None
        if not math.isfinite(load_1m) or load_1m < 0.0:
            return None
        strain = min(1.0, load_1m / max(1, ncpu))
        est_temp = round(38.5 + strain * 35.0, 2)
        return {
            "source": "linux-procfs",
            "ncpu": int(ncpu),
            "mem_gb": mem_gb,
            "load_1m": round(load_1m, 2),
            "cpu_strain": round(strain, 4),
            "estimated_load_thermal_c": est_temp,
            "est_core_temp_c": est_temp,
            "thermal_is_estimate": True,
        }
    except Exception:
        return None


def read_host_hardware_metrics(
    *,
    force_unavailable: bool = False,
    platform_override: Optional[str] = None,
    proc_meminfo_path: str = "/proc/meminfo",
) -> Dict[str, Any]:
    """
    Read host CPU/memory/load metrics honestly (#16).
    Never invents `ncpu=10, mem_gb=64.0` when probes fail.
    """
    # Bad arguments are a caller bug and raise. A failed probe below
    # still returns the unavailable result.
    if not isinstance(force_unavailable, bool):
        raise ValueError(
            f"force_unavailable must be a bool, got {force_unavailable!r}"
        )
    if platform_override is not None and (
        not isinstance(platform_override, str) or not platform_override
    ):
        raise ValueError(
            "platform_override must be None or a non-empty string, "
            f"got {platform_override!r}"
        )
    if not isinstance(proc_meminfo_path, (str, os.PathLike)) or not os.fspath(
        proc_meminfo_path
    ):
        raise ValueError(
            "proc_meminfo_path must be a non-empty string or path, "
            f"got {proc_meminfo_path!r}"
        )
    if not force_unavailable:
        plat = platform_override if platform_override is not None else sys.platform
        if plat == "darwin":
            res = _probe_darwin_sysctl()
            if res is not None:
                return res
        elif plat.startswith("linux"):
            res = _probe_linux_procfs(proc_meminfo_path=proc_meminfo_path)
            if res is not None:
                return res

    return {
        "source": "unavailable",
        "ncpu": None,
        "mem_gb": None,
        "load_1m": None,
        "cpu_strain": 0.0,
        "estimated_load_thermal_c": None,
        "est_core_temp_c": None,
        "thermal_is_estimate": True,
    }


read_darwin_hardware_metrics = read_host_hardware_metrics
