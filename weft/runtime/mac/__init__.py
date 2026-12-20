"""
Apple Silicon / Darwin Runtime Module
=====================================
Includes:
  - `metal_loom.py`: compatibility entry point delegating to the C1 plasm cycle.
  - `swarm_loom.py`: Vectorized Plasm Colony micro-swarm and StratifiedSwarmArena.
  - `darwin_sysctl.py`: compatibility entry point re-exporting the C6 host metrics readers.
"""

from .darwin_sysctl import (
    read_darwin_hardware_metrics,
    read_host_hardware_metrics,
)
from .metal_loom import run_metal_mitotic_loom
from .swarm_loom import (
    DEFAULT_SWARM_SHM_NAME,
    SWARM_HEADER_SIZE,
    StratifiedSwarmArena,
    SwarmArenaHeader,
    VectorizedPlasmColony,
    compute_swarm_arena_size,
    run_swarm_loom_cycle,
)

__all__ = [
    "DEFAULT_SWARM_SHM_NAME",
    "SWARM_HEADER_SIZE",
    "StratifiedSwarmArena",
    "SwarmArenaHeader",
    "VectorizedPlasmColony",
    "compute_swarm_arena_size",
    "read_darwin_hardware_metrics",
    "read_host_hardware_metrics",
    "run_metal_mitotic_loom",
    "run_swarm_loom_cycle",
]
