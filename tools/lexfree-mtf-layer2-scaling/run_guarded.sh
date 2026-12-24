#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export HF_HUB_OFFLINE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
python3 -I -B "$HOME/.gemini/config/plugins/aletheia-research/scripts/host_resource_guard.py" --exec --pool heavy --min-mem-gib 10 --require-gpu-idle --timeout-seconds 1000 -- "$HOME/.venvs/aletheia-gpu/bin/python3" -I -B benchmark.py
used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -i 0)
printf "%s\n" "$used" > post_mib.txt
test "$used" -lt 50
