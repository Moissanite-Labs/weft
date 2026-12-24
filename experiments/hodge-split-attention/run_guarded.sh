#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
guard="${HOST_RESOURCE_GUARD:-$(command -v host_resource_guard.py || true)}"
: "${guard:?Set HOST_RESOURCE_GUARD to the path of host_resource_guard.py}"
export HF_HUB_OFFLINE=1 PYTORCH_ALLOC_CONF=expandable_segments:True
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python3 -I -B "$guard" --exec --pool heavy --min-mem-gib 10 --require-gpu-idle \
    --wait-seconds 900 --timeout-seconds 900 -- \
    "${BENCH_PYTHON:-python3}" -I -B "$here/gpu_bench_hodge_attention.py" "$@"
used=$(nvidia-smi -i 0 --query-gpu=memory.used --format=csv,noheader,nounits)
echo "Post-run GPU 0 memory (MiB) $used"
[[ "$used" =~ ^[0-9]+$ ]] && (( used < 50 )) || exit 1
