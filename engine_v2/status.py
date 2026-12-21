"""Status board from existing pack state. No Notion dependency.

Reel-inspired status pipeline (Idea -> ... -> Published), rendered from
the state machine the engine already enforces:
generated -> safety_checked -> scheduled -> published -> link_verified,
with held/failed as explicit terminal buckets. Pure functions over packs.
"""
from __future__ import annotations

from .adapters import PLATFORMS
from .state import State

PIPELINE = ("idea", "generated", "safety_checked", "scheduled",
            "published", "link_verified", "held", "failed")


def pipeline_counts(packs: list) -> dict[str, int]:
    counts = {stage: 0 for stage in PIPELINE}
    counts["idea"] = len(packs)
    for pack in packs:
        for piece in pack.pieces.values():
            counts[piece.state.value] = counts.get(piece.state.value, 0) + 1
    return counts


def status_board(packs: list) -> str:
    """Markdown board: pipeline counts + one row per pack/platform."""
    counts = pipeline_counts(packs)
    lines = ["Status board: " + " -> ".join(
        f"{stage}={counts[stage]}" for stage in PIPELINE)]
    for pack in packs:
        for platform in PLATFORMS:
            piece = pack.pieces[platform]
            row = (f"| {pack.day.isoformat()} | {platform} | "
                   f"{piece.state.value} | {piece.reason or '-'} | "
                   f"{piece.url or '-'} |")
            lines.append(row)
    return "\n".join(lines)


def board_header() -> str:
    return "| day | platform | state | reason | url |"
