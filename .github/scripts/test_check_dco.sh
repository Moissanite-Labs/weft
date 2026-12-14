#!/usr/bin/env bash
# Self-test for check-dco.sh. Builds a temporary repository and runs the
# checker against commit shapes that must pass and shapes that must fail.
set -uo pipefail

SCRIPT="$(cd "$(dirname "$0")" && pwd)/check-dco.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export HOME="$TMP" GIT_CONFIG_NOSYSTEM=1
cd "$TMP" || exit 1
git init -q -b main repo
cd repo || exit 1
git config user.name "A U Thor"
git config user.email "author@example.com"
echo base > f
git add f
git commit -qm base
BASE="$(git rev-parse HEAD)"
echo change >> f
git commit -qam change

passed=0
failed=0

# expect <name> <pass|fail> [env assignments...]
# Runs the checker on BASE..HEAD unless BASE/HEAD are overridden in the
# assignments.
expect() {
  local name="$1" want="$2"
  shift 2
  local out status
  out="$(env -u PR_AUTHOR -u EVENT_NAME BASE="$BASE" HEAD="$(git rev-parse HEAD)" "$@" bash "$SCRIPT" 2>&1)"
  status=$?
  if { [ "$want" = pass ] && [ "$status" -eq 0 ]; } ||
     { [ "$want" = fail ] && [ "$status" -ne 0 ]; }; then
    passed=$((passed + 1))
    echo "PASS $name"
  else
    failed=$((failed + 1))
    echo "FAIL $name: wanted $want, exit $status"
    echo "$out"
  fi
}

# amend <author> <subject> [trailer line]
amend() {
  if [ $# -ge 3 ]; then
    git commit -q --amend --author="$1" -m "$2" -m "$3"
  else
    git commit -q --amend --author="$1" -m "$2"
  fi
}

AUTHOR="A U Thor <author@example.com>"

amend "$AUTHOR" change "Signed-off-by: A U Thor <author@example.com>"
expect correct-signoff pass
expect empty-range pass BASE="$BASE" HEAD="$BASE"
expect invalid-base fail BASE=deadbeefdeadbeefdeadbeefdeadbeefdeadbeef
expect invalid-head fail HEAD=deadbeefdeadbeefdeadbeefdeadbeefdeadbeef

amend "$AUTHOR" change
expect unsigned fail

amend "$AUTHOR" change "Signed-off-by: Someone Else <else@example.com>"
expect wrong-address fail

amend "$AUTHOR" change "Signed-off-by: Evil <evil@example.com> <author@example.com>"
expect two-addresses fail

amend "$AUTHOR" change "Signed-off-by: <author@example.com>"
expect no-name fail

amend "No Mail <>" change "Signed-off-by: No Mail <>"
expect empty-author-address fail

# Addresses compare as fixed text, not as a pattern.
amend "Bot <a?b@example.com>" change "Signed-off-by: Bot <a?b@example.com>"
expect pattern-chars-literal pass
amend "Bot <a?b@example.com>" change "Signed-off-by: Bot <axb@example.com>"
expect pattern-chars-not-glob fail

# The Dependabot exemption needs both the PR author and the fixed identity.
DEPENDABOT="dependabot[bot] <49699333+dependabot[bot]@users.noreply.github.com>"
amend "$DEPENDABOT" "deps: bump a thing"
expect dependabot-exempt pass PR_AUTHOR="dependabot[bot]"
expect dependabot-identity-alone fail PR_AUTHOR="someone"

# merge_group: the single synthetic squash shape is skipped; a plain
# unsigned commit is not.
amend "$AUTHOR" "change (#7)" "Signed-off-by: Someone Else <else@example.com>"
expect merge-group-squash-shape pass EVENT_NAME=merge_group
amend "$AUTHOR" "change (#7)"
expect merge-group-unsigned fail EVENT_NAME=merge_group

echo "$passed passed, $failed failed"
[ "$failed" -eq 0 ]
