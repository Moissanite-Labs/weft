#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
expected=0a74742462fbbbf310c22c963ffcff2a2864765ccbc4e6daf7c4b5d573053189
verify_mode() {
    python3 "$@" verify_hodge_attn_exact_q.py >"$tmp/out" 2>"$tmp/err" || { cat "$tmp/err" >&2; exit 1; }
    test ! -s "$tmp/err"
    echo "$expected  $tmp/out" | sha256sum -c --status
    echo "$* $(tail -1 "$tmp/out") $expected"
}
verify_mode -I -B
verify_mode -I -O -B
verify_mode -I -B -W error
