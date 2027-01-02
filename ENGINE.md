# Pure Pantry content engine — architecture map

One lean engine (`engine_v2/`), one core idea per day, native versions for
Instagram, Facebook, Threads, YouTube Shorts and LinkedIn. Fully
autonomous by owner decision (2026-12-19): **no daily human approval
gate**; safety gates and the kill switch replace it. Threads/YouTube are
auth-held by owner choice and reported as held, never failed.

## Roles (reel-inspired, kept lean)

| Role | Module | Notes |
|---|---|---|
| Orchestrator | `engine_v2/cli.py`, `runner.py` | daily/weekly/research/video entrypoints, dry-run default |
| Research | `engine_v2/research.py` + `config/research_seeds.json` | manual provenance-tagged seeds only; no scraping, no invented competitor claims; stale/future/fact-failing seeds rejected with reasons |
| Copywriter | `engine_v2/ideas.py`, `adapters.py` | verified-facts idea bank + platform-native transforms |
| Video editor | `engine_v2/video.py` | 1080x1920 caption scenes over owner-approved jar photos only, ffmpeg, dry-run default; failure = held reason, never blocks daily image publish. No Remotion/AI packaging |
| Reviewer | `engine_v2/facts.py`, `brand.py` | one verified-facts allowlist (`facts.VERIFIED_FACTS`, mirror `config/verified_facts.json`); Ultra Blend 80% Arabica / 20% chicory; no invented anecdotes/prices |
| Publishing | `engine_v2/publishers.py`, `media.py` | official APIs, approved-media JPEGs pinned by commit, fail-closed media hold |
| Status pipeline | `engine_v2/state.py`, `status.py`, `report.py`, `weekly.py` | idea -> generated -> safety_checked -> scheduled -> published -> link_verified, held/failed explicit; board in daily/weekly reports, no Notion dependency |

## Rules that do not change

- Kill switch: `config/publishing_pause.json` `paused:true` or env
  `PUBLISHING_PAUSED=true` stops all publishing instantly.
- Exactly 1 gate-passing piece per platform per day; 30-day dedup;
  formula caps; held is not failed; a link is verified only after it is
  actually checked (web-verified vs app-link-failing reported separately).
- Every caption carries exactly one CTA (`adapters.PLATFORM_CTAS`, restored
  2026-12-25): Instagram/LinkedIn invite cafes/retailers to comment
  LINK; Facebook/Threads/YouTube link the shop with UTM tags. The CTA
  is independent of the learning variant (empty below 30 samples, which is
  why 24-25 Dec captions had none) and makes no income/automation promise.
- Learning is collect-only until 30 eligible samples with meaningful reach.
- Weekly honest review (owner-approved 2027-01-02): Wednesday's core
  idea uses `engine_v2/honest_review.py` — founder voice, one strength
  plus one honest limitation, SKU rotating weekly, MRP from
  `facts.SKU_MRP`, AI-visual/voice disclosure, 3-5 hashtags, same one
  CTA and safety gates. No fake AI customer testimonial: first-person
  trial/review phrasing is held by `facts.validate_text`. Other days
  are unchanged.
- Only two workflows: `.github/workflows/daily.yml` (09:53 IST slot,
  weekly plan Mondays) and `ci.yml`. No parallel engine, no shadow mode.

## Intentionally not added

- **Notion pipeline / Remotion / agent swarm**: extra dependencies and
  cost for a 1-idea/day system; the state machine + status board and the
  ffmpeg reel plan cover the same jobs leanly.
- **Human approval checkpoint**: removed by owner decision in favour of
  autonomous publishing with safety gates; re-adding it needs a new
  owner decision.
