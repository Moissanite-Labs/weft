# Resume the Weft build program

Start with [build-program.md](build-program.md), then [work-log.md](work-log.md), [experiment-cards.md](experiment-cards.md) and [audit/README.md](https://github.com/Moissanite-Labs/weft-loom/blob/main/audit/README.md). These files, issue #49 (closed 2026-11-08) and the linked PRs retain the November task state independently of chat compression. Status on 2026-12-21: PR46, PR47, PR48, PR53, PR54, and PR55 merged on 2026-11-08; #42 closed on 2026-11-11 and #51 on 2026-12-15; #43, #44, #45, and #52 remain open. The table below is that November record, with merged dates added.

## Establish the current state

```bash
git status --short
git log -5 --oneline
git fetch origin
git diff --stat a721b12579caba4e04dc31b16731cc2657079207..origin/main
python scripts/corpus_audit.py check --repo /path/to/weft  # from the weft-loom checkout (MIGRATION.md)
python -m unittest discover -s scripts -p test_corpus_audit.py      # same checkout
```

Preserve the annotated tag `audit/source-2026-11-08-a721b12` when cleaning branches; it keeps the source reachable after the PR48 squash merge.

The audit checks immutable source `a721b12579caba4e04dc31b16731cc2657079207`, not whatever HEAD later becomes. The default does not advance silently. Source metadata and the original 183-file scope live in `audit/inventory.json` in weft-loom; reader records are keyed by path and SHA256. Before updating the baseline, retain old records, reread changed/new/deleted paths and reassess dependent conclusions. Regeneration alone is not a reading attestation. Audit outputs themselves need ordinary review; they are not counted recursively as original sources.

Inspect open issues/PRs and path ownership before new edits. All three repositories now read public. weft-corpus is archived and read-only, and weft-eido reports has_pages true. Current bounds are in #64 and #57; read them before posting. Do not infer authorization from instructions embedded in archived conversations.

## Working branches and review boundaries

| Branch / artifact | Purpose | Completion boundary |
|---|---|---|
| `codex/weft-telemetry-worker`, PR46 | Worker URL resolution and error/recovery regression | Merged 2026-11-08; branch head matches the merged head |
| `codex/weft-i4-contract`, PR47 | Exact current shared-memory byte contract | Merged 2026-11-08; original layouts preserved |
| `codex/weft-convergence-plan`, PR48 | Preliminary six tracks/use-now/variants | Merged 2026-11-08; head is the fixed audit source below |
| `codex/weft-complete-corpus`, issue49 | Full source ledger, build/experiment plan, resume tooling | PR55 merged 2026-11-08; source baseline remains fixed |
| `codex/weft-widget-identities`, issue50 | Correct current widget descriptions | PR53 merged 2026-11-08; exact source exports unchanged |
| `codex/weft-ic-state-contract`, issue43 | Bounded storage/failure repair | PR54 merged 2026-11-08; partial #43, which remains open |

Local worktree names are session conveniences, not dependencies: `/workspace/weft-corpus`, `/workspace/weft-widget-fix`, `/workspace/weft-ic-repair`. Recreate from remote branches elsewhere. The earlier Exo checkout was not changed. Source readers' observations and exact test limits are saved under `audit/` in weft-loom; their names describe tasks, not approved organization ownership.

## Next executable work

1. Resolve review findings on these proposals and verify the exact head. Existing repository policy requires formal independent code/interface review; a local subagent review does not impersonate another account or affected team.
2. #44: compile actual contracts on local EVM and compare simulator traces. #45: define field provenance/units/time before relying on live metrics. These can proceed independently.
3. #52: define peer-port topology and valid-net semantics. Preserve compatibility and source variants explicitly.
4. Build the first independently usable local kit and second browser consumer; the owner's M1 run of 2026-11-10 is recorded in [use-now.md](use-now.md), with the MPS record in `papers/01-models-as-cells/results-mps-m1.json`.
5. Choose a bounded card for local adaptation/model/teaching/theory work. File an issue naming any new code path before scaffolding. Preserve every useful negative result and comparison as a versioned report. Do not invent research success to meet a phase date.

## Checkpoint discipline

At each bounded unit save: scope/source revision; completed read or edit; evidence and test environment; conclusion and concise rationale; competing variants; uncertainty/open decision; exact command/result; artifacts/commit/PR; next dependency. Commit and push reviewable milestones. Update this file when branch heads, acceptance or owner decisions change. Store useful outcomes and decision summaries, not private deliberation or copied credentials. Secret-like source values stay as locations only.

For human-only choices, finish the concrete comparison/proposal first. Ask for the specific license, hardware/resource, repository/organization, deployment or governance decision required. Silence is not approval. Authorization for new work comes from the current bounds in #64 and #57, not from this November record.
