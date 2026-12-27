# Pure Pantry Content Engine (unified clean rebuild in progress)

Clean-rebuild PR: unified weekly engine in `engine_v2/`, migration/delete
manifest in `MIGRATION.md`. Old engine below remains live until workflow
replacement + deletions + IG/FB live proof land; do not run both in parallel.

---

# Purity Beans Growth Operating System

> **Prefer evidence over elegance.**
> **The simplest solution that measurably improves the business wins.**

An autonomous daily growth engine for [Purity Beans](https://p3online.in),
a premium instant-coffee brand by Pure Pantry Provisions. It generates,
publishes, measures, and learns on GitHub Actions.

## The daily loop

```
06:13 IST  GENERATE   insights + Shopify revenue → learn → generate content
                      → editorial 8.0 / viral 9.0 gates → images
                      → LinkedIn / Threads / YouTube (when the piece passes)
09:53 IST  MORNING    IG carousel + feed + Story + growth_reel + Facebook
21:53 IST  EVENING    IG reel_1 + Facebook mirror + evening YouTube Short
```

The engine publishes this schedule itself on GitHub Actions (`daily.yml`,
`retry-unposted.yml`). Two Instagram reels a day, spread apart: `growth_reel`
at 09:53 IST and `reel_1` at 21:53 IST (`reel_2` is retired). The times live
in `founder_policies.yaml` and `content_generator/core/reel_schedule.py`;
`tests/test_reel_policy_drift.py` fails if they drift from the workflow crons.

## Autonomous publishing control

Publishing is **on by default** (owner, 16 Nov 2026): every scheduled slot,
retry-unposted and publish recovery publish to every platform each day. The
`PUBLISHING_ENABLED` repository variable no longer gates anything.

- Pause every platform: set `config/publishing_pause.json` to
  `{"paused": true}` in a PR (or env `PUBLISHING_PAUSED=true` for one run).
- Pause only Instagram: `config/instagram_pause.json`.
- A manual `dry_run` of the daily workflow always holds publishing.

Do not disable the workflows to pause publishing. Keep provider credentials and
platform tokens in GitHub Actions **secrets**; never put secret values in code,
logs, or commits. All content gates (8.0 visual, 9.0 viral), claim rules and
UTM tagging apply to every post regardless of this switch.

## Product-copy hard rules

Describe the product as **instant coffee**, never as fresh/freshly made,
lab-tested, zero-acidity, single-origin, coffee beans, whole beans, or
bean-based coffee. Never make health claims, fake urgency, free-sample offers,
or competitor attacks. Ultra Blend is a smooth, pocket-friendly Coffee
Blend: 80% Arabica and 20% chicory. It comes in a premium tin — the tall
100g tin is ₹319 and the short 50g tin is ₹229; the 100g tin yields at
least 66 cups (about ₹5 per cup). Freeze-dried applies
only to Purica and Purista; agglomerated applies only to Bold and Prima.
Prices must come from the live Shopify price source. Every published link
must carry `utm_source`, `utm_medium`, and `utm_campaign`.

Every morning the system asks one question: *"What is the fastest way to gain
followers tomorrow — and which of yesterday's content actually made money?"*

## Constitution

Architecture is **frozen** ([ADR-001](docs/ADR-001.md)). These documents govern
the system and change only through ADRs:

| Document | Answers |
|---|---|
| [MISSION.md](MISSION.md) | What this system is and is not |
| [OPERATING_PRINCIPLES.md](OPERATING_PRINCIPLES.md) | The 10 rules every change obeys |
| [SUCCESS_METRICS.md](SUCCESS_METRICS.md) | What winning means, measured how |
| [GOAL_HIERARCHY.md](GOAL_HIERARCHY.md) | Which goal wins when goals conflict |
| [POLICY_ENGINE.md](POLICY_ENGINE.md) | Every enforced rule + where it lives in code |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Module map + key decisions |
| [ASSUMPTIONS.md](ASSUMPTIONS.md) | What we take as true + blast radius if wrong |
| [UNKNOWNS.md](UNKNOWNS.md) | Open questions + the cheapest probe for each |

## Core capabilities

- **Dual-track content** — growth track (non-branded, cinematic, follower-first)
  and brand track (exact jar reference + buy CTA + website, always all three)
- **Growth Director** — stage-aware content ratios (95% viral at 0-1K followers
  → 50/50 at 100K+), one funnel objective per reel, watch-time structure
- **Learning loop** — Instagram insights + Shopify order attribution feed a
  viral memory (top/bottom 20% structures with inferred reasons), adaptive
  165-hashtag bank, hook A/B scoring, and a 60-day creative fatigue guard
- **Realism engineering** — every generated visual is prompt-engineered to pass
  as real (banned AI-tell words, physics-true motion, lived-in imperfections)
- **Never-miss-a-day resilience** — LLM provider cascade, image fallbacks,
  emergency best-by-score publishing, per-slot run locks

## YouTube Agent pass (Shorts, drafts only)

Concepts adapted from Jakeschincariol/youtube-agent-skill (MIT; see
`NOTICE-youtube-agent.md`), reimplemented in
`content_generator/core/youtube_agent.py` and wired into the daily flow:
the `yt_short` prompt carries the pass, and the generator attaches a
`youtube_agent` diagnostics block to each Short (publishable fields are
never mutated by it, so owner-approval fingerprints stay exact).

- **Hooks** — 5 hooks from distinct formulas, heuristically scored with
  reasons; best selected with rationale. A ranking aid, not a views promise.
- **Package lint** — title (≤60 chars, `#Shorts`) + cover text (≤4 words)
  checked as one pairing for truncation, duplication and vagueness.
- **Weekly plan** — one core idea/day across 7 pillars; chicory/label
  angle capped at 1/week.
- **Virality research** — ranks *supplied public* listings by views vs
  channel median; missing data is excluded, never estimated. No login or
  credential scraping.
- **Comments** — triage into question/buying/praise/complaint/spam/other
  with brand-voice **draft** replies. Drafts only; nothing auto-posts.
- **SEO** — Shorts description/tags/queries from the verified fact bank
  (Ultra Blend 80% Arabica / 20% chicory; 3–5 hashtags; no invented
  price/yield/anecdote; no comment-a-word formula).
- **Edit/retention/audit** — edit decision list and Shorts candidates from
  a supplied transcript, biggest retention drop from a supplied Studio
  export, and a channel audit that names one priority fix. Chapters are
  stubbed: this engine is Shorts-first with no long-form path.

Run the helpers directly, e.g.
`python -c "from content_generator.core.youtube_agent import select_best_hook; print(select_best_hook(product='Ultra Blend'))"`.
Everything here is diagnostics for owner review: the publishing pause and
owner-approval gate still govern every publishable piece.

## Setup

Required GitHub Secrets: LLM keys (`GROQ_API_KEY`, …), `INSTAGRAM_ACCOUNT_ID`,
`INSTAGRAM_ACCESS_TOKEN` (renew every ~59 days), `HF_TOKEN`,
`SHOPIFY_STORE_DOMAIN`, `SHOPIFY_ADMIN_TOKEN` (read_orders).

```bash
pip install -r requirements.txt
python -m content_generator.scheduler.daily --now      # manual run
python -m content_generator.scheduler.daily --report   # 7-day report
```

## Daily operation (autonomous — nothing is posted by hand)

Publishing is on by default. The generate, morning and evening slots — plus
retry-unposted — post to every configured platform when a piece clears the
8.0 editorial / visual and 9.0 viral gates, brand-claim rules, and UTM check.

Do **not** generate or post reels (or any other asset) by hand. If a slot
is late or a piece is held, the retry chain picks it up; do not paste
captions into Instagram, YouTube, LinkedIn, Threads or Facebook yourself.

Optional founder-shot footage may still be dropped into `brand_assets/`
for a later run to use as a real product clip. That is an input, not a
manual publish step. Pause publishing only via `config/publishing_pause.json`
(or the Instagram-only pause file), never by turning the workflows off.
