# Production Readiness — release gate

Last reviewed: 2026-12-08
Scope: `p3-CONTENT-gen`, including the DeepSeek-first branch. This document is a
release checklist, not evidence that production has been approved.

## Release status

**Not production-ready for unattended expansion yet.** Existing safeguards are
substantial, but passing unit tests alone does not prove that live Meta/Shopify
permissions, media quality, cost ceilings, state persistence, or recovery work.

## P0 — must be closed before enabling or expanding unattended publishing

- [ ] **Paid LLM spend ceiling:** DeepSeek is paid/account-billed. The router records
  provider calls/tokens but does not enforce an owner-approved monetary ceiling.
  Agree a maximum daily and per-run spend, then implement a fail-closed budget
  guard using current account pricing and observed token usage. Never invent a
  free quota or assume a balance is unlimited.
- [ ] **Meta access and measurement:** verify the production token, required
  publishing and insights scopes, account linkage, token expiry/renewal owner,
  and a successful insights read-back. A successful publish without insights
  does not validate the learning loop.
- [ ] **Shopify attribution:** verify read-only access, order pagination,
  timezone boundaries, refunds/cancellations handling and a reconciled sample
  against Shopify admin. Keep attribution labelled day-level where post-level
  evidence is unavailable.
- [ ] **Real publish/read-back smoke test:** after approval, publish one
  explicitly approved test asset to the intended account, retrieve its platform
  permalink/media ID and insights, and verify the publish ledger and telemetry.
  Do not use a dry-run as proof of live publishing.
- [ ] **Alert delivery:** prove at least one actionable failure alert reaches
  the owner (not merely that an alert URL or SMTP secret exists).

## P1 — reliability and operational controls

- [ ] **State durability:** verify generated content, publish ledger, learning
  snapshots, provider usage and recovery artifacts survive a fresh GitHub runner.
  Confirm commits/pushes are atomic enough that morning/evening slots never read
  a partial or stale generation.
- [ ] **Idempotency and duplicate protection:** test concurrent dispatch, timeout
  after remote acceptance, retries, partial platform success and recovery. A
  retry must reconcile an existing remote post before attempting a second post.
- [ ] **Bounded paid calls:** cap retries/model attempts and set an explicit
  owner-approved DeepSeek budget before unattended operation. Provider fallback
  must not turn a single logical generation into an unbounded paid cascade.
- [ ] **Timeout/recovery:** test provider timeouts, HTTP 429/5xx, malformed JSON,
  empty media, stale locks, interrupted commits and runner cancellation.
- [ ] **Observability:** report per-run provider/model, calls, prompt/completion
  tokens, duration, failure category, media-provider result, editorial
  disposition, publish attempt/result, permalink and attribution freshness.
  Never log secrets or full sensitive payloads.
- [ ] **Dependency and workflow security:** pin critical GitHub Actions to
  immutable SHAs where practical, review dependency update PRs, keep workflow
  permissions least-privilege, and ensure fork PRs cannot access secrets.
- [ ] **Repository state hygiene:** define retention for generated media, logs
  and state JSON; prevent oversized commits and stale generated assets from
  bloating checkout time.

## P2 — quality and learning evidence

- [ ] **Brand/product truth:** keep SKU-specific ingredient claims and approved
  packaging references enforced at prompt, validation and final publish gates.
- [ ] **Media acceptance:** test rendered files for dimensions, duration,
  playable codec, audio levels, safe areas, text legibility and exact approved
  jar/label. A placeholder or static slideshow must never be reported as an
  AI-generated video.
- [ ] **Learning evidence:** verify non-zero and fresh insights are actually
  ingested before the optimizer is allowed to claim a winner. Missing metrics
  must remain unknown, not be converted to zero-performance conclusions.
- [ ] **Attribution evidence:** require a reconciled sample and minimum data
  coverage before optimizing content against revenue.
- [ ] **Human review fallback:** if evidence is stale, editorial score is
  missing, brand checks fail, or visual scoring cannot run, hold the asset
  rather than publishing by default.

## Video cost policy

Remote AI-video adapters are intentionally disabled unless the provider's
zero-cost entitlement, sustainable volume and commercial-use licence have been
verified. Hugging Face credentials alone do not prove a free entitlement.
If no qualifying free provider is available, pause that video-generation step
and use only the already-approved local rendering fallback. Never silently
route video jobs to fal.ai, Higgsfield, WaveSpeed or another paid provider.

The image-generation cascade is a separate subsystem. Its configured fal.ai
image fallback can incur charges if the corresponding secret is present. Review
that secret and image-provider policy separately; this document does not
silently disable the existing image workflow.

## Safe acceptance sequence

1. Keep this work on the feature branch and the PR in draft.
2. Pass the complete offline regression suite, compilation, CodeQL and
   dependency/security checks.
3. Exercise provider, media, publishing and recovery paths with mocks/fixtures;
   do not make billable provider calls.
4. Close the P0 owner/account gates above.
5. Run a founder-approved, controlled live smoke test and verify platform
   read-back plus telemetry.
6. Only then consider merge/deploy or unattended publishing changes.

**Current scope restriction:** this audit does not authorize merging, deploying,
changing schedules, enabling publishing, changing production secrets, or making
billable live API calls.
