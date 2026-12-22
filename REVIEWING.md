# Reviewing changes to weft

Moissanite Labs sorts every change into one of three lanes by the paths it touches, and reviews each lane against its
own checklist. The plan and the reasons are in
[Moissanite-Labs/siliconcordat#13](https://github.com/Moissanite-Labs/siliconcordat/issues/13).

| Lane | What | Where |
|---|---|---|
| **build** | code, CI, the site, deploys, papers and their build, program documents | this repository |
| **record** | experiment records, audits, incident write-ups | [weft-loom](https://github.com/Moissanite-Labs/weft-loom) `experiments/`, `audit/`, `incidents/` |
| **idea** | design notes, backlogs, proposals | [weft-loom](https://github.com/Moissanite-Labs/weft-loom) `notes/` |

Everything in weft is build lane. The lane check in CI (`scripts/check_lanes.py`) reads the tracked tree and fails
on six directories: `docs/program/experiments/`, `docs/program/audit/`, `experiments/`, `audit/`, `incidents/` and
`notes/`. It also fails on a new file in `docs/design-notes/`. Two design notes stay here because papers, the site
self-test or the README cite them by path: `apple-silicon-dissipative-swarm.md` and `constitution-vs-contract.md`.
A record outside those paths passes the check, so a reviewer can still see one. Ask for it to move to weft-loom and
review the code on its own.

## Build lane checklist

A build change is ready when:

1. **It does what it says.** The description names the behaviour change and links the issue.
2. **A test covers it.** The test fails without the change. Run it, or say which CI job ran it and on which head.
   A docs-only change names the code path or record it was checked against instead.
3. **CI is green on the exact head.** `git status --porcelain` is empty after the tests.
4. **Every commit is signed off** (DCO), with the sign-off address equal to the author address. The check skips
   merge commits, Dependabot commits on a Dependabot pull request, and the synthetic squash commit in the merge
   queue.
5. **Claims match the code.** If a doc, the README, the site or a paper states a capability, the code path enforces
   it. A stated rule is not a checked rule.
6. **Scope is one change.** Unrelated commits or files are split out.

Request changes for a defect against this list. Leave a comment, not a blocking review, for style, naming, wording
and follow-ups.

## Papers

Papers are reviewed as build changes. CI checks the numbers in papers 01 and 02
(`papers/01-models-as-cells/experiments.py --check`, `papers/02-checkable-computation/experiments.py --check`).
Paper 00, the overview, has no `experiments.py`, so its numbers rest on review. `scripts/build_papers.py --check`
checks that paper HTML is current and PDFs were built from current sources. It does not check numbers. A claim in a
paper needs a passing check or a cited record in weft-loom.

## Merging

The author does not merge their own pull request. That is a stated rule, and no setting enforces it. Protect main
requires one approving review, approval after the last push, resolved review threads, linear history and the
`verify`, `telemetry-browser`, `dco` and `papers` checks. Stale reviews are dismissed on push. Code owner review
is not required, so a second maintainer can approve. The ruleset copy in `.github/rulesets/main.json` also names
a bypass actor (repository role 5, pull request mode); the live ruleset is the setting that counts, and the file
is a copy. Pull requests land through the merge queue, which rebases.
