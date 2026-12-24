#!/usr/bin/env bash
set -euo pipefail
export HF_HUB_OFFLINE=1 CUDA_VISIBLE_DEVICES=0 OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
export TOKENIZERS_PARALLELISM=false HF_HUB_DISABLE_PROGRESS_BARS=1
base=$(dirname "$(realpath "$0")")
for part in "${@}"; do
  python3 -I -B "${HOST_RESOURCE_GUARD:?set HOST_RESOURCE_GUARD}" \
    --exec --pool heavy --min-mem-gib 10 --require-gpu-idle \
    --wait-seconds 900 --timeout-seconds 900 -- \
    "${GPU_PYTHON:-python3}" -I -B -u "$base/benchmark.py" "$part"
  used=$(nvidia-smi -i 0 --query-gpu=memory.used --format=csv,noheader,nounits)
  echo "$part post-run MiB $used"
  printf '%d\n' "$used" > "$part.post"
  (( used < 50 ))
done
