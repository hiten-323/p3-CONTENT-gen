"""One-shot, auditable owner override of the viral-side publish holds.

WHY THIS EXISTS
    On 4 Dec 2026 the owner (Hiten) reviewed three already-generated pieces that
    scored editorial >= 8.0 but viral < 9.0, was told exactly what they said, and
    explicitly chose to publish them on his own brand accounts. The pipeline had
    no sanctioned way to do that, so a named, logged override is added here.

WHAT IT DOES
    For the labels named in ``owner_override_publish`` (any of TARGET_PLATFORM:
    reel_1, growth_reel, growth_reel_fb, instagram_post, carousel, facebook_post,
    linkedin_post, yt_short, evening_yt_short), and only while the runner has activated it, the viral-side holds are
    skipped: ladder exhaustion, the 9.0 LLM viral score, north-star shareability,
    the 80/20 cap, payoff / hook decomposition, deterministic viral readiness and
    the growth-engine review.

WHAT IT NEVER DOES
    * No threshold changes: ``viral_gate.PASS_MARK`` stays 9.0 and the editorial
      8.0 floor still applies to every named piece.
    * The honesty screen (fabricated urgency / reviews / metrics, health claims and
      the blanket percent-purity ban in viral_gate), the visual gate, product-truth
      (prices, SKUs, process claims, UTM links) and prohibited-claim checks still apply.
    * It is OFF by default. Nothing reads an environment variable here; only
      ``activate()`` (called by the owner-override runner) turns it on, so with
      empty input every gate behaves exactly as before.
    * Every use is logged to the ledger, publish_log.json and published_posts.json
      with reason ``owner_override`` and the owner's approving message.
"""
from __future__ import annotations

import datetime as _dt
import logging
import threading

logger = logging.getLogger(__name__)

REASON = "owner_override"
# Labels an owner override may name -> the platform the ledger records it under.
TARGET_PLATFORM = {
    "reel_1": "instagram_video",
    "growth_reel": "instagram_video",
    "growth_reel_fb": "facebook",
    "instagram_post": "instagram",
    "carousel": "instagram",
    "facebook_post": "facebook",
    "linkedin_post": "linkedin",
    "yt_short": "youtube",
    "evening_yt_short": "youtube",
}
_ALIASES = {
    "reel": "reel_1", "reel1": "reel_1", "reel_1": "reel_1",
    "growth_reel": "growth_reel", "growth_reel_fb": "growth_reel_fb",
    "instagram_post": "instagram_post", "carousel": "carousel",
    "facebook_post": "facebook_post",
    "linkedin": "linkedin_post", "linkedin_post": "linkedin_post",
    "youtube": "yt_short", "yt": "yt_short", "yt_short": "yt_short",
    "youtube_short": "yt_short", "short": "yt_short",
    "evening_yt_short": "evening_yt_short",
}
# Publish order: text first, then video renders.
ORDER = ("linkedin_post", "instagram_post", "carousel", "facebook_post", "yt_short",
         "evening_yt_short", "growth_reel_fb", "growth_reel", "reel_1")

_LOCK = threading.RLock()
_STATE: dict = {"labels": frozenset(), "date": "", "approval": "", "activated_at": ""}


def parse_targets(raw: str | None) -> list[str]:
    """Comma list -> canonical labels in publish order. Unknown names raise."""
    labels: set[str] = set()
    for part in str(raw or "").replace(";", ",").split(","):
        name = part.strip().lower().replace("-", "_").replace(" ", "_")
        if not name:
            continue
        if name not in _ALIASES:
            raise ValueError(f"owner override cannot target {part.strip()!r}; allowed: {sorted(TARGET_PLATFORM)}")
        labels.add(_ALIASES[name])
    return [label for label in ORDER if label in labels]


def activate(labels, date: str, approval: str) -> dict:
    """Turn the override on for exactly these labels. Needs a date and the approval text."""
    labels = frozenset(labels or ())
    bad = labels - set(TARGET_PLATFORM)
    if bad:
        raise ValueError(f"owner override cannot target {sorted(bad)}")
    approval = str(approval or "").strip()
    if labels and not approval:
        raise ValueError("owner override needs the owner's approving message")
    if labels and not str(date or "").strip():
        raise ValueError("owner override needs the content date")
    with _LOCK:
        _STATE.update(labels=labels, date=str(date or ""), approval=approval,
                      activated_at=_dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"))
        snapshot = dict(_STATE)
    if labels:
        logger.warning("[owner-override] ACTIVE for %s on %s — approval: %s",
                       sorted(labels), date, approval[:200])
    return snapshot


def deactivate() -> None:
    with _LOCK:
        _STATE.update(labels=frozenset(), date="", approval="", activated_at="")


def active() -> bool:
    return bool(_STATE["labels"])


def waived(label: str | None) -> bool:
    """True only for a named label while the runner has the override active."""
    return str(label or "") in _STATE["labels"]


def audit_for_platform(platform: str, asset: str = "") -> dict | None:
    """The audit stamp for a publish on this ledger platform, or None.

    With ``asset`` (the ledger row's asset name) only that label can be stamped, so
    an override for one piece never marks another piece on the same platform.
    Rows without an asset keep the platform-level match.
    """
    asset = str(asset or "").strip()
    with _LOCK:
        if not _STATE["labels"]:
            return None
        ordered = [label for label in ORDER if label in _STATE["labels"]]
        if asset:
            ordered = [label for label in ordered if label == asset]
        for label in ordered:
            if TARGET_PLATFORM.get(label) == platform:
                return {
                    "reason": REASON, "label": label,
                    "approved_by": _STATE["approval"], "content_date": _STATE["date"],
                    "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
                }
    return None


def editorial_floor_ok(piece: dict | None) -> bool:
    """The override never waives the 8.0 editorial floor (or an unmeasured score)."""
    if not isinstance(piece, dict):
        return False
    ed = piece.get("editorial_score")
    try:
        overall = float(ed.get("overall")) if isinstance(ed, dict) else None
    except (TypeError, ValueError):
        overall = None
    if overall is None:
        return False
    from content_generator.core.editorial_engine import get_current_pass_score
    return overall >= max(8.0, float(get_current_pass_score()))


def waiver_block(piece: dict | None) -> str:
    """Why a named piece may NOT use the override ("" when it may).

    The override skips viral-side holds only. The editorial floor and the honesty
    screen (fabricated urgency / reviews / metrics, health claims and the blanket
    percent-purity ban in viral_gate) are still enforced here.
    """
    if not editorial_floor_ok(piece):
        return "editorial gate: owner override needs a measured score >= 8.0"
    try:
        from content_generator.core.viral_gate import honesty_issues
        issues = honesty_issues(piece)
    except Exception as exc:  # fail closed
        return f"honesty screen: check error ({exc}) — failing closed"
    if issues:
        return "honesty screen: " + "; ".join(sorted(str(i) for i in issues))
    return ""
