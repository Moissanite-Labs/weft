#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export HF_HUB_OFFLINE=1 RAYON_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1
python_bin=${PYTHON:-python3}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
run_checks() {
    for test_file in check_codecs.py check_exact.py check_report.py; do
        "$python_bin" "$@" "$test_file"
    done
}
run_checks -I -B | tee "$work/normal"
run_checks -I -O -B > "$work/optimized"
run_checks -I -B -W error > "$work/strict"
cmp "$work/normal" "$work/optimized"
cmp "$work/normal" "$work/strict"
echo 'All three modes agree.'
