# ml-siliconcordat (not deployed)

Separate Cloudflare Worker config for a future **siliconcordat.com** bundle: Moissanite Labs pages at `/` and `/ml`, and a path-rewritten Weft mirror at `/weft`. The live w3ft.org Worker **`ml-weft`** (`wrangler.jsonc`) is unchanged. The worker also redirects `www.siliconcordat.com` to the apex, `weft.siliconcordat.com` under `/weft`, and `/w3ft` paths to `/weft`, with 301 for GET and HEAD and 308 for other methods.

Pinned sources live in [`sources-manifest.json`](sources-manifest.json):

| Input | Pin |
|-------|-----|
| Weft `site/` | `weft.site_tree`, the git tree hash of `site/` on this repo |
| Public lab `docs/` | `lab_site.sha` on [Moissanite-Labs/.github](https://github.com/Moissanite-Labs/.github) |

The Weft pin is a tree hash, not a commit SHA, so a squash merge that keeps the same `site/` tree still satisfies the check. A change under `site/` moves the tree, so the same pull request must move `weft.site_tree` to the new value (`git rev-parse HEAD:site` after committing the `site/` change; the manifest sits outside `site/`, so editing it does not move the tree again). Without that step the `siliconcordat-bundle` check fails at the build step. The build copies `site/` into `dist/weft` only after `HEAD:site` equals the pin and the working tree under `site/` is clean. A local edit, an untracked or ignored file, or an assume-unchanged or skip-worktree flag under `site/` fails the build. Manifest fields `weft.repo` and `weft.site_path` are read by nothing; the build hardcodes `site/`. The lab repo value gets `.git` appended before cloning.

The copy skips six retired paths, everything under `data/`, `assets/shaders/`, and `assets/workers/`, and everything under `lab/field/`. None of those exist under `site/` today. Rewriting covers `.html`, `.css`, `.js`, `.json`, and `.svg` files, extensionless files, and `_headers`. Quoted root paths move under `/weft` only for `/`, `/#...`, `/assets`, `/papers`, `/widgets`, `/favicon.svg`, `/og.png`, and `/404.html`. `https://w3ft.org/...` becomes `https://siliconcordat.com/weft/...`. Other files copy byte for byte.

## Rebuild `dist/`

From any commit whose **`site/` tree** equals `weft.site_tree`, with a clean `site/` working tree (the build compares `HEAD:site` to the pin and fails if they differ):

```bash
python3 -m unittest discover -s scripts -p test_build_siliconcordat_bundle.py
python3 -m unittest discover -s scripts -p test_verify_siliconcordat_bundle.py
python3 scripts/build_siliconcordat_bundle.py
python3 scripts/verify_siliconcordat_bundle.py
node --test workers/test_siliconcordat.mjs
```

The build deletes the whole `dist/` first, copies the Weft mirror, then clones `.github` at the lab pin into `.cache/` (gitignored) and copies three lab files plus one directory into `dist/`: `index.html`, `styles.css`, `ml/index.html`, and `assets/`. Other files under the lab `docs/` do not reach `dist/`. A failed clone or copy leaves a partial `dist/` with no lab pages. A cached lab checkout is reused when `.cache/siliconcordat-lab/<sha>/docs/index.html` exists, with no check of the other copied files. Nothing under `dist/` is committed.

Verify checks retired paths, unprefixed `/assets` and `/papers`, the `_headers` catch-all, lab colour tokens, and lab hrefs. It does not check the pins, the lab `assets/`, or `/widgets` and favicon rewrites, and it passes with no lab `index.html` or `ml/index.html` present. A missing `styles.css` raises a traceback instead of a verify failure.

Local preview (optional, does not publish), after a build:

```bash
npx wrangler@4 dev -c wrangler.siliconcordat.jsonc
```

Do not run `wrangler deploy` for this worker until the owner attaches hostnames. No DNS or custom-domain routes are configured in `wrangler.siliconcordat.jsonc`, but it sets `workers_dev: true`, so a deploy would publish on a workers.dev address with no hostname attached. The live `ml-weft` config sets `workers_dev: false`.
