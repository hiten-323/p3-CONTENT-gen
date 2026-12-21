# engine_v2 — shadow-mode content engine core

Clean rebuild of the Pure Pantry daily content engine, running in **shadow
mode only**. It builds and validates the daily pack (1 core idea, one native
piece per platform: Instagram, Facebook, Threads, YouTube Shorts, LinkedIn)
and **cannot publish**: there is no publisher, the constructor refuses one,
and `publish()` holds scheduled pieces with reason `shadow_mode`. The current
autonomous engine is untouched and keeps publishing.

## Design rules (fail-closed)

- State machine: `generated -> safety_checked -> scheduled -> published ->
  link_verified`, or `held` (intentional: shadow, kill switch, timed slot,
  daily cap, auth held, dedup, safety) / `failed` (real error). No transition
  skips `safety_checked`; held is never reported as failed.
- Kill switch honoured: `config/publishing_pause.json` `paused: true` or env
  `PUBLISHING_PAUSED=true` holds the whole pack.
- Caps: one idea/day, one piece/platform/day. Idempotency keys
  (sha256 of date|idea|platform) make reruns return the existing piece.
- 30-day dedup on the core hook (token similarity >= 0.8).
- Verified facts only (`facts.py`): Ultra Blend is 80% Arabica / 20% chicory;
  70/30, chicory-free and pure-coffee claims for Ultra are rejected; any
  price that is not an owner-confirmed MRP is rejected; invented anecdotes
  (family/customer/dated scenes) are rejected.
- Formula caps: <= 200 words, <= 8 hashtags; nothing is mandatory.
- Link verification (`verify.py`) requires an injected checker to actually
  open the URL and confirm the platform host before `link_verified`.
  Web-verified and app-deep-link state are separate fields.
- `report.py` builds the daily report and compares shadow output against
  old-engine records (shadow_mode holds count as would-publish).

## Daily shadow wiring (owner-approved 2026-12-21)

- Workflow `.github/workflows/engine-v2-shadow.yml` runs daily 06:30 UTC
  (12:00 IST, after old generation/publish slots) plus manual dispatch.
  Least privilege (`contents: write` only, for state commits), concurrency
  guard, 10-minute timeout, no platform credentials/secrets, never calls
  old publish paths, fail-closed with no retry loop.
- Persistent state: repo-committed `engine_v2/state/shadow_state.json`
  (schema-versioned, SHA-256 checksummed, atomic replace) plus human
  reports in `engine_v2/state/reports/YYYY-MM-DD.md`. Same-day reruns are
  idempotent; corrupted state fails closed and is never overwritten.
- Idea source: old engine's daily pack read-only when present; otherwise a
  deterministic verified-facts-only fallback bank (`ideas.py`, no LLM).
  Caller-supplied hook/body still supported via the runner CLI.
- Real link checker (`http_checker.py`): opens old-engine URLs over HTTPS,
  allowlisted platform hosts only (SSRF-safe, redirect-validated, timeout
  and byte caps, no cookies/credentials). Reports web_verified /
  invalid_link / unreachable; HTTP cannot prove in-app deep links, so app
  link is always `app_link_unverified` from this checker. A repo flag
  alone is never verification.

## What shadow mode does not do

No publishing, no platform credentials, no media rendering, no LLM calls.
Shadow days accumulate only from successful daily workflow runs; cutover
still requires the criteria below and explicit owner approval.

## Cutover criteria (owner decision, not automatic)

1. >= 14 consecutive shadow days with a pack built every day and zero
   safety-gate escapes (no invented fact/price/anecdote reaching scheduled).
2. Shadow-vs-old comparison agrees on published/held/failed bucket for
   >= 95% of platform-days, with every disagreement explained.
3. Kill-switch, dedup, cap and idempotency behaviour observed correct in
   shadow logs at least once each (or covered by tests + one drill).
4. A real link checker wired and proven on live posts (web-verified vs
   app-link-failing distinguished) for >= 7 days.
5. Owner explicitly approves cutover; old engine stays as fallback for the
   first live week.

Tests: `tests/test_engine_v2_shadow.py`, `tests/test_engine_v2_wiring.py` (stdlib + pytest only; link-checker tests mock the opener, no live network).
