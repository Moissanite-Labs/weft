#!/usr/bin/env bash
# Offline check of the whole bundle. Usage: ./r4.sh
# Reads the bundle and builds Lean in a temporary copy. Nothing in the bundle is written.
set -euo pipefail
export LC_ALL=C
unset CDPATH BASH_ENV ENV LEAN_PATH LEAN_SRC_PATH LEAN_SYSROOT LEAN_CC LAKE_HOME LAKE ELAN_TOOLCHAIN 2>/dev/null || true

EXPECTED_COUNT=48
EXPECTED_TREE_SHA="6192d7cadaae6b2aa5f651398afe1ad740f010bbaeb7bbc930ea2a4766e4674e"
EXPECTED_VERDICT_SHA="6b0f8f6afc8fe2e1775eb9c0b768a30dd928663d8e2e68f6ef2feac552adff03"
EXPECTED_RECEIPT_SHA="e223f9e06ee29a723216c54aa220f5a7b32cd98f3e3a3da816e6be8f58cb1cc6"

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

# Walk every component of a path without following links. Prints the clean absolute path.
# The macOS system links /tmp, /var and /etc are the only links accepted.
plain_path() {
  local raw="$1" out="" part rest
  case "$raw" in /*) ;; *) raw="$PWD/$raw" ;; esac
  rest="${raw#/}/"
  while [ -n "$rest" ]; do
    part="${rest%%/*}"
    rest="${rest#*/}"
    case "$part" in
      ""|.) continue ;;
      ..) out="${out%/*}"; continue ;;
    esac
    out="$out/$part"
    if [ -L "$out" ]; then
      case "$out:$(readlink "$out")" in
        /tmp:private/tmp|/tmp:/private/tmp|/var:private/var|/var:/private/var|/etc:private/etc|/etc:/private/etc)
          out="/private$out" ;;
        *) return 1 ;;
      esac
    fi
  done
  printf '%s\n' "${out:-/}"
}

# Files of the bundle, relative, sorted. Everything that is not a directory counts.
list_files() {
  find "$ROOT" ! -type d ! -path "$ROOT/SHA256SUMS" -print \
    | awk -v n="${#ROOT}" '{ print substr($0, n + 2) }' | sort
}

list_dirs() {
  find "$ROOT" -mindepth 1 -type d -print \
    | awk -v n="${#ROOT}" '{ print substr($0, n + 2) }' | sort
}

# Directories implied by a file list on stdin.
parent_dirs() {
  awk '{ p = $0; while (sub(/\/[^\/]*$/, "", p)) print p }' | sort -u
}

# Refuse links, pipes, sockets and devices. This runs before any bundle file is opened, because
# reading a pipe would block for ever.
check_regular() {
  local bad
  bad="$(find "$ROOT" -type l -print)"
  [ -z "$bad" ] || fail "symlink in bundle: $bad"
  bad="$(find "$ROOT" ! -type d ! -type f -print)"
  [ -z "$bad" ] || fail "not a regular file: $bad"
  is_plain_file "$ROOT/SHA256SUMS" || fail "SHA256SUMS is missing or not a regular file"
}

is_plain_file() {
  [ ! -L "$1" ] && [ -f "$1" ]
}

run_clean() {
  # run_clean NAME COMMAND...: stdout to NAME.out, and any stderr byte or bad exit is a failure.
  local name="$1"
  shift
  if ! "$@" > "$TMPDIR_R4/$name.out" 2> "$TMPDIR_R4/$name.err"; then
    head -c 4000 "$TMPDIR_R4/$name.out" >&2
    head -c 4000 "$TMPDIR_R4/$name.err" >&2
    echo "FAIL: step $name failed" >&2
    return 1
  fi
  if [ -s "$TMPDIR_R4/$name.err" ]; then
    head -c 4000 "$TMPDIR_R4/$name.err" >&2
    echo "FAIL: step $name wrote to stderr" >&2
    return 1
  fi
}

