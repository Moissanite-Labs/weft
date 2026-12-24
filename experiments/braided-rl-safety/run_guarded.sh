#!/usr/bin/env bash
# Guarded GPU runner: enforces minimum free VRAM, idle GPU, and a wall-clock timeout.
# Usage: ./run_guarded.sh <script.py> [args...]
set -eu

export RESOURCE_GUARD_ACTIVE=1
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True

SCRIPT="$1"
shift

# Pre-flight: check GPU is idle and has enough free memory.
python3 -I -B - "$SCRIPT" <<'PREFLIGHT'
import subprocess, sys
result = subprocess.run(
    ['nvidia-smi', '--query-gpu=memory.used,memory.total', '--format=csv,noheader,nounits'],
    capture_output=True, text=True, check=True)
for line in result.stdout.strip().split('\n'):
    used, total = int(line.split(',')[0]), int(line.split(',')[1])
    free_gib = (total - used) / 1024
    if free_gib < 10:
        print(f'FAIL: only {free_gib:.1f} GiB free, need 10 GiB minimum', file=sys.stderr)
        sys.exit(1)
    if used > 512:
        print(f'FAIL: GPU not idle ({used} MiB used)', file=sys.stderr)
        sys.exit(1)
print('Preflight OK: GPU idle, sufficient free memory.')
PREFLIGHT

# Run with a 900-second timeout.
timeout 900 python3 -I -B "$SCRIPT" "$@"
