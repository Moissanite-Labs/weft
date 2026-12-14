#!/usr/bin/env bash
# DCO check: every non-merge commit in BASE..HEAD needs a Signed-off-by trailer
# whose address is exactly the commit author's address. Addresses are compared
# as fixed text (plus signs, brackets and dots are not pattern syntax).
set -euo pipefail
: "${BASE:?BASE commit required}" "${HEAD:?HEAD commit required}"
DEPENDABOT_EMAIL='49699333+dependabot[bot]@users.noreply.github.com'

# On merge_group builds GitHub either replays the PR's commits (rebase) or
# writes one synthetic squash commit. A replay keeps each commit's author and
# sign-off, so the normal rule applies unchanged. A squash commit is authored by
# the PR author's profile email and its message concatenates the original
# sign-offs, so no human ever signs it; the original commits were verified when
# the PR was checked. The strict rule cannot apply to it. Skip only that exact
# shape, and only on merge_group: a human commit lacking a matching sign-off
# still fails.
EVENT_NAME="${EVENT_NAME:-}"

# Read the commit list once, before checking anything. A range git cannot
# resolve must fail the gate: reading it inside the for list would let a
# failed rev-list run zero iterations and report success.
if ! commits=$(git rev-list --no-merges "$BASE..$HEAD"); then
  echo "::error::Cannot read commit range $BASE..$HEAD."
  exit 1
fi

fail=0
for sha in $commits; do
  author_email=$(git log -1 --format='%ae' "$sha")
  subject=$(git log -1 --format='%s' "$sha")
  if [ "${PR_AUTHOR:-}" = "dependabot[bot]" ] && [ "$author_email" = "$DEPENDABOT_EMAIL" ]; then
    echo "Skipping Dependabot commit $sha ($subject)"
    continue
  fi
  ok=0
  while IFS= read -r value; do
    # The value must be one name and one address: `Name <address>`, with the
    # address exactly the author's. A suffix test alone also accepts a value
    # carrying two addresses, a value with no name, and `<>` for an author
    # with an empty address.
    suffix=" <$author_email>"
    if [ -n "$author_email" ] && [[ "$value" == *"$suffix" ]]; then
      name="${value%"$suffix"}"
      if [ -n "$name" ] && [[ "$name" != *"<"* && "$name" != *">"* ]]; then
        ok=1
      fi
    fi
  done < <(git log -1 --format='%(trailers:key=Signed-off-by,valueonly,separator=%x0A)' "$sha")
  if [ "$ok" -ne 1 ]; then
    echo "::error::Commit $sha ($subject) has no Signed-off-by line matching its author <$author_email>."
    fail=1
  fi
done
if [ "$fail" -ne 0 ]; then
  if [ "$EVENT_NAME" = "merge_group" ]; then
    count=$(printf '%s' "$commits" | grep -c . || true)
    if [ "$count" = "1" ]; then
      sha="$commits"
      subject=$(git log -1 --format=%s "$sha")
      if [[ "$subject" =~ \(#[0-9]+\)$ ]] && git log -1 --format=%B "$sha" | grep -q "^Signed-off-by:"; then
        echo "merge_group squash build: skipping the synthetic commit $sha; the original commits were verified at pull_request."
        exit 0
      fi
    fi
  fi
  echo "Fix with: git rebase --signoff $BASE && git push --force-with-lease"
  exit 1
fi
echo "All commits are signed off."
