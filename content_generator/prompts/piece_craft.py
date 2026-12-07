"""Shared hook, tension-arc, lesson, and follow-growth rules for Shorts and reels.

The 8.0 editorial and 9.0 viral gates are unchanged. This only tells the next
attempt what the judge already rejected.
"""
from __future__ import annotations

import re

ARC_RULES = """HOOK AND ARC (required):
- Hook: specific, surprising, and awe-inspiring. Name a concrete object, clock time, or contradiction a coffee drinker has actually seen.
- Banned openers: "Most people never", "Most people don't", "Did you know", "You won't believe", "Stop scrolling".
- Scene arc is tension then payoff, in this order: a problem with stakes, tension rising, an unexpected turn, then the payoff that settles the hook BEFORE the CTA.
- A product dump with no tension fails. Do not repeat a hook used in the last 7 days."""

VALUE_FIRST = """FOLLOW-GROWTH (value first):
- Teach one specific craft point, myth, or ritual before any brand mention.
- No shop, price, offer, discount, buy, or order language in the body.
- The product appears only as a soft end card: jar name, one true fact, then Follow @purepantryprovisions.
- A sales caption with a follow line tacked on fails the follow-growth slot."""

_VALUE_LABELS = ("instagram_post", "carousel", "growth_reel")
_ARC_LABELS = ("yt_short", "reel_1", "reel_2", "growth_reel", "instagram_post", "carousel")


def craft_block(label: str) -> str:
    """Arc, week-long hook ban, and obstacle lessons for this asset."""
    parts: list[str] = []
    if label in _ARC_LABELS:
        parts.append(ARC_RULES)
    if label in _VALUE_LABELS:
        parts.append(VALUE_FIRST)
    try:
        from content_generator.analytics.hook_selector import week_hook_ban
        parts.append(week_hook_ban())
    except Exception:
        parts.append("HOOK BAN: do not repeat or lightly rephrase a hook used in the last 7 days.")
    try:
        from content_generator.core.obstacle_lessons import prompt_block
        extra = prompt_block(label)
        if extra:
            parts.append(extra)
    except Exception:
        pass
    return "\n\n".join(part for part in parts if part)


def lessons_block(label: str) -> str:
    """Per-piece obstacle lessons plus this platform's measured post outcomes."""
    parts: list[str] = []
    try:
        from content_generator.core.obstacle_lessons import prompt_block
        parts.append(prompt_block(label))
    except Exception:
        pass
    try:
        from content_generator.analytics.post_outcomes import prompt_block as outcomes
        parts.append(outcomes(label))
    except Exception:
        pass
    return "\n\n".join(part for part in parts if part)


def dedupe_paragraphs(text: str, min_len: int = 60) -> str:
    """Drop a repeat of a long block (e.g. a lessons block appended twice).

    The growth-engine module joins its parts with single newlines, so a repeated
    block may sit inside a larger paragraph; it is cut out of later text too.
    """
    seen: list[str] = []
    out: list[str] = []
    for para in str(text or "").split("\n\n"):
        key = para.strip()
        if len(key) >= min_len and key in seen:
            continue
        for block in seen:
            if block in para and block != para.strip():
                para = re.sub(r"\n{2,}", "\n", para.replace(block, "")).strip("\n")
        if len(key) >= min_len:
            seen.append(key)
        if para.strip():
            out.append(para)
    return "\n\n".join(out)
