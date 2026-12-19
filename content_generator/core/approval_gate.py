"""Owner approval gate (production, Dec 2026).

Publishing requires the owner's approval of the EXACT caption/body and media
for each piece. auto_publish alone must never bypass this gate: flipping
auto_publish or the pause switch back on only lets owner-approved pieces
through. An approval record looks like:

    "owner_approval": {
        "approved": true,
        "approved_by": "Hiten",
        "approved_at": "2026-12-19T09:30:00+05:30",
        "fingerprint": "<sha256 from piece_fingerprint(piece)>"
    }

If the caption or media changes after approval, the fingerprint no longer
matches and the piece is held again. Fail closed on any error.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os

logger = logging.getLogger(__name__)

# Labels that carry a publishable piece in a content day dict.
PIECE_LABELS = (
    "growth_reel", "carousel", "instagram_post", "facebook_post",
    "growth_reel_fb", "threads_post", "linkedin_post", "yt_short",
    "evening_yt_short", "blog_post", "stories",
)
_TEXT_FIELDS = ("caption", "body", "text", "description", "title", "hook_text", "hook")
_MEDIA_FIELDS = (
    "image_url", "video_url", "media_url", "image_path", "video_path",
    "image", "video", "media", "images", "slides",
)


def require_owner_approval() -> bool:
    """Policy switch; default True, fail closed."""
    raw = str(os.getenv("OWNER_APPROVAL_REQUIRED", "") or "").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    try:
        from content_generator.core.founder_policy import policy
        value = policy().get("require_owner_approval", True)
        return True if value is None else bool(value)
    except Exception as exc:  # fail closed
        logger.error("[approval-gate] policy unreadable (%s); requiring approval", exc)
        return True


def piece_fingerprint(piece: dict) -> str:
    """Hash of the exact audience-facing text + media references."""
    payload = {}
    for field in _TEXT_FIELDS + _MEDIA_FIELDS + ("hashtags", "cta"):
        if isinstance(piece, dict) and piece.get(field) not in (None, "", [], {}):
            payload[field] = piece[field]
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def owner_approved(piece) -> bool:
    if not isinstance(piece, dict) or not piece:
        return False
    approval = piece.get("owner_approval")
    if not isinstance(approval, dict) or approval.get("approved") is not True:
        return False
    if not str(approval.get("approved_by") or "").strip():
        return False
    if not str(approval.get("approved_at") or "").strip():
        return False
    fingerprint = str(approval.get("fingerprint") or "").strip()
    return bool(fingerprint) and fingerprint == piece_fingerprint(piece)


def _pieces(content: dict):
    for label in PIECE_LABELS:
        piece = content.get(label)
        if isinstance(piece, dict) and piece:
            yield label, piece
    reels = content.get("reels")
    if isinstance(reels, list):
        for i, piece in enumerate(reels):
            if isinstance(piece, dict) and piece:
                yield f"reels[{i}]", piece


def approved_labels(content: dict) -> list[str]:
    return [label for label, piece in _pieces(content or {}) if owner_approved(piece)]


def filter_to_owner_approved(content: dict) -> tuple[dict, list[str]]:
    """Copy of content with every unapproved piece blanked out.

    Returns (filtered_content, approved_labels). When the gate is disabled
    by explicit policy/env, content passes through unchanged.
    """
    if not require_owner_approval():
        return dict(content or {}), [label for label, _ in _pieces(content or {})]
    filtered = dict(content or {})
    kept: list[str] = []
    for label in PIECE_LABELS:
        piece = filtered.get(label)
        if isinstance(piece, dict) and piece:
            if owner_approved(piece):
                kept.append(label)
            else:
                filtered[label] = {}
    reels = filtered.get("reels")
    if isinstance(reels, list):
        new_reels = []
        for i, piece in enumerate(reels):
            if isinstance(piece, dict) and piece and owner_approved(piece):
                new_reels.append(piece)
                kept.append(f"reels[{i}]")
            else:
                new_reels.append({})
        filtered["reels"] = new_reels
    return filtered, kept


def gate_reason(content: dict) -> str:
    """'' if publishing may proceed, else the hold reason."""
    if not require_owner_approval():
        return ""
    if approved_labels(content or {}):
        return ""
    return "owner_approval_required"
