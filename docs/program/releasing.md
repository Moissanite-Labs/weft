# Releasing and archiving on Zenodo

The owner approved Zenodo records for ML Weft on 2026-11-09, effective once the repository is public. The
repository is public. As of 2026-12-21 there is no GitHub release and no DOI in any paper front matter,
`CITATION.cff`, or `README.md`, so the records are not minted yet. This page is the checklist. Every step
that publishes something is an owner action. Zenodo records cannot be deleted once published,
only superseded by new versions, so check each one before pressing Publish.

There are two kinds of record:

| Record | What it holds | Licence | How it is made |
|---|---|---|---|
| **Software** | An archive of this repository at a release tag | Apache-2.0 (docs inside it CC BY 4.0, see `NOTICE`) | Zenodo's GitHub integration, from a GitHub release. Metadata from [`.zenodo.json`](../../.zenodo.json). |
| **Papers 0–2** | Each paper's PDF, one record per paper | CC BY 4.0 | Uploaded as a *preprint*. Metadata from `scripts/zenodo_metadata.py papers`. |

Each record gets a *concept DOI* (all versions) and a *version DOI* (this version). Cite the concept DOI unless a
specific version matters. The creator on every record is Ahraz Arifuddin. The creator list lives
in `.zenodo.json` and `CITATION.cff`, and CI checks that the two agree (`python3 scripts/zenodo_metadata.py --check`).

## What the archive holds

The software record archives the whole repository at the release tag, the same files anyone can see on GitHub. The
owner decided on 2026-11-08 that the exported widgets in `site/widgets/` stay in their original form; `NOTICE` names
the Google-hosted modules and fonts they load at runtime, which are not part of the archive. `weft-corpus` is not
archived: it holds raw session transcripts. To leave a path out of future archives, add it to `.gitattributes` with
`export-ignore`. No `.gitattributes` file is tracked yet, so the first exclusion creates it.

## Steps

1. **Repository is public.** Done. The Zenodo GitHub integration only archives public repositories.
2. **Enable the repository** in Zenodo under *Account → GitHub* (the organisation is already connected). Do this
   before creating the release: Zenodo only sees releases published after the switch is on.
3. **Tag and release** from `main` on GitHub, for example `v0.1.0`, with short release notes. Zenodo mints the
   software DOI within a few minutes. Check the record's files, creators and licence, then note its concept DOI.
4. **Write the paper metadata** with the software DOI linked:

   ```bash
   python3 scripts/zenodo_metadata.py papers --software-doi 10.5281/zenodo.NNNNNNN --out zenodo-papers
   ```

   This writes one JSON file per paper (title, abstract, version, date, keywords, licence, and links to the w3ft.org
   page, the commit the paper describes and the software record). `_file` names the PDF to upload. Use it with the
   Zenodo API, or copy the fields into the upload form. The output is not committed.
5. **Decide where each paper DOI appears, then upload Papers 0, 1 and 2.** The BibTeX sits in both templates:
   `papers/templates/site-paper.html` and `papers/templates/print-paper.html` each hold one `{{bibtex}}`, and
   `common_fields()` feeds both. So a `doi:` field plus a rebuild changes the printed PDF, not only the web page.
   The papers owner picks one route before any upload or rebuild:

   - **DOI inside the PDF.** Reserve the edition DOI in the Zenodo draft before rendering
     (https://help.zenodo.org/docs/deposit/describe-records/reserve-doi/). Put that DOI in the front matter,
     build the chosen edition, and hash-match the exact hosted and uploaded file before publishing. The deposited
     file, the hosted file, and the paper source must describe the same edition.
   - **The current edition stays frozen.** Do not add `doi:` and rebuild at the same `version`. The PDF name comes
     from the version, so the rebuild overwrites the current filenames with different bytes from the deposited
     edition. `--no-pdf` does not avoid this: the front matter change moves the paper source hash, the carried
     manifest entry keeps the old hash, and `--check` then fails. Put the DOI in a site-only citation field
     instead and leave the PDF untouched. That field does not exist yet. A regenerated paper belongs under a new
     edition label.

   Then upload each paper as *Publication → Preprint* under CC BY 4.0, one record each. Check the preview, then
   publish.
6. **Record the DOIs in the repository** in a pull request, by the route chosen in step 5. On the DOI-inside-the-PDF
   route, `doi:` in each paper's front matter is a bare DOI such as `10.5281/zenodo.1234567`, without the resolver
   prefix, and the rebuild in step 5 is the edition that gets deposited. On the frozen route, no `doi:` rebuild
   happens at the current version. Either way, add the software DOI badge to `README.md` and `doi:` to
   `CITATION.cff`.

## Later versions

- **Software:** each new GitHub release becomes a new version of the same software record automatically.
- **Papers:** when a paper's `version` changes, open its Zenodo record and choose *New version*, upload the new PDF and
  regenerate the metadata with step 4. Don't create a fresh record, or the concept DOI splits.
