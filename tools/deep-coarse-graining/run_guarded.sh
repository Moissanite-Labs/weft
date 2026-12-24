#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
: "${HOST_GUARD:?Set HOST_GUARD to host_resource_guard.py}"
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=2 HF_HUB_OFFLINE=1
for width in 64 208
do
    python3 -I -B "$HOST_GUARD" --exec --pool heavy --min-mem-gib 10 --require-gpu-idle --wait-seconds 900 --timeout-seconds 900 -- \
        bash -euc '
            "$1" -I -B benchmark.py "$2"
            used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -i 0)
            printf "%s\n" "$used" > "post_${2}_mib.txt"
            test "$used" -lt 50
        ' run "${PYTHON:-python3}" "$width"
done
