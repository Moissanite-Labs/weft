#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${HOST_GUARD:?Set HOST_GUARD to host_resource_guard.py}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 HF_HUB_OFFLINE=1
python3 -I -B "$HOST_GUARD" --exec --pool heavy --min-mem-gib 10 --require-gpu-idle --timeout-seconds 900 -- \
    bash -euc '
        "$1" -I -B benchmark.py
        used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -i 0)
        printf "%s\n" "$used" > post_mib.txt
        test "$used" -lt 50
    ' run "${PYTHON:-python3}"
python3 -I -B verify_results.py --record-exit
