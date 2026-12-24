#!/usr/bin/env bash
set -euo pipefail
dir=$(cd "$(dirname "$0")" && pwd)
export HF_HUB_OFFLINE=1 CUDA_VISIBLE_DEVICES=0 OMP_NUM_THREADS=2 TOKENIZERS_PARALLELISM=false
export PYTORCH_ALLOC_CONF=expandable_segments:True
out=${1:?Pass a new output directory}
driver=benchmark.py
if [[ ${2:-} == --controls ]]; then driver=controls.py; fi
mkdir "$out"
python3 -I -B "${HOST_RESOURCE_GUARD:?Set HOST_RESOURCE_GUARD to host_resource_guard.py}" \
  --exec --pool heavy --min-mem-gib 10 --require-gpu-idle --wait-seconds 900 --timeout-seconds 900 -- \
  bash -euc '
    rc=0
    "$1" -I -B -u "$2/$4" "$3" || rc=$?
    used=$(nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits -i 0)
    printf "post-run nvidia-smi %s MiB\n" "$used" | tee "$3/post_run.txt"
    [[ "$used" =~ ^[0-9]+$ && "$used" -lt 50 ]]
    exit "$rc"
  ' guarded "${GPU_PYTHON:-python3}" "$dir" "$out" "$driver"
