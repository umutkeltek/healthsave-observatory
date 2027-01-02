# Contributing to HealthSave Observatory

Thanks for your interest. The protocol and client libraries are licensed under Apache-2.0.
The product core is licensed under the Elastic License 2.0. Before contributing,
skim [`LICENSING.md`](./LICENSING.md) so you know which license your change falls under — it's
determined by the path you touch.

## Developer Certificate of Origin (DCO)

We use the **DCO**, not a CLA. It's lightweight: you certify you wrote the patch (or have the right
to submit it) and agree it's contributed under the license of the path it touches. Sign off every
commit:

```
git commit -s -m "your message"
```

This appends a line:

```
Signed-off-by: Your Name <your.email@example.com>
```

By signing off you agree to the DCO (https://developercertificate.org/). Unsigned commits will be
asked to amend with `git commit --amend -s`.

> A **CLA is not required today.** One may be introduced **only if** the core later moves to an
> AGPL-3.0 + commercial dual-license (a CLA is what would let the maintainers offer commercial
> exceptions). If that happens it will be announced clearly and in advance.

## Ground rules that keep the architecture honest

This repo enforces its boundaries with tests — respect them or CI goes red:

- **The v1 ingest contract is frozen.** Never change the shape of `/api/apple/batch`,
  `/api/apple/status`, or `/api/health`, or the OpenAPI lock for them. New client-facing surfaces
  go under `/api/v2/`.
- **DB access lives only in `packages/py/storage/`.** Nothing else imports `sqlalchemy`.
- **Two brains stay separate:** `analysis/statistical/` computes findings (pure, no DB, no HTTP);
  `analysis/llm/` only narrates them.
- **Raw health rows never leave the host unless the person sends them.** Cloud egress carries only
  derived findings/aggregates, opt-in.
- Adding a `/api/v2/*` route changes the OpenAPI snapshot — regenerate the lock and confirm the
  diff is v2-only.

- **The v2 ingest wire (`POST /api/v2/apple/batch`) is stable as of Slice 7 of Plan 2026-09-03.**
  Schema-version=2 endpoints (sample identity, interval bounds, per-sample unit, motion context,
  deletions) are additive over the v1 frozen surface. v2 may evolve **within reason** for the next
  two minor server releases (an additive field here, a new top-level deletion reason there), then
  it freezes. New sample-key additions require (a) updating `contracts/json-schema/V2AppleBatchPayload.json` (+ `V2Sample.json`, `V2Deletion.json`)
  via `make -C datahub regen-v2-schemas`, (b) updating `contracts/v2-ios-headers.json` if a new
  header is added, and (c) updating both client mirror fixtures — the byte-equal mirror gate
  (`tests/contract/test_ios_v2_headers_in_sync.py`) makes drift loud at commit time.

See `AGENTS.md` and `CLAUDE.md` for the full boundary rationale and the guard tests that enforce
each rule.

## Workflow

1. Discuss non-trivial changes in an issue first.
2. Test-driven where it applies: a failing test, then the fix, then refactor.
3. `ruff format` + `ruff check` must pass; add/adjust tests; keep `docker compose up -d` working
   with zero config beyond `.env`.
4. Open a PR with signed-off commits and a clear description of what changed and why.

By contributing, you also agree to the [`TRADEMARK.md`](./TRADEMARK.md) policy — contributions do
not grant any right to use the project's marks for your own products.
