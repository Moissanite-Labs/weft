# Security policy

## Reporting a vulnerability

Please **do not open a public issue** for security problems.

Report privately through GitHub: **Security → Report a vulnerability** on
[Moissanite-Labs/weft](https://github.com/Moissanite-Labs/weft/security/advisories/new).
If you cannot use GitHub, email **security@w3ft.org**.

Include what you found, how to reproduce it, and what an attacker could do with it.
We aim to acknowledge reports within 3 working days and to agree on a disclosure
date with you. We are happy to credit you in the advisory.

## Scope

In scope:

- Code in `weft/runtime/`, `scripts/`, `site/`, `workers/`, `tools/`, `papers/` (the experiment and reference
  scripts CI runs) and `.github/scripts/` (the DCO check).
- The w3ft.org website and its deploy configuration (`wrangler.jsonc`, `.github/workflows/`).
- The siliconcordat worker and its configuration (`workers/siliconcordat.mjs`,
  `wrangler.siliconcordat.jsonc`). That configuration binds no custom domain yet.
  A flaw in the worker still counts, so it can be fixed before it serves one.
- Reports for Moissanite-Labs/weft-eido use the private reporting link in that
  repository. Its scope is not stated here yet.
- Ways the safety predicates in `weft/runtime/invariants` can be bypassed by an input
  the tests do not cover. These count as security bugs here, not just correctness bugs.

Out of scope:

- The design corpus in [Moissanite-Labs/weft-corpus](https://github.com/Moissanite-Labs/weft-corpus). It is a
  preserved record of design conversations and contains example code that was never meant to run as is.
  That repository is archived, so its own private reporting route is closed.
  Problems in it are welcome as ordinary issues here.
- The Solidity drafts in `weft/runtime/ledger/`. They are research drafts that are not
  deployed anywhere, so please report findings as ordinary issues.

## Things to know

- Weft has **no token and nothing deployed on any blockchain**. Anyone claiming
  otherwise is not us. Please report impersonation to security@w3ft.org.
- Nothing in this repository needs real keys to run or test. Two places read
  real credentials when they run for real. The deploy workflow reads the
  Cloudflare secrets `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. The
  gateway reads a signing key from an environment variable,
  `WEFT_GATEWAY_PRIVATE_KEY` by default, and refuses non-localhost RPC
  endpoints unless `allow_remote=True`. Never commit keys or tokens,
  including test ones.
- Dependabot version updates run monthly from `.github/dependabot.yml`.
  That is not a vulnerability alert. Report a known vulnerable dependency
  the same private way as any other finding.
