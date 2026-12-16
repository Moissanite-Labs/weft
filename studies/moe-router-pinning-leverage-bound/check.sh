#!/usr/bin/env bash
# End-to-end verification for the MoE router-pinning leverage-bound study.
# Runs the exact Python oracle (3 interpreter modes), the independent C11
# verifier (-O3 + ASan/UBSan), the pure-Init Lean build, and leanchecker.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$HERE/python/verify_moe_pinning.py"
SRC="$HERE/src/moe_pinning_cert.c"
LEAN="$HERE/lean"
LEAN_LOCK="${LEAN_BUILD_LOCK:-/tmp/lean_build.lock}"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

run_lean_locked() {
  if command -v flock >/dev/null 2>&1; then
    flock "$LEAN_LOCK" "$@"
  else
    "$@"
  fi
}

echo "== Python oracle: 3 interpreter modes =="
( cd "$HERE/python" && python3 -I -B "$PY" ) > "$WORK/py1.txt" 2> "$WORK/py1.err"
( cd "$HERE/python" && python3 -I -O -B "$PY" ) > "$WORK/py2.txt" 2> "$WORK/py2.err"
( cd "$HERE/python" && python3 -I -B -W error "$PY" ) > "$WORK/py3.txt" 2> "$WORK/py3.err"
cmp "$WORK/py1.txt" "$WORK/py2.txt"
cmp "$WORK/py1.txt" "$WORK/py3.txt"
[ ! -s "$WORK/py1.err" ] && [ ! -s "$WORK/py2.err" ] && [ ! -s "$WORK/py3.err" ]
grep -q "VERDICT: PASS" "$WORK/py1.txt"
echo "  byte-identical stdout, zero stderr, VERDICT: PASS"

echo "== C11 verifier: -O3 and ASan/UBSan =="
gcc -std=c11 -O3 -Wall -Wextra -Werror -pedantic "$SRC" -o "$WORK/c_o3"
gcc -std=c11 -O1 -g -fsanitize=address,undefined -Wall -Wextra -Werror -pedantic "$SRC" -o "$WORK/c_san"
"$WORK/c_o3" "$HERE/python/certificate.json" > "$WORK/c_o3.txt" 2> "$WORK/c_o3.err"
ASAN_OPTIONS=detect_leaks=1 "$WORK/c_san" "$HERE/python/certificate.json" > "$WORK/c_san.txt" 2> "$WORK/c_san.err"
cmp "$WORK/py1.txt" "$WORK/c_o3.txt"
cmp "$WORK/py1.txt" "$WORK/c_san.txt"
[ ! -s "$WORK/c_o3.err" ] && [ ! -s "$WORK/c_san.err" ]
echo "  both builds byte-identical to Python, zero stderr"

echo "== C benchmark (checks/s) =="
python3 -I -B - "$WORK/c_o3" "$HERE/python/certificate.json" <<'PYEOF'
import subprocess, sys, time
exe, cert = sys.argv[1], sys.argv[2]
N = 12
t0 = time.perf_counter()
for _ in range(N):
    subprocess.run([exe, cert], stdout=subprocess.DEVNULL, check=True)
dt = time.perf_counter() - t0
# Each run executes 1 genuine + 80 mutant full semantic verifications over 64 tasks.
checks = N * 81 * 64
print("  %d task-checks in %.3f s -> %.0f checks/s" % (checks, dt, checks / dt))
PYEOF

echo "== Lean: fresh lake build + axiom audit =="
( cd "$LEAN" && run_lean_locked bash -c 'lake clean && lake build' ) > "$WORK/lean.txt" 2>&1
if grep "depends on axioms" "$WORK/lean.txt" | grep -v "does not depend" | grep -q .; then
  echo "  AXIOM CONTAMINATION DETECTED"
  cat "$WORK/lean.txt"
  exit 1
fi
python3 -I -B - "$LEAN/MoeRouterPinningCert.lean" <<'PYEOF'
import re, sys
src = open(sys.argv[1], encoding="utf-8").read()
src = re.sub(r"/-.*?-/", "", src, flags=re.S)
src = re.sub(r"--[^\n]*", "", src)
for pat in (r"\bsorry\b", r"\badmit\b", r"\baxiom\b", r"\bnative_decide\b", r"\bby\s+decide\b"):
    if re.search(pat, src):
        sys.stderr.write("  FORBIDDEN PROOF CONSTRUCT DETECTED: %s\n" % pat)
        raise SystemExit(1)
PYEOF
NTHM=$(grep -c "does not depend on any axioms" "$WORK/lean.txt")
echo "  lake build RC=0; $NTHM universal theorems report [] axioms"
[ "$NTHM" -ge 28 ]

echo "== Lean: leanchecker --fresh + peak RSS =="
python3 -I -B - "$LEAN_LOCK" "$LEAN" <<'PYEOF'
import resource, shutil, subprocess, sys
lock_path, lean_dir = sys.argv[1], sys.argv[2]
# Run through `lake env` from the package directory: the pinned
# lean-toolchain applies there and Lake supplies LEAN_PATH, so the step does
# not depend on a default elan toolchain or on the study directory.
cmd = ["lake", "env", "leanchecker", "--fresh", "MoeRouterPinningCert"]
if shutil.which("flock"):
    cmd = ["flock", lock_path] + cmd
p = subprocess.run(cmd, capture_output=True, text=True, cwd=lean_dir)
ru = resource.getrusage(resource.RUSAGE_CHILDREN)
rss_mib = ru.ru_maxrss / 1024.0
print("  leanchecker RC=%d peak RSS=%.1f MiB (<250 MiB gate)" % (p.returncode, rss_mib))
if p.stdout:
    sys.stdout.write(p.stdout)
if p.stderr:
    sys.stderr.write(p.stderr)
if p.returncode != 0 or rss_mib >= 250.0:
    raise SystemExit(1)
PYEOF

echo "ALL CHECKS PASSED"
