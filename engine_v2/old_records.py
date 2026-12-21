"""Read-only reader for the old engine's daily pack/records.

The old engine does not reliably commit a daily pack, so absence is a
normal, plainly-recorded outcome. Parsing is defensive: unknown shapes
yield {} rather than guesses.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .adapters import PLATFORMS
from .core import Idea

_ALIASES = {
    "instagram": "instagram", "ig": "instagram",
    "facebook": "facebook", "fb": "facebook",
    "threads": "threads",
    "youtube": "youtube_shorts", "youtube_shorts": "youtube_shorts",
    "yt": "youtube_shorts", "shorts": "youtube_shorts",
    "linkedin": "linkedin", "li": "linkedin",
    "instagram_post": "instagram", "facebook_post": "facebook",
    "threads_post": "threads", "linkedin_post": "linkedin",
    "yt_short": "youtube_shorts",
}


def candidate_paths(repo_root: Path, day: date) -> list[Path]:
    iso = day.isoformat()
    return [
        repo_root / "output" / f"content_{iso}.json",
        repo_root / "output" / f"published_{iso}.json",
        repo_root / "output" / f"pack_{iso}.json",
        repo_root / "data" / f"content_{iso}.json",
    ]


def load_old_pack(repo_root: str | Path, day: date,
                  explicit: str | Path | None = None) -> tuple[dict | None, str]:
    paths = [Path(explicit)] if explicit else candidate_paths(Path(repo_root), day)
    for path in paths:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                return None, f"old_pack_unreadable:{path.name}"
            if isinstance(data, dict):
                return data, f"old_pack:{path.name}"
            return None, f"old_pack_not_object:{path.name}"
    return None, "old_pack_absent"


def extract_idea(pack: dict | None, day: date) -> Idea | None:
    if not pack:
        return None
    hook = pack.get("hook") or pack.get("core_idea") or pack.get("idea") or ""
    body = pack.get("body") or pack.get("caption") or pack.get("summary") or ""
    if isinstance(hook, dict):
        body = body or hook.get("body", "")
        hook = hook.get("hook", "")
    if not hook:
        for key in ("instagram_post", "linkedin_post", "facebook_post"):
            piece = pack.get(key)
            if isinstance(piece, dict) and piece.get("hook"):
                hook, body = piece["hook"], piece.get("body") or body
                break
    if not hook and isinstance(pack.get("reels"), list) and pack["reels"]:
        reel = pack["reels"][0]
        if isinstance(reel, dict):
            hook, body = reel.get("hook", ""), reel.get("body") or body
    hook, body = str(hook).strip(), str(body).strip()
    if not hook:
        return None
    return Idea(idea_id=f"old-{day.isoformat()}", hook=hook,
                body=body or hook)


def _norm_state(raw: object) -> str:
    text = str(raw or "").lower()
    if text in ("published", "live", "verified_live", "link_verified", "posted"):
        return "published"
    if "held" in text or "ladder_exhausted" in text or "skipped" in text:
        return "held"
    if "fail" in text or "error" in text:
        return "failed"
    return text or "missing"


def extract_records(pack: dict | None) -> dict[str, dict]:
    """{platform: {state, url, reason}} for known platforms only."""
    records: dict[str, dict] = {}
    if not pack:
        return records
    containers = [pack.get("pieces"), pack.get("platforms"),
                  pack.get("published"), pack.get("records"), pack]
    for container in containers:
        if isinstance(container, dict):
            items = container.items()
        elif isinstance(container, list):
            items = [(row.get("platform"), row) for row in container
                     if isinstance(row, dict)]
        else:
            continue
        for key, row in items:
            platform = _ALIASES.get(str(key or "").lower())
            if platform not in PLATFORMS or platform in records:
                continue
            if isinstance(row, str):
                row = {"state": row}
            if not isinstance(row, dict):
                continue
            url = row.get("url") or row.get("link") or row.get("permalink") or ""
            raw_state = row.get("state") or row.get("status")
            if not raw_state and (row.get("held") or row.get("ladder_exhausted")
                                  or row.get("publish_blocked")):
                raw_state = "held"
            records[platform] = {
                "state": _norm_state(raw_state),
                "url": str(url),
                "reason": str(row.get("reason") or row.get("hold_reason")
                              or ("ladder_exhausted" if row.get("ladder_exhausted") else "")),
            }
    return records
