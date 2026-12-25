"""Daily report builder and shadow-vs-old comparison. Pure functions."""
from __future__ import annotations

from .adapters import PLATFORMS
from .core import Pack
from .state import State
from .status import status_board


def build_daily_report(pack: Pack, *,
                       learning_lines: list[str] | None = None) -> str:
    lines = [f"Pure Pantry content - {pack.day.isoformat()}",
             f"Idea: {pack.idea.hook}"]
    if pack.pack_hold:
        lines.append(f"Pack held: {pack.pack_hold}")
    for platform in PLATFORMS:
        lines.append("- " + pack.line(platform))
    counts: dict[str, int] = {}
    for piece in pack.pieces.values():
        counts[piece.state.value] = counts.get(piece.state.value, 0) + 1
    lines.append("Summary: " + ", ".join(
        f"{k}={counts[k]}" for k in sorted(counts)))
    lines.append(status_board([pack]).splitlines()[0])
    if learning_lines:
        lines.extend(learning_lines)
    return "\n".join(lines)


def compare_shadow(old_records: dict[str, dict], pack: Pack) -> dict:
    """Compare old-engine records {platform: {state, url}} with shadow pack.

    Returns per-platform agreement plus counts. Agreement means same
    published/held/failed bucket; a shadow hold for shadow_mode counts as
    'would_publish' so it can agree with an old published record.
    """
    def bucket(state: str, reason: str = "") -> str:
        if state in ("published", "link_verified"):
            return "published"
        if state == "held" and reason == "shadow_mode":
            return "published"      # shadow would have published
        if state == "held":
            return "held"
        if state == "failed":
            return "failed"
        return state

    rows, agree = {}, 0
    for platform in PLATFORMS:
        old = old_records.get(platform, {})
        piece = pack.pieces[platform]
        old_bucket = bucket(old.get("state", "missing"))
        new_bucket = bucket(piece.state.value, piece.reason)
        same = old_bucket == new_bucket
        agree += same
        rows[platform] = {"old": old_bucket, "shadow": new_bucket,
                          "agree": same, "shadow_reason": piece.reason}
    return {"platforms": rows, "agree": agree, "total": len(PLATFORMS)}
