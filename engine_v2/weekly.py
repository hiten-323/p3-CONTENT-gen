"""Weekly planning layer for the unified engine.

One core idea per day, seven days planned as one system: pillar rotation,
platform-native format + IST slot per platform, 30-day dedup across the
week and history, and honest learning (patterns are only *reported* until
30 eligible samples with meaningful reach exist; they never auto-steer
generation before that threshold).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .adapters import PLATFORMS
from .core import Idea, ShadowEngine, hook_similarity, DEDUP_SIMILARITY
from .honest_review import honest_review_idea
from .ideas import fallback_idea
from .status import board_header, status_board

# IST slots: one publish window per platform per day. Threads/YouTube stay
# auth-held by owner choice; slots exist so re-enabling is config, not code.
PLATFORM_SLOTS_IST = {
    "instagram": "09:53",
    "facebook": "09:53",
    "threads": "10:30",
    "youtube_shorts": "18:30",
    "linkedin": "12:22",
}
PLATFORM_FORMATS = {
    "instagram": "reel_or_carousel",
    "facebook": "native_video_or_image",
    "threads": "short_text",
    "youtube_shorts": "short_video",
    "linkedin": "founder_text",
}
# Pillar rotation Mon..Sun; Sunday is follow-up/roundup, still 1 idea.
PILLARS = ("label_transparency", "coffee_education", "process_education",
           "shelf_choice", "trade_invite", "founder_note", "weekly_roundup")
AUTH_HELD_PLATFORMS = ("threads", "youtube_shorts")
LEARNING_MIN_SAMPLES = 30


@dataclass(frozen=True)
class DayPlan:
    day: date
    pillar: str
    idea: Idea | None
    slots: dict[str, str]
    formats: dict[str, str]
    held_platforms: tuple[str, ...] = AUTH_HELD_PLATFORMS


def plan_week(start: date, history_hooks: list[str] | None = None,
              ideas: list[Idea] | None = None) -> list[DayPlan]:
    """Plan 7 days from `start`. Deterministic; dedup-aware.

    Caller-supplied ideas are used first (still safety-gated later at pack
    build); otherwise the verified-facts fallback bank fills the week.
    A day with no non-duplicate idea gets idea=None -> held, never invented.
    """
    history = list(history_hooks or [])
    supplied = list(ideas or [])
    plans: list[DayPlan] = []
    for offset in range(7):
        day = start + timedelta(days=offset)
        idea = honest_review_idea(day)  # Wednesday weekly format
        if idea is not None and any(
                hook_similarity(idea.hook, h) >= DEDUP_SIMILARITY
                for h in history):
            idea = None
        while idea is None and supplied:
            cand = supplied.pop(0)
            if any(hook_similarity(cand.hook, h) >= DEDUP_SIMILARITY
                   for h in history):
                continue
            idea = cand
            break
        if idea is None:
            idea = fallback_idea(day, history)
        if idea is not None:
            history.append(idea.hook)
        pillar = ("honest_review" if idea is not None
                  and idea.idea_id.startswith("honest-review-")
                  else PILLARS[day.weekday()])
        plans.append(DayPlan(
            day=day, pillar=pillar, idea=idea,
            slots=dict(PLATFORM_SLOTS_IST), formats=dict(PLATFORM_FORMATS)))
    return plans


def build_week_packs(start: date, history=None, ideas=None,
                     pause_config=None, env=None) -> list:
    """Dry-run/shadow packs for the whole week (never publishes)."""
    engine = ShadowEngine(history=list(history or []))
    hooks = [h for _, h in (history or [])]
    packs = []
    for plan in plan_week(start, hooks, ideas):
        if plan.idea is None:
            continue
        health = {p: "auth_held" for p in plan.held_platforms}
        packs.append(engine.build_pack(plan.day, plan.idea,
                                       pause_config=pause_config, env=env,
                                       platform_health=health))
    return packs


METRIC_FIELDS = ("reach", "likes", "comments", "saves", "shares")


def effective_metrics_status(sample: dict) -> str:
    """Status of one learning sample, including legacy samples saved before
    #264 added metrics_status.

    Legacy live samples carry no status. If every metric is zero there is no
    evidence the numbers were ever collected, so they are treated as
    pending_metrics (never as zero-engagement evidence). A legacy sample with
    any non-zero metric was clearly collected and counts as ok.
    """
    status = sample.get("metrics_status")
    if status:
        return str(status)
    if sample.get("state") not in ("published", "link_verified"):
        return "held"
    if any(int(sample.get(k) or 0) > 0 for k in METRIC_FIELDS):
        return "ok"
    return "pending_metrics"


def learning_status(samples: list[dict]) -> dict:
    """Honest learning gate: collect-only below threshold.

    A sample is eligible only when real metrics were collected (or explicitly
    marked ok). Pending/missing analytics never count as zero engagement.
    """
    eligible = []
    pending = 0
    for s in samples:
        state = s.get("state")
        if state not in ("published", "link_verified"):
            continue
        mstatus = effective_metrics_status(s)
        if mstatus == "pending_metrics":
            pending += 1
            continue
        if mstatus != "ok":
            continue
        if int(s.get("reach") or 0) >= 100:
            eligible.append(s)
    return {"eligible_samples": len(eligible),
            "pending_metrics_samples": pending,
            "min_samples": LEARNING_MIN_SAMPLES,
            "may_steer_generation": len(eligible) >= LEARNING_MIN_SAMPLES,
            "mode": "collect_only" if len(eligible) < LEARNING_MIN_SAMPLES
                    else "eligible"}


def weekly_report(packs: list) -> str:
    lines = ["Pure Pantry weekly content report"]
    for pack in packs:
        lines.append(f"{pack.day.isoformat()} | {pack.idea.hook}")
        for platform in PLATFORMS:
            lines.append("  - " + pack.line(platform))
    if packs:
        board = status_board(packs).splitlines()
        lines.append(board[0])
        lines.append(board_header())
        lines.extend(board[1:])
    return "\n".join(lines)
