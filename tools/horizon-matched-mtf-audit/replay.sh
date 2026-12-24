#!/usr/bin/env bash
# Refit every dictionary and compare every block stream without replacing inputs.
set -euo pipefail
cd "$(dirname "$0")"
export HF_HUB_OFFLINE=1 RAYON_NUM_THREADS=3 OPENBLAS_NUM_THREADS=1
python_bin=${PYTHON:-python3}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp prepare.py codec.py "$work/"
for flags in "-I -B" "-I -O -B" "-I -B -W error"; do
    "$python_bin" $flags "$work/prepare.py"
    cmp .streams/manifest.json "$work/.streams/manifest.json"
    sha256sum "$work/.streams/manifest.json"
done
