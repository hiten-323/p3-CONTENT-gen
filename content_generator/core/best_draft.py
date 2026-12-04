"""Keep the best measured draft across editorial rounds and ladder steps.

4 Dec 2026: reel_1 reached editorial 8.9 / viral 8.29 in an early round, then a
later rewrite or the editorial clock left the pack holding a weaker 7.57 draft
stamped "editorial time budget reached". LinkedIn hit 9.0 / 7.71 and the ladder
replaced it with weaker attempts before exhausting.

This module only ranks drafts that were actually scored and restores the best
one with its true scores. It never changes a score or a gate: 8.0 editorial and
9.0 viral stay exactly as defined in publish_bar / viral_gate.
"""
from __future__ import annotations

import copy
import os

CLOSE_EDITORIAL = 8.0
CLOSE_VIRAL = 8.0
# Up to 5 scored attempts for a close draft (matches first_pass.FREE_CLOSE_MAX_ROUNDS).
CLOSE_MAX_ROUNDS = int(os.getenv("EDITORIAL_CLOSE_MAX_ROUNDS", "5"))


def _float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def scores(piece: dict | None) -> tuple[float | None, float | None]:
    """(editorial overall, viral overall) actually measured on this draft."""
    if not isinstance(piece, dict):
        return None, None
    ed = piece.get("editorial_score")
    vp = piece.get("viral_potential")
    editorial = _float(ed.get("overall")) if isinstance(ed, dict) else None
    viral = _float(vp.get("overall")) if isinstance(vp, dict) else None
    return editorial, viral


def rank(piece: dict | None) -> tuple | None:
    """Sort key for a scored draft; None when nothing was measured."""
    editorial, viral = scores(piece)
    if editorial is None:
        return None
    from content_generator.core.publish_bar import clears_quality_bar
    from content_generator.core.editorial_engine import get_current_pass_score
    threshold = max(8.0, float(get_current_pass_score()))
    return (
        clears_quality_bar(piece) and not piece.get("gate_rejection"),
        editorial >= threshold,
        viral if viral is not None else -1.0,
        editorial,
    )


def is_close(piece: dict | None) -> bool:
    """Editorial >= 8.0 and viral >= 8.0 (but not necessarily 9.0)."""
    editorial, viral = scores(piece)
    return (editorial is not None and viral is not None
            and editorial >= CLOSE_EDITORIAL and viral >= CLOSE_VIRAL)


class BestDraft:
    """Track the best scored draft for one piece across every attempt."""

    def __init__(self) -> None:
        self.piece: dict | None = None
        self.rank: tuple | None = None
        self.attempt: int | None = None
        self.close_attempts = 0

    def offer(self, piece: dict | None, attempt: int) -> bool:
        """Record a freshly scored draft. Returns True when it is the new best."""
        r = rank(piece)
        if r is None:
            return False
        new_best = self.rank is None or r > self.rank
        if new_best:
            self.piece, self.rank, self.attempt = copy.deepcopy(piece), r, attempt
        if is_close(self.piece):
            # Scored attempts spent since the piece first became close.
            self.close_attempts += 1
        return new_best

    def better_than(self, piece: dict | None) -> bool:
        if self.rank is None:
            return False
        other = rank(piece)
        return other is None or self.rank > other

    def close(self) -> bool:
        return is_close(self.piece)

    def close_rounds_left(self) -> bool:
        return self.close() and self.close_attempts < CLOSE_MAX_ROUNDS

    def restore(self) -> dict:
        """A fresh copy of the best draft with the scores it was measured at."""
        return copy.deepcopy(self.piece) if isinstance(self.piece, dict) else {}


def held_summary(piece: dict | None) -> str:
    """'editorial 8.9, viral 8.3 < 9.0' — the draft's true scores for a hold reason."""
    editorial, viral = scores(piece)
    from content_generator.core.viral_gate import PASS_MARK
    parts = []
    if editorial is not None:
        parts.append(f"editorial {editorial:.1f}")
    if viral is not None:
        parts.append(f"viral {viral:.2f}" + (f" < {PASS_MARK:.1f}" if viral < PASS_MARK else ""))
    elif editorial is not None:
        parts.append("viral not scored")
    return ", ".join(parts) or "unscored"
