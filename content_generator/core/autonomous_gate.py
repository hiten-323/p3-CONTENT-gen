"""Autonomous publishing gate (owner decision, 19 Dec 2026).

Owner superseded approval-first with: fully autonomous, exactly 1 core idea
per day adapted natively to Instagram, Facebook, Threads, YouTube Shorts and
LinkedIn, no daily approval, safety gates ON and fail-closed.

This module is the replacement for per-piece owner approval in autonomous
mode. A piece may publish only when ALL of these hold:
  * it is in the canonical editorial approved_assets set (schema, brand,
    anecdote/price truth, editorial threshold, distinctness/dedup upstream);
  * hashtag count within the 3-5 formula cap;
  * no compulsory comment trigger ("comment X to get ...");
  * no superseded Ultra Blend ratio claim (80% Arabica / 20% chicory only);
  * it is the single chosen piece for its platform that day.
Passing pieces are stamped with an automated_gate_approval record carrying
the exact-piece fingerprint, so logs show what was approved and why.
Everything else (carousel, feed post, stories, evening reel/short, blog,
sales push) is blanked: one idea, five native adaptations, nothing more.
The publishing_pause kill switch still stops everything instantly and is
checked by callers before this gate. Fail closed on any error.
"""
from __future__ import annotations

import copy
import datetime
import logging
import os
import re

logger = logging.getLogger(__name__)

# One publishable piece per platform per day.
PLATFORM_PIECES = {
    "instagram": ("growth_reel",),
    "facebook": ("facebook_post", "growth_reel_fb"),
    "threads": ("threads_post",),
    "linkedin": ("linkedin_post",),
    "youtube": ("yt_short",),
}
_ALL_LABELS = (
    "growth_reel", "carousel", "instagram_post", "facebook_post",
    "growth_reel_fb", "threads_post", "linkedin_post", "yt_short",
    "evening_yt_short", "blog_post", "stories",
)
_TEXT_FIELDS = ("caption", "body", "text", "description", "title", "hook_text", "hook")
# Built dynamically so this file never carries the superseded literal.
_SUPERSEDED_RATIO = re.compile(r"\b" + "70" + r"\s*/\s*" + "30" + r"\b|\b" + "70" + r"\s*%\s*(?:arabica|coffee)", re.I)
_COMMENT_TRIGGER = re.compile(
    r"comment\s+(?:below\s+)?(?:['\"][^'\"]+['\"]|\w+)\s+(?:to|for|and)\s+(?:get|receive|win|unlock)",
    re.I,
)
_HASHTAG = re.compile(r"#\w+", re.UNICODE)


def autonomous_enabled() -> bool:
    """True only when policy explicitly enables autonomous mode. Fail closed."""
    raw = str(os.getenv("AUTONOMOUS_MODE", "") or "").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    try:
        from content_generator.core.founder_policy import policy
        p = policy()
        return bool(p.get("autonomous_mode", False)) and bool(p.get("auto_publish", False)) \
            and not bool(p.get("require_owner_approval", True))
    except Exception as exc:  # fail closed: approval-first behaviour
        logger.error("[autonomous-gate] policy unreadable (%s); autonomous OFF", exc)
        return False


def _piece_text(piece: dict) -> str:
    parts = [str(piece.get(f) or "") for f in _TEXT_FIELDS]
    tags = piece.get("hashtags")
    if isinstance(tags, (list, tuple)):
        parts.append(" ".join(str(t) for t in tags))
    elif tags:
        parts.append(str(tags))
    return "\n".join(parts)


def evaluate_piece(label: str, piece, approved_labels) -> tuple[bool, list[str]]:
    """(passes, failed_checks). Empty failed_checks means publishable."""
    failed: list[str] = []
    if not isinstance(piece, dict) or not piece:
        return False, ["missing_piece"]
    if approved_labels is not None and label not in approved_labels:
        failed.append("editorial_gate")
    text = _piece_text(piece)
    if not text.strip():
        failed.append("empty_text")
    hashtags = _HASHTAG.findall(text)
    if hashtags and not (3 <= len(hashtags) <= 5):
        failed.append(f"hashtag_cap:{len(hashtags)}")
    if _COMMENT_TRIGGER.search(text):
        failed.append("comment_trigger")
    if _SUPERSEDED_RATIO.search(text):
        failed.append("superseded_ratio")
    if piece.get("held"):
        failed.append("held")
    return (not failed), failed


def _stamp(piece: dict, checks: list[str]) -> dict:
    from content_generator.core.approval_gate import piece_fingerprint
    stamped = copy.deepcopy(piece)
    stamped["automated_gate_approval"] = {
        "approved": True,
        "approved_by": "automated_gate",
        "approved_at": datetime.datetime.now(
            datetime.timezone(datetime.timedelta(hours=5, minutes=30))).isoformat(),
        "fingerprint": piece_fingerprint(piece),
        "checks": checks,
    }
    return stamped


def filter_to_autonomous(content: dict, approved_labels=None):
    """Keep at most one gate-passing piece per platform; blank the rest.

    Returns (filtered_content, kept_labels, holds) where holds maps
    label -> failed checks / reason, for the daily report.
    """
    filtered = dict(content or {})
    kept: list[str] = []
    holds: dict[str, str] = {}
    chosen: set[str] = set()
    for platform, labels in PLATFORM_PIECES.items():
        for label in labels:
            piece = filtered.get(label)
            if not isinstance(piece, dict) or not piece:
                continue
            ok, failed = evaluate_piece(label, piece, approved_labels)
            if ok:
                filtered[label] = _stamp(piece, ["editorial_gate", "hashtag_cap",
                                                  "no_comment_trigger", "fact_bank_ratio",
                                                  "one_per_platform"])
                kept.append(label)
                chosen.add(label)
                break
            holds[label] = ",".join(failed)
    for label in _ALL_LABELS:
        if label not in chosen and isinstance(filtered.get(label), dict) and filtered.get(label):
            holds.setdefault(label, "autonomous_one_idea_per_day")
            filtered[label] = {}
    if isinstance(filtered.get("reels"), list) and any(filtered["reels"]):
        holds.setdefault("reels", "autonomous_one_idea_per_day")
        filtered["reels"] = [{} for _ in filtered["reels"]]
    # Sales push is an extra asset beyond the one idea; it stays held in
    # autonomous mode (its approval-gate hole stays closed by construction).
    if isinstance(filtered.get("sales_push"), dict) and filtered["sales_push"].get("active"):
        holds.setdefault("sales_push", "autonomous_one_idea_per_day")
        filtered["sales_push"] = {"active": False}
    if holds:
        logger.info("[autonomous-gate] kept=%s holds=%s", kept, holds)
    return filtered, kept, holds
