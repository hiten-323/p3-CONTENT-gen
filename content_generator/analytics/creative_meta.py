"""What was actually posted, kept beside the ledger row for next-day learning.

Ledger-synced posts used to enter published_posts.json with hook="" and
topic="", so even measured Threads and YouTube posts could not tell tomorrow's
prompt which hook or format won. This summary is small, has no secrets, and
copies only creative fields from the piece that was published.
"""
from __future__ import annotations

import re

_PLATFORM_KEYS = {
    "instagram": ("carousel", "instagram_post"),
    "instagram_story": ("stories",),
    "facebook": ("facebook_post", "growth_reel_fb"),
    "threads": ("threads_post",),
    "linkedin": ("linkedin_post",),
    "youtube": ("yt_short", "evening_yt_short"),
}
_HASHTAG = re.compile(r"#\w+")


def _piece(content: dict, platform: str, asset: str) -> dict:
    if not isinstance(content, dict):
        return {}
    keys = [asset] if asset else []
    keys += list(_PLATFORM_KEYS.get(platform, ()))
    for key in keys:
        if key in ("reel_1", "reel_2"):
            reels = content.get("reels") or []
            idx = 0 if key == "reel_1" else 1
            value = reels[idx] if isinstance(reels, list) and len(reels) > idx else content.get(key)
        elif key == "stories":
            holder = content.get("stories")
            value = holder.get("story_1") if isinstance(holder, dict) and isinstance(holder.get("story_1"), dict) else holder
        else:
            value = content.get(key)
        if isinstance(value, dict) and value:
            return value
    return {}


def _first_line(text: str, limit: int = 160) -> str:
    for line in str(text or "").splitlines():
        line = " ".join(line.split())
        if line:
            return line[:limit]
    return ""


def creative_summary(content: dict, platform: str, asset: str = "") -> dict:
    piece = _piece(content, str(platform or "").lower(), str(asset or ""))
    if not piece:
        return {}
    body = str(piece.get("text") or piece.get("body") or piece.get("caption") or piece.get("description") or "")
    hook = (piece.get("chosen_hook") or piece.get("hook") or piece.get("hook_text")
            or piece.get("title") or _first_line(body))
    out = {
        "hook": " ".join(str(hook or "").split())[:200],
        "topic": str(piece.get("angle") or piece.get("topic") or piece.get("premise") or "")[:120],
        "format": str(asset or piece.get("format") or platform)[:40],
        "hook_strategy": str(piece.get("hook_strategy") or piece.get("hook_type") or "")[:60],
        "cta": " ".join(str(piece.get("cta") or "").split())[:120],
        "hashtag_count": len(_HASHTAG.findall(f"{body} {piece.get('hashtags') or ''}")),
        "char_count": len(body),
        "product": str(piece.get("featured_product") or piece.get("product") or content.get("featured_product") or "")[:40],
    }
    return {k: v for k, v in out.items() if v not in ("", None)}
