# Clean rebuild migration — p3-CONTENT-gen

Owner instruction 2026-12-21: clean the repo completely, combine old+new,
rebuild from scratch, optimise weekly posting across all platforms, delete
everything unused.

## Audit (main ac6966b, 2026-12-21, GitHub API tree; lower-bound counts)

Audit was interrupted by a GitHub 429 rate limit, so counts are lower bounds
(some brand_assets subdirs unlisted). No old code was executed.

| Area | Files ≥ | Bytes ≥ | Verdict |
|---|---:|---:|---|
| output/ (generated packs/media) | 424 | 668 MB | DELETE — generated, lives on engine-state/history |
| content_generator/ (old engine) | 248 | 3.0 MB | DELETE after adapter live-tests (see below) |
| tests/ (old) | 194 | 1.4 MB | DELETE old, keep engine_v2 tests (54) |
| brand_assets/ | 62+ | 67 MB | KEEP — real jar photos, fonts + licences |
| music_library/ | 8 | 17 MB | DELETE unless a kept adapter uses it (none does) |
| engine_v2/ | 14 | 47 KB | KEEP + evolve into the single engine |
| .github/workflows (11) | 11 | 76 KB | REPLACE with daily.yml + ci.yml |
| config/ | 9 | 14 KB | KEEP verified_facts + publishing_pause only |
| docs/ + root *.md | ~25 | ~90 KB | DELETE stale; KEEP README, SECURITY, NOTICE |
| scripts/, hero_videos/, .agents/, misc | ~10 | — | DELETE one-offs |

Total ≥1,009 files / ≥756 MB → keep ≥82 files (mostly brand assets) +
unified engine (28 files, 388 KB incl. tests/workflows/config).

## Backup / rollback (do FIRST, before any deletion)

- Rollback point: main `ac6966bec277424bac89d913578b8bc37ccf367b`.
- Branch `backup/pre-clean-rebuild-2026-12-21` created at that commit
  on 2026-12-21 and verified (object SHA = ac6966b).
- Rollback = reset main to backup branch / revert the clean-rebuild PR.
  State branch `engine-state` is untouched by this migration.

## Unified engine (this package)

`engine_v2/` is now the single engine: weekly planner (7-day pillar
rotation, platform slots/formats IST), daily pack builder, verified-fact /
anecdote / price / formula gates, 30-day dedup, idempotency, state machine
(held ≠ failed), kill switch, persistent checksummed state, real HTTP link
checker (web-verified vs app-link distinct), daily+weekly reports, honest
learning gate (collect-only <30 eligible samples), publish interface.

Platforms: Instagram, Facebook, Threads, YouTube Shorts, LinkedIn —
1 idea/day, 1 piece/platform/day, no daily approval.
Threads/YouTube: auth-held by owner choice, secrets not wired.
Dry-run is default; live requires explicit --live + configured env.
Missing env/media -> held auth_held/safety, never fake-published.

## What is NOT proven yet (do not delete old publishers before this)

- Instagram/Facebook adapters: Graph v24.0 flow ported 2026-12-21 from old
  meta_graph/instagram/facebook code read via GitHub API (IG container ->
  poll FINISHED -> media_publish -> permalink; FB page-token resolve ->
  /photos). Mock-tested (57 tests). NOT live-proven: secret values exist
  only in GitHub Actions and no media_url pipeline is wired in the daily
  workflow yet, so live IG/FB holds safety_gate:media_url_required until a
  public media URL source is configured and a watched first run succeeds.
- LinkedIn adapter: implemented, mock-tested only.
- Secret NAMES matched 2026-12-21 to old daily.yml references:
  INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_ACCOUNT_ID,
  FACEBOOK_PAGE_ACCESS_TOKEN, FACEBOOK_PAGE_ID, LI_API_ACCESS (mapped to
  LINKEDIN_ACCESS_TOKEN), LI_AUTHOR_URN. Values were never read.
- Deletions: connector snapshot push cannot delete files and delete_file is
  one file per approval, so the >=927-file delete manifest cannot be landed
  through the connector. Owner must run the deletion in a local clone
  (script in PR description) or grant broader access. Workflow files also
  cannot be pushed (app lacks workflows permission, 403).
- First live run is a test, not proof. Verify each link by opening it.

## Landing sequence (one PR, checks green, no bypass)

1. Create backup branch at ac6966b.
2. Confirm secret names; live-test LinkedIn, then IG/FB media adapter.
3. Push unified engine + daily.yml/ci.yml (workflow files need owner add
   or app `workflows` permission — 403 previously).
4. Delete manifest paths (below) in the same PR; CI must stay green.
5. Merge; verify main tree, paused:false, one dry-run, then first live
   slot watched with link checks. Old workflows must not run in parallel.

## Delete manifest (paths)

output/, content_generator/, music_library/, hero_videos/, scripts/,
docs/, .agents/, pb_content_generator_feed.py, verify_refactor.py,
founder_policies.yaml, requirements.txt (stdlib-only now; pytest in CI),
.last_run, config/{api_versions.py,brand_config.py,instagram_pause.json,
provider_routing.json,shopify_prices.json,trial_diwali_push.json,__init__.py},
root docs except README.md/SECURITY.md/NOTICE-youtube-agent.md,
tests/ except test_engine_v2_*.py + test_unified_weekly.py,
.github/workflows/ except new daily.yml + ci.yml (+ dependabot.yml keep).

Keep: engine_v2/, brand_assets/ (incl. font licences), config/
verified_facts.json + publishing_pause.json, README, SECURITY, NOTICE,
.gitignore, .github/dependabot.yml.
