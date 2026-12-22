# Paper errata and status notes

Checked 2026-12-22 against `main` at `070fdef5`. Papers 0, 1, and 2 are
version 1.1, dated 2026-11-08 and 2026-11-09, and pinned to commit
`a18fc40e`. Their text is a dated record. This file lists where the
repository has moved since that pin. It does not change any paper. A new
paper version is the team's decision, tracked in issue #81.

## Paper 0, overview

- Section 4 says C reading the shared vectors is not shown, and names
  issue #42. Issue #42 closed on 2026-11-11. The C runner now reads
  `weft/runtime/invariants/vectors.json`.
- Section 4 says JavaScript passes the 6 weight-update vectors and Python
  passes all 12 shared vectors. The vector file now holds 38 cases:
  24 weight-update, 8 tension, and 6 royalty cases.
- Section 4 lists MPS measurements as not shown. Paper 1 now has a
  committed MPS results file. See the Paper 1 notes below.
- Section 6 says Eido demos run on w3ft.org. This repository has GitHub
  Pages off. The weft-eido repository has Pages on. Which address serves
  the demos is not stated in either repository file checked here.

## Paper 1, models as cells

- The status line and sections 5, 6, and 7 say Apple MPS results have not
  been measured. `01-models-as-cells/results-mps-m1.json` is committed on
  main. It records an Apple M1 Max, device `mps`, Python 3.14.6, and
  PyTorch 2.15.0, at commit `9323272d`. Issue #76, which asked for this
  baseline, is still open.
- Section 5.5 says the C test uses hand-written copies of 5 of the 6
  weight-update cases and does not read the JSON file. The C runner now
  reads `vectors.json`, and its test expects `total=38`.
- Section 5.5 counts 12 conformance cases. The file now holds 38 cases,
  counted above.

## Paper 2, checkable computation

- Section 8 names issue #66 for loop-back rewiring. Issue #66 closed on
  2026-11-09. The paper status line already says the three reducer
  defects are fixed in C3 version 2. The section text does not state the
  issue state.
- Issues #52, #67, and #77, named in sections 2, 6, 7, and 8, are still
  open. No change is recorded for those claims here.

## Checked and still matching

- All three papers are version 1.1, and version 1.0 and 1.1 PDFs for each
  are tracked under `site/papers/`.
- The licence statement in Paper 0 section 10 matches `NOTICE`: code
  under Apache-2.0, documents and papers under CC BY 4.0.
- `CODE_OF_CONDUCT.md` is byte-identical in weft, weft-eido, and
  weft-corpus: 5,475 bytes, SHA-256 prefix `87d2209ab893` in each.

## Proposals

1. Keep this file as the dated record between paper versions. Smallest
   slice: this file. Benefit: readers see what moved without a silent
   edit to a published version. Risk: the file goes stale. A date and a
   pinned commit at the top make staleness visible.
2. Report-only check: compare each paper status line against named
   results files and issue states, and print mismatches. Smallest slice:
   the MPS line in Paper 1 and issue #76. Benefit: the next drift is
   found by a check, not by reading. Risk: false alarms on dated text.
   Report only, with no build failure, keeps that cost low.
3. The team states in issue #81 whether the next versions fold in the MPS
   baseline and the 38-case vector count, or whether this file stands
   until Papers 3 and 4 land. Smallest slice: one status line in #81.