wait_all() {
  local pid bad=0
  for pid in "$@"; do
    wait "$pid" || bad=1
  done
  [ "$bad" -eq 0 ] || fail "a parallel step failed"
}

harness() {
  python3 -I -B -c 'import sys, runpy; sys.path.insert(0, "vendor"); sys.argv = ["counterfactual_harness"] + sys.argv[1:]; runpy.run_module("counterfactual_harness", run_name="__main__")' "$@"
}

TMPDIR_R4=""
ROOT=""
cleanup() {
  local pids
  pids="$(jobs -p)"
  if [ -n "$pids" ]; then
    kill $pids 2>/dev/null || true
    wait 2>/dev/null || true
  fi
  if [ -n "$TMPDIR_R4" ]; then rm -rf "$TMPDIR_R4"; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

stage1() {
  echo "=== [1/5] Links, file set and digests ==="
  local dir bad manifest names count tree sums
  [ ! -L "$0" ] || fail "symlinked script"
  dir="$(dirname "$0")"
  [ ! -L "$dir" ] || fail "symlinked bundle directory"
  ROOT="$(plain_path "$dir")" || fail "symlink in the path of the bundle"
  [ -d "$ROOT" ] && [ -f "$ROOT/r4.sh" ] || fail "bundle root not found"

  if [ -L "$ROOT/lean/.lake" ] || [ -e "$ROOT/lean/.lake" ]; then
    fail "lean/.lake already exists, a cold build is required"
  fi
  check_regular
  bad="$(find "$ROOT" \( -name 'test_*.py' -o -name 'test_*.sh' -o -name __pycache__ \) -print)"
  [ -z "$bad" ] || fail "forbidden name in bundle: $bad"

  manifest="$ROOT/SHA256SUMS"
  bad="$(grep -vE '^[0-9a-f]{64}  [A-Za-z0-9_.][A-Za-z0-9_./-]*$' "$manifest" || true)"
  [ -z "$bad" ] || fail "malformed line in SHA256SUMS"
  names="$(awk '{ print $2 }' "$manifest")"
  bad="$(printf '%s\n' "$names" | grep -E '(^|/)\.\.?(/|$)|//|/$' || true)"
  [ -z "$bad" ] || fail "path traversal in SHA256SUMS"
  [ -z "$(tail -c 1 "$manifest")" ] || fail "SHA256SUMS has no final newline"
  [ "$names" = "$(printf '%s\n' "$names" | sort -u)" ] || fail "SHA256SUMS is not strictly sorted"
  count="$(wc -l < "$manifest" | tr -d ' ')"
  [ "$count" = "$EXPECTED_COUNT" ] || fail "expected $EXPECTED_COUNT entries, found $count"

  [ "$names" = "$(list_files)" ] || fail "file set differs from SHA256SUMS"
  [ "$(printf '%s\n' "$names" | parent_dirs)" = "$(list_dirs)" ] || fail "unexpected directory in bundle"

  tree="$(grep -v '  r4\.sh$' "$manifest" | shasum -a 256 | awk '{ print $1 }')"
  [ "$(grep -vc '  r4\.sh$' "$manifest")" = "$((EXPECTED_COUNT - 1))" ] || fail "r4.sh is not listed exactly once"
  [ "$tree" = "$EXPECTED_TREE_SHA" ] || fail "tree digest $tree differs from the pinned one"

  local abs=() name
  while IFS= read -r name; do
    is_plain_file "$ROOT/$name" || fail "listed path is not a regular file: $name"
    abs+=("$ROOT/$name")
  done <<< "$names"
  sums="$(shasum -a 256 "${abs[@]}" | awk -v n="${#ROOT}" '{ print substr($0, 1, 66) substr($0, n + 68) }')"
  [ "$sums" = "$(cat "$manifest")" ] || fail "a file differs from SHA256SUMS"
  [ "$(shasum -a 256 "$ROOT/data/d1_verdict.json" | awk '{ print $1 }')" = "$EXPECTED_VERDICT_SHA" ] || fail "verdict digest"
  [ "$(shasum -a 256 "$ROOT/data/d1_lean_axioms_receipt.txt" | awk '{ print $1 }')" = "$EXPECTED_RECEIPT_SHA" ] || fail "receipt digest"
  R4_ORIG_SHA="$(shasum -a 256 "$ROOT/r4.sh" | awk '{ print $1 }')"

  TMPDIR_R4="$(mktemp -d "${TMPDIR:-/tmp}/d1_r4.XXXXXX")"
  cp "$manifest" "$TMPDIR_R4/SHA256SUMS.orig"
  printf '%s\n' "$sums" | cmp -s - "$TMPDIR_R4/SHA256SUMS.orig" || fail "SHA256SUMS changed during the first stage"
  cd "$ROOT"

  [ "$(cat lean/lean-toolchain)" = "leanprover/lean4:v4.36.0" ] || fail "unexpected Lean toolchain"
  [ "$(grep -c '^warningAsError = true$' lean/lakefile.toml)" = "1" ] || fail "warnings are not errors"
  [ "$(grep -c '^autoImplicit = false$' lean/lakefile.toml)" = "1" ] || fail "autoImplicit not false"
  if grep -qE 'warningAsError\s*=\s*false' lean/lakefile.toml; then fail "warningAsError=false present"; fi
  grep -q '"packages": *\[\]' lean/lake-manifest.json || fail "external Lean package"
  echo "MANIFEST_OK files=$count tree=$tree"
  echo "VERDICT_SHA256=$EXPECTED_VERDICT_SHA"
}

AUDIT_LINE='CheckSignatures OK: 1286 constants, 444 public declarations, 50 headline theorems, 80 definitions, 6 inductive types, 1 instance, 25 concrete values'

LEAN_SCAN='
import pathlib, re, sys

def strip(text):
    out, i, depth = [], 0, 0
    while i < len(text):
        two = text[i:i + 2]
        if two == "/-":
            depth += 1
            i += 2
        elif depth and two == "-/":
            depth -= 1
            i += 2
        elif depth:
            i += 1
        elif two == "--":
            while i < len(text) and text[i] != "\n":
                i += 1
        else:
            out.append(text[i])
            i += 1
    if depth:
        raise SystemExit("unterminated comment")
    return "".join(out)

banned = re.compile(
    r"(?<![\w.])(sorry|sorryAx|admit|axiom|Classical|choice|native_decide|ofReduceBool|unsafe|partial|opaque|"
    r"implemented_by|implementedBy|extern|Float|set_option|macro|macro_rules|elab|elab_rules|syntax|notation|run_cmd|"
    r"initialize|csimp|simproc|include_str|Lean|Mathlib|Std|Batteries)(?!\w)|#eval|#exit|\x22|\u00ab|\u00bb")
root = pathlib.Path("lean")
modules = sorted(root.joinpath("SpliceIndexSpectrum").glob("*.lean"))
names = {"SpliceIndexSpectrum." + p.stem for p in modules}
if len(modules) != 15:
    raise SystemExit("expected 15 library modules")
for path in modules + [root.joinpath("SpliceIndexSpectrum.lean"), root.joinpath("VerifyAxioms.lean")]:
    code = strip(path.read_text(encoding="utf-8"))
    hit = banned.search(code)
    if hit:
        raise SystemExit("banned Lean token " + repr(hit.group(0)) + " in " + path.name)
    lines = [line.strip() for line in code.splitlines() if line.strip()]
    imports = {line.split()[1] for line in lines if line.startswith("import ")}
    rest = [line for line in lines if not line.startswith("import ")]
    if path.name == "VerifyAxioms.lean":
        if imports != {"SpliceIndexSpectrum"} or len(rest) != 444:
            raise SystemExit("unexpected VerifyAxioms.lean")
        for line in rest:
            if not re.fullmatch(r"#print axioms SpliceIndex\.[A-Za-z0-9_.\x27]+", line):
                raise SystemExit("unexpected line in VerifyAxioms.lean")
        if len(set(rest)) != len(rest):
            raise SystemExit("repeated line in VerifyAxioms.lean")
    elif path.name == "SpliceIndexSpectrum.lean":
        if imports != names or rest:
            raise SystemExit("umbrella module must import exactly the library")
    elif not imports <= names | {"Init"}:
        raise SystemExit("external import in " + path.name)
print("LEAN_SOURCE_SCAN_OK modules=15 declarations=444")
'

# Strict JSON reader and shape check, shared by the two report checks below. A shape is a dictionary
# with the exact key set, `rows(count, shape)`, one of the markers, or a value that must be equal in
# type and content. So true never passes for 1, and an extra or missing key always fails.
JSON_SHAPES='
import json, re, sys

def no_float(token):
    raise SystemExit("binary number in JSON")

def pairs(items):
    out = {}
    for key, value in items:
        if key in out:
            raise SystemExit("duplicate JSON key")
        out[key] = value
    return out

def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.loads(handle.read(), parse_float=no_float, parse_constant=no_float, object_pairs_hook=pairs)

class Marker:
    def __init__(self, test):
        self.test = test

COUNT = Marker(lambda v: type(v) is int and v >= 0)
INTEGER = Marker(lambda v: type(v) is int)
TEXT = Marker(lambda v: type(v) is str and v != "")
DIGEST = Marker(lambda v: type(v) is str and re.fullmatch("[0-9a-f]{64}", v) is not None)

def rows(count, shape):
    return (count, shape)

def fit(value, shape, where):
    if type(shape) is Marker:
        good = shape.test(value)
    elif type(shape) is tuple:
        good = type(value) is list and len(value) == shape[0]
        if good:
            for i, item in enumerate(value):
                fit(item, shape[1], where + "[" + str(i) + "]")
    elif type(shape) is dict:
        good = type(value) is dict and value.keys() == shape.keys()
        if good:
            for key in shape:
                fit(value[key], shape[key], where + "." + key)
    elif type(shape) is list:
        good = type(value) is list and len(value) == len(shape)
        if good:
            for i, (item, wanted) in enumerate(zip(value, shape)):
                fit(item, wanted, where + "[" + str(i) + "]")
    else:
        good = type(value) is type(shape) and value == shape
    if not good:
        raise SystemExit("report check failed: " + where)
'

REPORT_CHECK='
VERDICT, FILES = sys.argv[4], int(sys.argv[5])
SLICES = {"antipodal": 12, "certified_dependent": 6, "corridor_law": 43, "corridor_routing": 3, "rank_two": 10,
          "scope_controls": 33, "single_anchor": 1212, "two_independent_anchors": 324}
ARM = {"base": 17, "frames": 17, "half_moved": 0, "live": 17, "moved": 17, "unmoved": 0}

def decoy(controls, true):
    return {"controls": controls, "controls_correct": controls, "controls_true": true, "correct": 0, "frames": 12,
            "live": 12 + controls}

GATES = {"decoy_collapse": ("<= 1/10", "decoy collapsed", "0"), "equivariance": ("<= 0", "4 perturbations held", "0"),
         "frame_parity": ("== 1643", "counts match", "1643"), "positive_control": (">= 1", "control detected", "1")}
GRADE = {
    "all_gates_passed": True, "eps": "1/20", "final_score": "1.000000000000",
    "gates": {k: {"bound": b, "detail": d, "metric": m, "passed": True} for k, (b, d, m) in GATES.items()},
    "normalized_slices": {k: "1" for k in SLICES}, "schema": "counterfactual_harness.grade.v1",
    "score_is_exact": True, "slice_count": 8, "slices_above_ceiling": [], "smoothed_product": "37822859361/25600000000",
    "ungated_score": "1.000000000000", "verdict_sha256": VERDICT,
}
SELFTEST = {
    "all_passed": True, "faults_planted": 13, "faults_rejected": 13, "schema": "counterfactual_harness.self_test.v1",
    "checks": {k: {"clean_case_accepted": True, "fault_rejected": True} for k in (
        "claim_without_prerequisite", "context_cliff_breach", "decoy_does_not_collapse", "frame_count_mismatch",
        "gain_shift_changes_answer", "isolation_claim_is_false", "mirror_flip_changes_answer", "non_regular_file_read",
        "positive_control_missed", "scratch_survives_purge", "staged_input_tampered", "symlink_escape",
        "weak_slice_hidden_by_mean")},
}
DOCUMENT = {"cited": "2201.02763", "sha256": DIGEST}
REPORT = {
    "schema": "d1.verifier_report.v1", "status": "PASS",
    "antipodal": {"hosts": [{"hidden_rows": 4 * h + 6, "index": h, "outputs": 3 * h + 4} for h in range(1, 13)],
                  "upper_bound": TEXT},
    "ast_guard": {"files_scanned": FILES, "generator": {"gate_fields_written": 0},
                  "sources": {"generate_d1_witnesses.py": "clean", "verify_d1_splice_index.py": "clean"}},
    "biased_line_witness": {"drift_at_3_copies": rows(13, rows(3, INTEGER)), "first_entry": 600,
                            "largest_absolute_entry": 888},
    "certified_dependent": {"hosts": [
        {"certificate": {"clash_leaves": COUNT, "dead_leaves": COUNT, "safe_leaves": COUNT}, "edit_rank": rank,
         "hidden_rows": n, "index": index, "name": name, "outputs": m} for name, index, n, m, rank in (
            ("biased_line_0_1_2_h3", 3, 19, 13, 2), ("half_plane_h2", 2, 6, 3, 1), ("half_plane_h3", 3, 22, 17, 1),
            ("positive_triangle_h2", 2, 11, 8, 1), ("biased_square_h2", 2, 16, 12, 1),
            ("biased_interior_point_h2", 2, 17, 13, 1))]},
    "corridor_law": {"cells": rows(43, {"host": TEXT, "index": COUNT, "order": COUNT, "overlap": COUNT}), "law": TEXT},
    "corridor_routing": {"cases": [{"deficit": d, "largest_row_overlap": 1, "name": k, "routed": 6 - d}
                                   for k, d in (("disjoint", 0), ("saturated", 4), ("partial", 2))]},
    "data_sha256": {"d1_" + k: DIGEST for k in (
        "ant_router_log.json", "antipodal_hosts.json", "certified_hosts.json", "corridor_routing.json",
        "lean_axioms_receipt.txt", "negative_controls.json", "rank_two_velocities.json", "single_anchor_hosts.json",
        "two_anchor_hosts.json", "verdict.json")},
    "decoys": {"anchor_by_anchor": decoy(648, 324), "pair_checks": decoy(23, 17), "single_checks": decoy(18, 17)},
    "documents": {"README.md": DOCUMENT, "THEOREM_AND_PROOFS.md": DOCUMENT},
    "equivariance": {k: ARM for k in ("hidden_row_order", "input_basis", "output_basis", "positive_row_scale")},
    "frames": {"distinct": 1643, "expected": 1643, "slices": SLICES},
    "harness": {
        "cli_parity": {"cli_matches_api": True},
        "grade": {"all_gates_passed": True, "final_score": "1.000000000000", "gates_passed": 4, "score_is_exact": True},
        "selftest": {"planted": 13, "rejected": 13}, "shipped_equals_recomputed": True,
        "vendor": {"all_digests_match": True, "files": 12}, "verdict_sha256": VERDICT},
    "inventory": {"files": FILES},
    "lean_antipodal": {"formula": "rel N j"},
    "lean_hosts": {"matrices": 18},
    "lean_receipt": {"axiom_free": 222, "axioms_used": ["Quot.sound", "propext"], "declarations": 444, "sha256": DIGEST},
    "lean_sources": {"auto_implicit": False, "modules": 15, "public_declarations": 444, "tree": {"sha256": DIGEST},
                     "warnings_are_errors": True},
    "manifest": {"files": FILES},
    "positive_controls": {k: True for k in (
        "double_row_fails_at_two_three_and_five", "one_channel_serves_one_plasmid", "opposite_steps_fail_as_a_pair",
        "twin_with_double_row_has_infinite_index", "twin_with_zero_row_has_index_two", "unit_row_has_index_one",
        "zero_edits_never_fail")},
    "rank_two": {"cases": [{"N": n, "name": k + "_N" + str(n), "nonconstant_counts_excluded": (n + 1) * (n + 1) * (n + 1) * (n + 1) - n - 1}
                           for k, top in (("square", 6), ("trapezoid", 4)) for n in range(1, top + 1)]},
    "router_log": {"clean_room": True, "schema": "d1.provenance.v1", "scope": TEXT, "task_sha256": DIGEST},
    "scope_controls": {"joint_edit_families": 20, "non_unique_weights": {"distinct_safe_weights": 2},
                       "non_spanning_positives": {"ambient_rank": 3, "index": 1, "positive_rank": 2},
                       "tolerance_sizes": list(range(2, 13))},
    "single_anchor": {"box_families_checked": 36770, "disjoint_row_pairs_checked": 6456, "hosts": 1212, "index_1": 36,
                      "index_2": 106, "index_inf": 1070, "minimal_failures_checked": 3316},
    "two_independent_anchors": {"hosts": 324, "index_1": 17, "index_2": 8, "index_inf": 299,
                                "minimal_failures_checked": 905},
}
for path, shape, name in zip(sys.argv[1:4], (REPORT, GRADE, SELFTEST), ("report", "grade", "selftest")):
    fit(load(path), shape, name)
print("HARNESS_CLI_OK score=1.000000000000 gates=4/4 selftest=13/13")
'

FAULT_CHECK='
FAULTS, KINDS, EDITS, LEAVES = 225, 152, 76, 51
doc = load(sys.argv[1])
fit(doc, {"schema": "d1.fault_report.v1", "status": "PASS", "faults_total": FAULTS, "faults_passed": FAULTS,
          "clean_twins_passed": FAULTS, "distinct_kinds": KINDS, "source_edits_refused": EDITS,
          "verdict_leaves_tampered": LEAVES, "results": rows(FAULTS, {"kind": TEXT, "name": TEXT})}, "faults")
if len({row["name"] for row in doc["results"]}) != FAULTS or len({row["kind"] for row in doc["results"]}) != KINDS:
    raise SystemExit("fault rows are not distinct")
print("FAULT_SUITE_OK faults=225/225 clean_twins=225/225 kinds=152 source_edits=76/76")
'

stage2() {
  echo "=== [2/5] Exact verifier in three modes and harness parity ==="
  check_regular
  local v=src/verify_d1_splice_index.py
  python3 -I -B -c "$LEAN_SCAN"
  run_clean mode1 python3 -I -B "$v" & local p1=$!
  run_clean mode2 python3 -I -O -B "$v" & local p2=$!
  run_clean mode3 python3 -I -B -W error "$v" --out-verdict "$TMPDIR_R4/verdict.json" & local p3=$!
  run_clean grade harness grade data/d1_verdict.json & local p4=$!
  wait_all "$p1" "$p2" "$p3" "$p4"
  cmp "$TMPDIR_R4/mode1.out" "$TMPDIR_R4/mode2.out"
  cmp "$TMPDIR_R4/mode1.out" "$TMPDIR_R4/mode3.out"
  cmp data/d1_verdict.json "$TMPDIR_R4/verdict.json"
  echo "VERIFIER_3MODE_OK sha256=$(shasum -a 256 "$TMPDIR_R4/mode1.out" | awk '{ print $1 }')"
  # The self-test may report that the host has no network sandbox. Nothing else is accepted on stderr.
  harness self-test > "$TMPDIR_R4/selftest.out" 2> "$TMPDIR_R4/selftest.err" || fail "harness self-test"
  if grep -vqE '^network isolation: [a-z]+$' "$TMPDIR_R4/selftest.err"; then fail "harness self-test stderr"; fi
  python3 -I -B -c "$JSON_SHAPES$REPORT_CHECK" "$TMPDIR_R4/mode1.out" "$TMPDIR_R4/grade.out" "$TMPDIR_R4/selftest.out" \
    "$EXPECTED_VERDICT_SHA" "$EXPECTED_COUNT"
}

stage3() {
  echo "=== [3/5] Planted faults ==="
  check_regular
  local v=src/verify_d1_splice_index.py
  run_clean fault1 python3 -I -B "$v" --fault-test & local p1=$!
  run_clean fault2 python3 -I -O -B "$v" --fault-test & local p2=$!
  run_clean fault3 python3 -I -B -W error "$v" --fault-test & local p3=$!
  wait_all "$p1" "$p2" "$p3"
  cmp "$TMPDIR_R4/fault1.out" "$TMPDIR_R4/fault2.out"
  cmp "$TMPDIR_R4/fault1.out" "$TMPDIR_R4/fault3.out"
  python3 -I -B -c "$JSON_SHAPES$FAULT_CHECK" "$TMPDIR_R4/fault1.out"
}

# Lists every safe constant of the library, for the export to the second kernel.
LIST_NAMES='
import Lean
import SpliceIndexSpectrum
open Lean
run_cmd Elab.Command.liftCoreM do
  let env ← getEnv
  let mut out := ""
  for m in env.header.moduleNames, d in env.header.moduleData do
    if (`SpliceIndexSpectrum).isPrefixOf m then
      for n in d.constNames do
        let some i := env.find? n | continue
        if !(i.isUnsafe || i.isPartial) then out := out ++ n.toString ++ "\n"
  IO.print out
'

NANODA_CONFIG='{"export_file_path":"@EXPORT@","use_stdin":false,"permitted_axioms":["propext","Quot.sound"],"unpermitted_axiom_hard_error":true,"nat_extension":true,"string_extension":true,"num_threads":4,"print_success_message":true}'

second_kernel() {
  # Export the library with leanexport and check it with the Rust kernel nanoda.
  local bin names=() name
  printf '%s' "$LIST_NAMES" > "$TMPDIR_R4/ListNames.lean"
  run_clean names lake env lean "$TMPDIR_R4/ListNames.lean" || return 1
  [ "$(wc -l < "$TMPDIR_R4/names.out" | tr -d ' ')" = "1260" ] || { echo "FAIL: constant count" >&2; return 1; }
  while IFS= read -r name; do names+=("$name"); done < "$TMPDIR_R4/names.out"
  bin="$(lake env printenv LEAN_SYSROOT)/bin"
  run_clean export lake env "$bin/leanexport" SpliceIndexSpectrum -- "${names[@]}" || return 1
  printf '%s\n' "${NANODA_CONFIG/@EXPORT@/$TMPDIR_R4/export.out}" > "$TMPDIR_R4/nanoda.json"
  run_clean nanoda "$bin/nanoda_bin" "$TMPDIR_R4/nanoda.json" || return 1
  grep -q '^Checked 3414 declarations with no typechecker errors' "$TMPDIR_R4/nanoda.out" \
    || { echo "FAIL: nanoda report" >&2; return 1; }
}

stage4() {
  echo "=== [4/5] Cold Lean build, axioms, structural audit and kernel replays ==="
  check_regular
  cp -R "$ROOT/lean" "$TMPDIR_R4/lean"
  awk '$2 ~ /^lean\// { print }' "$TMPDIR_R4/SHA256SUMS.orig" > "$TMPDIR_R4/lean.sums"
  (cd "$TMPDIR_R4" && shasum -a 256 --strict -c lean.sums) > "$TMPDIR_R4/leancopy.out" 2>&1 || fail "Lean copy differs"
  cd "$TMPDIR_R4/lean"
  [ ! -e .lake ] || fail "the build is not cold"
  LEAN_NUM_THREADS=4 run_clean build lake build
  export LEAN_NUM_THREADS=1
  # CheckSignatures.lean reads VerifyAxioms.lean, so the two are built one after the other.
  run_clean build_axioms lake build VerifyAxioms
  run_clean build_audit lake build CheckSignatures
  echo "LAKE_BUILD_OK"
  run_clean axioms lake env lean -DwarningAsError=true VerifyAxioms.lean & local p1=$!
  run_clean audit lake env lean -DwarningAsError=true CheckSignatures.lean & local p2=$!
  run_clean fresh1 lake env leanchecker --fresh SpliceIndexSpectrum & local p3=$!
  run_clean fresh2 lake env leanchecker --fresh VerifyAxioms & local p4=$!
  run_clean fresh3 lake env leanchecker --fresh CheckSignatures & local p5=$!
  second_kernel & local p6=$!
  wait_all "$p1" "$p2" "$p3" "$p4" "$p5" "$p6"
  if grep -qE 'Classical\.choice|sorryAx|ofReduceBool|trustCompiler' "$TMPDIR_R4/axioms.out"; then fail "forbidden axiom"; fi
  cd "$ROOT"
  cmp data/d1_lean_axioms_receipt.txt "$TMPDIR_R4/axioms.out"
  echo "AXIOM_RECEIPT_OK declarations=444 choice=0 sorry=0"
  grep -qF "$AUDIT_LINE" "$TMPDIR_R4/audit.out" || fail "structural audit line missing"
  echo "$AUDIT_LINE"
  echo "LEANCHECKER_FRESH_OK=3/3"
  echo "NANODA_OK exported=1260 checked=3414 errors=0"
}

stage5() {
  echo "=== [5/5] Bundle unchanged ==="
  local name
  if [ -e "$ROOT/lean/.lake" ] || [ -L "$ROOT/lean/.lake" ]; then fail "lean/.lake appeared during the run"; fi
  check_regular
  awk '{ print $2 }' "$TMPDIR_R4/SHA256SUMS.orig" > "$TMPDIR_R4/names.txt"
  while IFS= read -r name; do
    is_plain_file "$ROOT/$name" || fail "listed path is no longer a regular file: $name"
  done < "$TMPDIR_R4/names.txt"
  diff -u "$TMPDIR_R4/SHA256SUMS.orig" "$ROOT/SHA256SUMS" >&2 || fail "SHA256SUMS changed during the run"
  [ "$(shasum -a 256 "$ROOT/r4.sh" | awk '{ print $1 }')" = "$R4_ORIG_SHA" ] || fail "r4.sh changed during the run"
  shasum -a 256 --strict -c "$TMPDIR_R4/SHA256SUMS.orig" > "$TMPDIR_R4/final.out" 2>&1 || fail "a file changed during the run"
  # Both lists are files because the macOS diff copies a piped list to /tmp and ignores TMPDIR.
  list_files > "$TMPDIR_R4/names_now.txt"
  diff -u "$TMPDIR_R4/names.txt" "$TMPDIR_R4/names_now.txt" >&2 || fail "file set changed during the run"
  [ "$(parent_dirs < "$TMPDIR_R4/names.txt")" = "$(list_dirs)" ] || fail "directory appeared during the run"
  echo "BUNDLE_UNCHANGED_OK files=$EXPECTED_COUNT"
}

main() {
  stage1
  stage2
  stage3
  stage4
  stage5
  echo "R4_ALL_CHECKS_PASSED"
}

main "$@"
exit 0
